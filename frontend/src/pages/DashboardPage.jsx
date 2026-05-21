import { useState, useEffect, useCallback } from 'react';
import Sidebar from '../components/Sidebar';
import ChatPanel from '../components/ChatPanel';
import GraphCanvas from '../components/GraphCanvas';
import NodeDetailPanel from '../components/NodeDetailPanel';
import api from '../api/client';
import './DashboardPage.css';

export default function DashboardPage() {
  const [documents, setDocuments] = useState([]);
  const [selectedDocId, setSelectedDocId] = useState(null);
  const [graphData, setGraphData] = useState({ nodes: [], edges: [] });
  const [selectedNode, setSelectedNode] = useState(null);
  const [graphLoading, setGraphLoading] = useState(false);
  const processingCount = documents.filter(d => d.status === 'processing').length;

  // Fetch documents
  const fetchDocuments = useCallback(async () => {
    try {
      const res = await api.get('/documents/');
      setDocuments(res.data);
    } catch (err) {
      console.error('Failed to fetch documents:', err);
    }
  }, []);

  // Fetch graph data
  const fetchGraph = useCallback(async () => {
    setGraphLoading(true);
    try {
      const params = selectedDocId ? { document_id: selectedDocId } : {};
      const res = await api.get('/graph', { params });
      setGraphData({ nodes: res.data.nodes || [], edges: res.data.edges || [] });
    } catch (err) {
      console.error('Failed to fetch graph:', err);
      setGraphData({ nodes: [], edges: [] });
    } finally {
      setGraphLoading(false);
    }
  }, [selectedDocId]);

  useEffect(() => { fetchDocuments(); }, [fetchDocuments]);
  useEffect(() => { fetchGraph(); }, [fetchGraph]);

  // Poll for processing documents
  useEffect(() => {
    const processing = documents.filter(d => d.status === 'processing');
    if (processing.length === 0) return;
    const interval = setInterval(() => {
      fetchDocuments();
      fetchGraph();
    }, 3000);
    return () => clearInterval(interval);
  }, [documents, fetchDocuments, fetchGraph]);

  const handleUploadComplete = () => {
    fetchDocuments();
    setTimeout(fetchGraph, 1000);
  };

  const handleDeleteDoc = async (docId) => {
    try {
      await api.delete(`/documents/${docId}`);
      if (selectedDocId === docId) setSelectedDocId(null);
      fetchDocuments();
      fetchGraph();
    } catch (err) {
      console.error('Failed to delete:', err);
    }
  };

  const handleNodeClick = (node) => {
    setSelectedNode(node);
  };

  return (
    <div className="dashboard">
      <div className="cyber-grid-bg" />
      <Sidebar
        documents={documents}
        selectedDocId={selectedDocId}
        onSelectDoc={setSelectedDocId}
        onDeleteDoc={handleDeleteDoc}
        onUploadComplete={handleUploadComplete}
      />
      <main className="dashboard-main">
        <GraphCanvas
          graphData={graphData}
          loading={graphLoading}
          onNodeClick={handleNodeClick}
          selectedNode={selectedNode}
          processingCount={processingCount}
        />
        {selectedNode && (
          <NodeDetailPanel
            nodeId={selectedNode.id}
            onClose={() => setSelectedNode(null)}
          />
        )}
      </main>
      <ChatPanel selectedDocId={selectedDocId} />
    </div>
  );
}
