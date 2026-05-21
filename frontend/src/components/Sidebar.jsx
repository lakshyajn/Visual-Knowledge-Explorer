import { useState } from 'react';
import { useAuth } from '../contexts/AuthContext';
import FileUpload from './FileUpload';
import { FILE_ICONS } from '../utils/constants';
import { motion, AnimatePresence } from 'framer-motion';
import './Sidebar.css';

export default function Sidebar({ documents, selectedDocId, onSelectDoc, onDeleteDoc, onUploadComplete }) {
  const { user, logout } = useAuth();
  const [showUpload, setShowUpload] = useState(false);

  const getFileExt = (filename) => {
    if (!filename) return '';
    const dot = filename.lastIndexOf('.');
    return dot >= 0 ? filename.substring(dot).toLowerCase() : '';
  };

  return (
    <aside className="sidebar glass-panel">
      {/* Header */}
      <div className="sidebar-header">
        <div className="sidebar-brand">
          <span className="brand-icon">⬡</span>
          <span className="brand-text text-gradient">NEXUS</span>
        </div>
        <div className="user-info">
          <span className="user-name">{user?.username || 'User'}</span>
          <button className="logout-btn" onClick={logout} title="Sign out">⏻</button>
        </div>
      </div>

      {/* Document Filter */}
      <div className="doc-filter">
        <button
          className={`filter-btn ${!selectedDocId ? 'active' : ''}`}
          onClick={() => onSelectDoc(null)}
        >
          All Documents
        </button>
      </div>

      {/* Document List */}
      <div className="doc-list">
        <AnimatePresence>
          {documents.map((doc) => (
            <motion.div
              key={doc.document_id}
              className={`doc-item ${selectedDocId === doc.document_id ? 'selected' : ''}`}
              onClick={() => onSelectDoc(doc.document_id)}
              initial={{ opacity: 0, x: -20 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, x: -20 }}
              layout
            >
              <div className="doc-item-icon">
                {FILE_ICONS[getFileExt(doc.filename)] || '📄'}
              </div>
              <div className="doc-item-info">
                <span className="doc-item-name">{doc.filename || 'Untitled'}</span>
                <span className={`badge ${doc.status}`}>{doc.status}</span>
              </div>
              <button
                className="doc-delete-btn"
                onClick={(e) => { e.stopPropagation(); onDeleteDoc(doc.document_id); }}
                title="Delete document"
              >
                ✕
              </button>
            </motion.div>
          ))}
        </AnimatePresence>

        {documents.length === 0 && (
          <div className="empty-state">
            <span className="empty-icon">📂</span>
            <p>No documents yet</p>
            <p className="empty-hint">Upload files to build your knowledge graph</p>
          </div>
        )}
      </div>

      {/* Upload Toggle */}
      <div className="sidebar-footer">
        <button className="btn-neon primary upload-toggle-btn" onClick={() => setShowUpload(!showUpload)}>
          {showUpload ? '✕ Close' : '+ Upload Files'}
        </button>
      </div>

      <AnimatePresence>
        {showUpload && (
          <motion.div
            className="upload-overlay"
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 20 }}
          >
            <FileUpload onUploadComplete={() => { onUploadComplete(); setShowUpload(false); }} />
          </motion.div>
        )}
      </AnimatePresence>
    </aside>
  );
}
