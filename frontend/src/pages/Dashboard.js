import { useState, useEffect } from 'react';
import axios from 'axios';
import { Button } from '../components/ui/button';
import { Input } from '../components/ui/input';
import { toast } from 'sonner';
import { Download, LogOut, Video, FileText, Loader2 } from 'lucide-react';

const Dashboard = ({ user, onLogout, API, token }) => {
  const [youtubeUrl, setYoutubeUrl] = useState('');
  const [numQuestions, setNumQuestions] = useState(10);
  const [loading, setLoading] = useState(false);
  const [notes, setNotes] = useState([]);
  const [generatedNote, setGeneratedNote] = useState(null);

  useEffect(() => {
    fetchNotes();
  }, []);

  const fetchNotes = async () => {
    try {
      const response = await axios.get(`${API}/notes`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      setNotes(response.data);
    } catch (error) {
      console.error('Error fetching notes:', error);
    }
  };

  const handleGenerate = async (e) => {
    e.preventDefault();
    setLoading(true);
    setGeneratedNote(null);

    try {
      const response = await axios.post(
        `${API}/notes/generate`,
        { youtube_url: youtubeUrl, num_questions: numQuestions },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      
      toast.success('Notes generated successfully!');
      setGeneratedNote(response.data);
      setYoutubeUrl('');
      fetchNotes();
    } catch (error) {
      toast.error(error.response?.data?.detail || 'Failed to generate notes');
    } finally {
      setLoading(false);
    }
  };

  const handleDownload = async (noteId) => {
    try {
      const response = await axios.get(`${API}/notes/${noteId}/download`, {
        headers: { Authorization: `Bearer ${token}` },
        responseType: 'blob'
      });
      
      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', `notes_${noteId}.pdf`);
      document.body.appendChild(link);
      link.click();
      link.remove();
      toast.success('PDF downloaded successfully!');
    } catch (error) {
      toast.error('Failed to download PDF');
    }
  };

  return (
    <div className="dashboard-container">
      <div className="dashboard-background">
        <div className="gradient-orb orb-1"></div>
        <div className="gradient-orb orb-2"></div>
      </div>

      <header className="dashboard-header" data-testid="dashboard-header">
        <div className="header-content">
          <h1 className="header-title" data-testid="app-title">YouTube Notes Generator</h1>
          <div className="header-user">
            <span className="user-name" data-testid="user-name">Welcome, {user?.name}</span>
            <Button 
              onClick={onLogout} 
              variant="outline" 
              size="sm" 
              className="logout-btn"
              data-testid="logout-button"
            >
              <LogOut size={16} />
              Logout
            </Button>
          </div>
        </div>
      </header>

      <main className="dashboard-main">
        <div className="generator-section" data-testid="generator-section">
          <div className="generator-card">
            <div className="card-icon-wrapper">
              <Video className="card-icon" size={32} />
            </div>
            <h2 className="section-title" data-testid="generator-title">Generate Notes</h2>
            <p className="section-description" data-testid="generator-description">
              Paste a YouTube video link and specify how many questions you'd like
            </p>

            <form onSubmit={handleGenerate} className="generator-form">
              <div className="form-group">
                <label htmlFor="youtube-url" data-testid="url-label">YouTube URL</label>
                <Input
                  id="youtube-url"
                  data-testid="youtube-url-input"
                  type="url"
                  placeholder="https://www.youtube.com/watch?v=..."
                  value={youtubeUrl}
                  onChange={(e) => setYoutubeUrl(e.target.value)}
                  required
                  disabled={loading}
                />
              </div>

              <div className="form-group">
                <label htmlFor="num-questions" data-testid="questions-label">
                  Number of Questions: <span className="question-count">{numQuestions}</span>
                </label>
                <input
                  id="num-questions"
                  data-testid="num-questions-input"
                  type="range"
                  min="1"
                  max="50"
                  value={numQuestions}
                  onChange={(e) => setNumQuestions(parseInt(e.target.value))}
                  className="range-slider"
                  disabled={loading}
                />
                <div className="range-labels">
                  <span>1</span>
                  <span>50</span>
                </div>
              </div>

              <Button 
                type="submit" 
                className="generate-btn"
                data-testid="generate-button"
                disabled={loading}
              >
                {loading ? (
                  <>
                    <Loader2 className="animate-spin" size={20} />
                    Generating...
                  </>
                ) : (
                  'Generate Notes'
                )}
              </Button>
            </form>
          </div>
        </div>

        {generatedNote && (
          <div className="generated-note-section" data-testid="generated-note">
            <div className="generated-card">
              <h3 className="generated-title" data-testid="generated-note-title">Generated Q&A</h3>
              <div className="qa-list" data-testid="qa-list">
                {generatedNote.qa_pairs.map((qa, index) => (
                  <div key={index} className="qa-item" data-testid={`qa-item-${index}`}>
                    <div className="question" data-testid={`question-${index}`}>
                      <span className="q-label">Q{index + 1}:</span> {qa.question}
                    </div>
                    <div className="answer" data-testid={`answer-${index}`}>
                      <span className="a-label">A:</span> {qa.answer}
                    </div>
                  </div>
                ))}
              </div>
              <Button 
                onClick={() => handleDownload(generatedNote.id)} 
                className="download-btn"
                data-testid="download-generated-button"
              >
                <Download size={18} />
                Download PDF
              </Button>
            </div>
          </div>
        )}

        <div className="notes-history" data-testid="notes-history">
          <div className="history-header">
            <FileText size={24} />
            <h2 className="history-title" data-testid="history-title">Your Notes</h2>
          </div>

          {notes.length === 0 ? (
            <div className="empty-state" data-testid="empty-state">
              <p>No notes yet. Generate your first one above!</p>
            </div>
          ) : (
            <div className="notes-grid" data-testid="notes-grid">
              {notes.map((note) => (
                <div key={note.id} className="note-card" data-testid={`note-card-${note.id}`}>
                  <div className="note-info">
                    <h4 className="note-video-id" data-testid={`note-video-${note.id}`}>Video: {note.video_id}</h4>
                    <p className="note-meta" data-testid={`note-meta-${note.id}`}>
                      {note.num_questions} questions • {new Date(note.created_at).toLocaleDateString()}
                    </p>
                  </div>
                  <Button 
                    onClick={() => handleDownload(note.id)} 
                    variant="outline" 
                    size="sm"
                    className="note-download-btn"
                    data-testid={`download-button-${note.id}`}
                  >
                    <Download size={16} />
                    PDF
                  </Button>
                </div>
              ))}
            </div>
          )}
        </div>
      </main>
    </div>
  );
};

export default Dashboard;