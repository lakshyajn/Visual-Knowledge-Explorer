import { useState, useRef, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import ReactMarkdown from 'react-markdown';
import api from '../api/client';
import './ChatPanel.css';

export default function ChatPanel({ selectedDocId }) {
  const [messages, setMessages] = useState([
    { role: 'ai', text: "Welcome to **Nexus Graph**. Upload documents and ask me anything — I'll use the knowledge graph to give you context-rich answers.", reasoning: [] }
  ]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const endRef = useRef(null);
  const inputRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const sendMessage = async () => {
    const q = input.trim();
    if (!q || loading) return;

    setMessages(prev => [...prev, { role: 'user', text: q }]);
    setInput('');
    setLoading(true);

    try {
      const res = await api.post('/query', {
        question: q,
        document_id: selectedDocId || null,
        max_hops: 2,
      });
      const data = res.data;
      setMessages(prev => [...prev, {
        role: 'ai',
        text: data.answer,
        reasoning: data.reasoning_path || [],
        sources: data.source_chunks || [],
        confidence: data.confidence,
      }]);
    } catch (err) {
      setMessages(prev => [...prev, {
        role: 'ai',
        text: 'Sorry, I encountered an error processing your question. Please try again.',
        isError: true,
      }]);
    } finally {
      setLoading(false);
    }
  };

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  };

  return (
    <aside className="chat-panel glass-panel">
      <div className="chat-header">
        <h3>AI Assistant</h3>
        <span className="chat-status">
          <span className="status-dot" />
          Graph RAG
        </span>
      </div>

      <div className="chat-messages">
        <AnimatePresence>
          {messages.map((msg, i) => (
            <motion.div
              key={i}
              className={`chat-msg ${msg.role} ${msg.isError ? 'error' : ''}`}
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.2 }}
            >
              {msg.role === 'ai' && <div className="msg-avatar">⬡</div>}
              <div className="msg-content">
                <ReactMarkdown>{msg.text}</ReactMarkdown>

                {msg.reasoning?.length > 0 && (
                  <div className="reasoning-path">
                    <span className="reasoning-label">Reasoning path:</span>
                    <div className="reasoning-chain">
                      {msg.reasoning.map((r, j) => (
                        <span key={j} className="reasoning-node">
                          {r}{j < msg.reasoning.length - 1 && <span className="reasoning-arrow"> → </span>}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {msg.confidence != null && (
                  <div className="confidence-badge">
                    Confidence: {Math.round(msg.confidence * 100)}%
                  </div>
                )}

                {msg.sources?.length > 0 && (
                  <details className="sources-accordion">
                    <summary>View {msg.sources.length} source chunks</summary>
                    <div className="sources-list">
                      {msg.sources.map((s, j) => (
                        <div key={j} className="source-chunk">{s.substring(0, 200)}...</div>
                      ))}
                    </div>
                  </details>
                )}
              </div>
            </motion.div>
          ))}
        </AnimatePresence>

        {loading && (
          <div className="chat-msg ai">
            <div className="msg-avatar">⬡</div>
            <div className="msg-content">
              <div className="typing-indicator">
                <span /><span /><span />
              </div>
            </div>
          </div>
        )}

        <div ref={endRef} />
      </div>

      <div className="chat-input-bar">
        <textarea
          ref={inputRef}
          className="cyber-input chat-textarea"
          placeholder="Ask about your documents..."
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          rows={1}
        />
        <button className="btn-neon primary send-btn" onClick={sendMessage} disabled={loading || !input.trim()}>
          ➤
        </button>
      </div>
    </aside>
  );
}
