import { useCallback, useState } from 'react';
import { useDropzone } from 'react-dropzone';
import { motion, AnimatePresence } from 'framer-motion';
import api from '../api/client';
import './FileUpload.css';

export default function FileUpload({ onUploadComplete }) {
  const [uploads, setUploads] = useState([]);

  const onDrop = useCallback(async (acceptedFiles) => {
    const newUploads = acceptedFiles.map(f => ({
      file: f,
      name: f.name,
      status: 'uploading',
      progress: 0,
    }));
    setUploads(prev => [...prev, ...newUploads]);

    for (let i = 0; i < acceptedFiles.length; i++) {
      const file = acceptedFiles[i];
      const formData = new FormData();
      formData.append('file', file);

      try {
        await api.post('/documents/upload', formData, {
          headers: { 'Content-Type': 'multipart/form-data' },
          onUploadProgress: (e) => {
            const pct = Math.round((e.loaded * 100) / e.total);
            setUploads(prev => prev.map(u =>
              u.name === file.name ? { ...u, progress: pct } : u
            ));
          },
        });
        setUploads(prev => prev.map(u =>
          u.name === file.name ? { ...u, status: 'processing' } : u
        ));
      } catch (err) {
        setUploads(prev => prev.map(u =>
          u.name === file.name ? { ...u, status: 'failed' } : u
        ));
      }
    }
    onUploadComplete?.();
  }, [onUploadComplete]);

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: {
      'application/pdf': ['.pdf'],
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx'],
      'text/plain': ['.txt'],
      'text/markdown': ['.md'],
      'application/vnd.openxmlformats-officedocument.presentationml.presentation': ['.pptx'],
      'image/png': ['.png'],
      'image/jpeg': ['.jpg', '.jpeg'],
    },
  });

  return (
    <div className="file-upload glass-panel">
      <div {...getRootProps()} className={`dropzone ${isDragActive ? 'active' : ''}`}>
        <input {...getInputProps()} />
        <div className="dropzone-content">
          <span className="drop-icon">{isDragActive ? '⚡' : '📁'}</span>
          <p className="drop-text">
            {isDragActive ? 'Drop files here' : 'Drag & drop or click'}
          </p>
          <p className="drop-hint">PDF, DOCX, TXT, PPTX, Images</p>
        </div>
      </div>

      <AnimatePresence>
        {uploads.length > 0 && (
          <div className="upload-list">
            {uploads.map((u, i) => (
              <motion.div
                key={u.name + i}
                className="upload-item"
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: 'auto' }}
              >
                <span className="upload-name">{u.name}</span>
                <span className={`badge ${u.status}`}>
                  {u.status === 'uploading' ? `${u.progress}%` : u.status}
                </span>
                {u.status === 'uploading' && (
                  <div className="upload-progress-bar">
                    <div className="upload-progress-fill" style={{ width: `${u.progress}%` }} />
                  </div>
                )}
              </motion.div>
            ))}
          </div>
        )}
      </AnimatePresence>
    </div>
  );
}
