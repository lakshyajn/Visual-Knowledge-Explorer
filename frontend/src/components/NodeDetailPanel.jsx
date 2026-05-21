import { useState, useEffect } from 'react';
import { motion } from 'framer-motion';
import api from '../api/client';
import { ENTITY_COLORS } from '../utils/constants';
import './NodeDetailPanel.css';

export default function NodeDetailPanel({ nodeId, onClose }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!nodeId) return;
    setLoading(true);
    api.get(`/graph/node/${nodeId}`)
      .then(res => setData(res.data))
      .catch(err => console.error('Failed to load node detail:', err))
      .finally(() => setLoading(false));
  }, [nodeId]);

  if (!nodeId) return null;

  return (
    <motion.div
      className="node-detail-panel glass-panel"
      initial={{ opacity: 0, x: 40 }}
      animate={{ opacity: 1, x: 0 }}
      exit={{ opacity: 0, x: 40 }}
      transition={{ duration: 0.25 }}
    >
      <div className="ndp-header">
        <h3>Node Detail</h3>
        <button className="ndp-close" onClick={onClose}>✕</button>
      </div>

      {loading && (
        <div className="ndp-loading">
          <div className="spinner" style={{ width: 20, height: 20 }} />
        </div>
      )}

      {!loading && data && (
        <div className="ndp-body">
          {/* Entity info */}
          <div className="ndp-entity">
            <div
              className="ndp-entity-dot"
              style={{ background: ENTITY_COLORS[data.node?.entity_type] || ENTITY_COLORS.DEFAULT }}
            />
            <div>
              <h4 className="ndp-entity-name">{data.node?.label}</h4>
              <span className="ndp-entity-type">{data.node?.entity_type}</span>
            </div>
          </div>

          {/* Summary */}
          {data.node?.summary && (
            <div className="ndp-section">
              <h5 className="ndp-section-title">AI Summary</h5>
              <p className="ndp-summary">{data.node.summary}</p>
            </div>
          )}

          {/* Connected entities */}
          {data.neighbors?.length > 0 && (
            <div className="ndp-section">
              <h5 className="ndp-section-title">Connected Entities ({data.neighbors.length})</h5>
              <div className="ndp-neighbors">
                {data.neighbors.slice(0, 15).map((n) => (
                  <div key={n.id} className="ndp-neighbor">
                    <span
                      className="ndp-neighbor-dot"
                      style={{ background: ENTITY_COLORS[n.entity_type] || ENTITY_COLORS.DEFAULT }}
                    />
                    <span className="ndp-neighbor-name">{n.label}</span>
                    <span className="ndp-neighbor-type">{n.entity_type}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Relationships */}
          {data.edges?.length > 0 && (
            <div className="ndp-section">
              <h5 className="ndp-section-title">Relationships ({data.edges.length})</h5>
              <div className="ndp-edges">
                {data.edges.slice(0, 15).map((e, i) => (
                  <div key={i} className="ndp-edge">
                    <span className="ndp-edge-src">{e.source}</span>
                    <span className="ndp-edge-rel">— {e.relation} →</span>
                    <span className="ndp-edge-tgt">{e.target}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Source chunks */}
          {data.source_chunks?.length > 0 && (
            <div className="ndp-section">
              <h5 className="ndp-section-title">Source Text</h5>
              <div className="ndp-chunks">
                {data.source_chunks.map((c, i) => (
                  <div key={i} className="ndp-chunk">{c.substring(0, 250)}...</div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {!loading && !data && (
        <div className="ndp-empty">Could not load node details.</div>
      )}
    </motion.div>
  );
}
