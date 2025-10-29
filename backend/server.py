from fastapi import FastAPI, APIRouter, HTTPException, status, Depends
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict, HttpUrl
from typing import List, Optional
import uuid
from datetime import datetime, timezone, timedelta
import bcrypt
import jwt
from youtube_transcript_api import YouTubeTranscriptApi
import re
import json
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak
from reportlab.lib.enums import TA_CENTER, TA_LEFT
import io
from emergentintegrations.llm.chat import LlmChat, UserMessage

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# JWT Configuration
JWT_SECRET = os.environ.get('JWT_SECRET', 'your-secret-key-change-in-production')
JWT_ALGORITHM = 'HS256'
JWT_EXPIRATION_HOURS = 24

# Gemini Configuration
EMERGENT_LLM_KEY = os.environ.get('EMERGENT_LLM_KEY')

# Create the main app
app = FastAPI()
api_router = APIRouter(prefix="/api")
security = HTTPBearer()

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Models
class UserRegister(BaseModel):
    email: str
    password: str
    name: str

class UserLogin(BaseModel):
    email: str
    password: str

class User(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    email: str
    name: str
    password_hash: str
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

class GenerateNotesRequest(BaseModel):
    youtube_url: str
    num_questions: int = Field(default=10, ge=1, le=50)

class QAPair(BaseModel):
    question: str
    answer: str

class Note(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    user_id: str
    video_id: str
    video_url: str
    transcript: str
    qa_pairs: List[dict]
    num_questions: int
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

class NoteResponse(BaseModel):
    id: str
    video_id: str
    video_url: str
    num_questions: int
    created_at: str

# Helper Functions
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode('utf-8'), hashed.encode('utf-8'))

def create_token(user_id: str) -> str:
    payload = {
        'user_id': user_id,
        'exp': datetime.now(timezone.utc) + timedelta(hours=JWT_EXPIRATION_HOURS)
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

def verify_token(token: str) -> str:
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return payload['user_id']
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> str:
    token = credentials.credentials
    return verify_token(token)

def extract_video_id(youtube_url: str) -> str:
    patterns = [
        r"(?:youtube\.com\/watch\?v=|youtu\.be\/|youtube\.com\/embed\/)([^&\n?#]+)",
        r"youtube\.com\/watch\?v=([^&\n?#]+)",
        r"youtu\.be\/([^?]+)"
    ]
    for pattern in patterns:
        match = re.search(pattern, youtube_url)
        if match:
            return match.group(1)
    raise ValueError("Could not extract video ID from URL")

def get_youtube_transcript(video_id: str) -> str:
    try:
        # Use the correct API - get transcript directly
        transcript_data = YouTubeTranscriptApi.get_transcript(video_id, languages=['en'])
        full_text = " ".join([item["text"] for item in transcript_data])
        return full_text
    except Exception as e:
        logger.error(f"Error retrieving transcript: {str(e)}")
        # Try with any available language if English fails
        try:
            transcript_data = YouTubeTranscriptApi.get_transcript(video_id)
            full_text = " ".join([item["text"] for item in transcript_data])
            return full_text
        except Exception as e2:
            logger.error(f"Error retrieving transcript with any language: {str(e2)}")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unable to retrieve transcript. Video may not have captions or may be unavailable."
            )

def generate_qa_with_gemini(transcript: str, num_questions: int) -> List[dict]:
    try:
        prompt = f"""Analyze the following video transcript and generate exactly {num_questions} important question-answer pairs that capture the key information and concepts discussed.

TRANSCRIPT:
{transcript[:8000]}

Please generate exactly {num_questions} question-answer pairs in the following JSON format:
{{
    "qa_pairs": [
        {{"question": "question text here", "answer": "answer text here"}}
    ]
}}

Ensure questions are specific, answerable from the transcript, and cover diverse topics. Answers should be concise but complete."""

        llm_chat = LlmChat(
            api_key=EMERGENT_LLM_KEY,
            session_id="qa_generation",
            system_message="You are an expert at analyzing video transcripts and creating educational Q&A content."
        ).with_model("gemini", "gemini-2.0-flash-exp")

        import asyncio
        messages = asyncio.run(llm_chat.get_messages())
        asyncio.run(llm_chat._add_user_message(messages, UserMessage(text=prompt)))
        response = asyncio.run(llm_chat._execute_completion(messages))
        
        response_text = response.choices[0].message.content
        json_start = response_text.find("{")
        json_end = response_text.rfind("}") + 1
        
        if json_start == -1 or json_end == 0:
            raise ValueError("Could not find JSON in Gemini response")
        
        json_str = response_text[json_start:json_end]
        qa_data = json.loads(json_str)
        return qa_data.get("qa_pairs", [])
    except Exception as e:
        logger.error(f"Error generating Q&A: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error generating Q&A. Please try again."
        )

def generate_pdf(qa_pairs: List[dict], video_url: str) -> io.BytesIO:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter, rightMargin=72, leftMargin=72, topMargin=72, bottomMargin=18)
    
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        'CustomTitle',
        parent=styles['Heading1'],
        fontSize=24,
        textColor='#1a1a1a',
        spaceAfter=30,
        alignment=TA_CENTER
    )
    question_style = ParagraphStyle(
        'Question',
        parent=styles['Heading2'],
        fontSize=14,
        textColor='#2563eb',
        spaceAfter=10,
        spaceBefore=20
    )
    answer_style = ParagraphStyle(
        'Answer',
        parent=styles['BodyText'],
        fontSize=11,
        textColor='#374151',
        spaceAfter=15,
        alignment=TA_LEFT
    )
    
    story = []
    story.append(Paragraph("Video Notes - Q&A Format", title_style))
    story.append(Paragraph(f"<b>Source:</b> {video_url}", styles['Normal']))
    story.append(Spacer(1, 0.3*inch))
    
    for i, qa in enumerate(qa_pairs, 1):
        story.append(Paragraph(f"<b>Q{i}:</b> {qa['question']}", question_style))
        story.append(Paragraph(f"<b>A:</b> {qa['answer']}", answer_style))
    
    doc.build(story)
    buffer.seek(0)
    return buffer

# Auth Routes
@api_router.post("/auth/register")
async def register(user_data: UserRegister):
    existing_user = await db.users.find_one({"email": user_data.email}, {"_id": 0})
    if existing_user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")
    
    user = User(
        email=user_data.email,
        name=user_data.name,
        password_hash=hash_password(user_data.password)
    )
    
    await db.users.insert_one(user.model_dump())
    token = create_token(user.id)
    
    return {"token": token, "user": {"id": user.id, "email": user.email, "name": user.name}}

@api_router.post("/auth/login")
async def login(credentials: UserLogin):
    user = await db.users.find_one({"email": credentials.email}, {"_id": 0})
    if not user or not verify_password(credentials.password, user['password_hash']):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    
    token = create_token(user['id'])
    return {"token": token, "user": {"id": user['id'], "email": user['email'], "name": user['name']}}

# Notes Routes
@api_router.post("/notes/generate")
async def generate_notes(request: GenerateNotesRequest, user_id: str = Depends(get_current_user)):
    try:
        video_id = extract_video_id(request.youtube_url)
        transcript = get_youtube_transcript(video_id)
        qa_pairs = generate_qa_with_gemini(transcript, request.num_questions)
        
        note = Note(
            user_id=user_id,
            video_id=video_id,
            video_url=request.youtube_url,
            transcript=transcript,
            qa_pairs=qa_pairs,
            num_questions=request.num_questions
        )
        
        await db.notes.insert_one(note.model_dump())
        
        return {
            "id": note.id,
            "video_id": note.video_id,
            "video_url": note.video_url,
            "qa_pairs": note.qa_pairs,
            "num_questions": note.num_questions,
            "created_at": note.created_at
        }
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        logger.error(f"Error generating notes: {str(e)}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Error generating notes")

@api_router.get("/notes", response_model=List[NoteResponse])
async def get_notes(user_id: str = Depends(get_current_user)):
    notes = await db.notes.find({"user_id": user_id}, {"_id": 0}).sort("created_at", -1).to_list(100)
    return [NoteResponse(
        id=note['id'],
        video_id=note['video_id'],
        video_url=note['video_url'],
        num_questions=note['num_questions'],
        created_at=note['created_at']
    ) for note in notes]

@api_router.get("/notes/{note_id}/download")
async def download_note(note_id: str, user_id: str = Depends(get_current_user)):
    note = await db.notes.find_one({"id": note_id, "user_id": user_id}, {"_id": 0})
    if not note:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found")
    
    pdf_buffer = generate_pdf(note['qa_pairs'], note['video_url'])
    
    return StreamingResponse(
        pdf_buffer,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=notes_{note['video_id']}.pdf"}
    )

@api_router.get("/")
async def root():
    return {"message": "YouTube Notes API"}

app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()