import { useRef, useCallback, useEffect, useState } from 'react';
import ForceGraph2D from 'react-force-graph-2d';
import { ENTITY_COLORS } from '../utils/constants';
import './GraphCanvas.css';

export default function GraphCanvas({ graphData, loading, onNodeClick, selectedNode, processingCount = 0 }) {
  const graphRef = useRef();
  const containerRef = useRef();
  const [dimensions, setDimensions] = useState({ width: 800, height: 600 });
  const [hoveredNode, setHoveredNode] = useState(null);
  const [searchTerm, setSearchTerm] = useState('');

  // Responsive dimensions
  useEffect(() => {
    const obs = new ResizeObserver(entries => {
      for (const entry of entries) {
        setDimensions({
          width: entry.contentRect.width,
          height: entry.contentRect.height,
        });
      }
    });
    if (containerRef.current) obs.observe(containerRef.current);
    return () => obs.disconnect();
  }, []);

  // Transform data for force-graph
  const fgData = {
    nodes: graphData.nodes.map(n => ({
      id: n.id,
      label: n.label,
      entity_type: n.entity_type,
      mention_count: n.mention_count || 1,
      summary: n.summary,
      val: Math.max(2, Math.sqrt(n.mention_count || 1) * 3),
    })),
    links: graphData.edges.map(e => ({
      source: e.source,
      target: e.target,
      relation: e.relation,
      weight: e.weight || 1,
    })),
  };

  // Zoom to fit on data change
  useEffect(() => {
    if (graphRef.current && fgData.nodes.length > 0) {
      setTimeout(() => graphRef.current.zoomToFit(400, 60), 500);
    }
  }, [graphData]);

  const getNodeColor = (node) => {
    if (selectedNode?.id === node.id) return '#ffffff';
    if (searchTerm && node.label.toLowerCase().includes(searchTerm.toLowerCase())) return '#ffe14d';
    return ENTITY_COLORS[node.entity_type] || ENTITY_COLORS.DEFAULT;
  };

  const nodeCanvasObject = useCallback((node, ctx, globalScale) => {
    const size = node.val || 4;
    const color = getNodeColor(node);
    const isHovered = hoveredNode?.id === node.id;
    const isSelected = selectedNode?.id === node.id;
    const fontSize = Math.max(10 / globalScale, 3);

    // Glow
    ctx.beginPath();
    ctx.arc(node.x, node.y, size + (isHovered || isSelected ? 4 : 1.5), 0, 2 * Math.PI);
    ctx.fillStyle = color.replace(')', ', 0.15)').replace('rgb', 'rgba').replace('#', '');
    const glowGrad = ctx.createRadialGradient(node.x, node.y, size * 0.5, node.x, node.y, size + 6);
    glowGrad.addColorStop(0, `${color}33`);
    glowGrad.addColorStop(1, 'transparent');
    ctx.fillStyle = glowGrad;
    ctx.fill();

    // Node circle
    ctx.beginPath();
    ctx.arc(node.x, node.y, size, 0, 2 * Math.PI);
    ctx.fillStyle = color;
    ctx.fill();

    if (isSelected) {
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 2 / globalScale;
      ctx.stroke();
    }

    // Label
    if (globalScale > 0.6 || isHovered || isSelected) {
      ctx.font = `${isHovered || isSelected ? 'bold ' : ''}${fontSize}px Inter, sans-serif`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'top';
      ctx.fillStyle = isHovered || isSelected ? '#ffffff' : 'rgba(224,224,236,0.8)';
      ctx.fillText(node.label, node.x, node.y + size + 3);
    }
  }, [hoveredNode, selectedNode, searchTerm]);

  const linkCanvasObject = useCallback((link, ctx, globalScale) => {
    const start = link.source;
    const end = link.target;
    if (typeof start !== 'object' || typeof end !== 'object') return;

    ctx.beginPath();
    ctx.moveTo(start.x, start.y);
    ctx.lineTo(end.x, end.y);
    ctx.strokeStyle = 'rgba(0, 240, 255, 0.12)';
    ctx.lineWidth = Math.max(0.5, (link.weight || 1) * 0.5) / globalScale;
    ctx.stroke();

    // Edge label on hover
    if (globalScale > 1.2) {
      const mx = (start.x + end.x) / 2;
      const my = (start.y + end.y) / 2;
      const fontSize = Math.max(8 / globalScale, 2.5);
      ctx.font = `${fontSize}px Inter, sans-serif`;
      ctx.textAlign = 'center';
      ctx.fillStyle = 'rgba(152,152,176,0.6)';
      ctx.fillText(link.relation, mx, my);
    }
  }, []);

  return (
    <div className="graph-canvas" ref={containerRef}>
      <div className="scanline-overlay" />

      {/* Search overlay */}
      <div className="graph-search-bar">
        <input
          className="cyber-input graph-search-input"
          placeholder="Search nodes..."
          value={searchTerm}
          onChange={(e) => setSearchTerm(e.target.value)}
        />
        {graphData.nodes.length > 0 && (
          <div className="graph-stats">
            <span>{graphData.nodes.length} nodes</span>
            <span>·</span>
            <span>{graphData.edges.length} edges</span>
          </div>
        )}
      </div>

      {loading && (
        <div className="graph-loading">
          <div className="spinner" style={{ width: 24, height: 24, borderWidth: 2 }} />
          <span>Loading graph...</span>
        </div>
      )}

      {!loading && graphData.nodes.length === 0 && (
        <div className="graph-empty">
          <span className="empty-graph-icon">🕸️</span>
          <h3>{processingCount > 0 ? 'Building Knowledge Graph' : 'No Knowledge Graph Yet'}</h3>
          <p>
            {processingCount > 0
              ? `${processingCount} document${processingCount > 1 ? 's are' : ' is'} still being analyzed. First graphs usually appear in 30-120 seconds, depending on file size and AI latency.`
              : 'Upload documents to start building your graph'}
          </p>
        </div>
      )}

      <ForceGraph2D
        ref={graphRef}
        graphData={fgData}
        width={dimensions.width}
        height={dimensions.height}
        backgroundColor="transparent"
        nodeCanvasObject={nodeCanvasObject}
        nodePointerAreaPaint={(node, color, ctx) => {
          ctx.beginPath();
          ctx.arc(node.x, node.y, node.val + 4, 0, 2 * Math.PI);
          ctx.fillStyle = color;
          ctx.fill();
        }}
        linkCanvasObject={linkCanvasObject}
        linkDirectionalParticles={2}
        linkDirectionalParticleWidth={1.5}
        linkDirectionalParticleColor={() => 'rgba(0, 240, 255, 0.4)'}
        linkDirectionalParticleSpeed={0.003}
        onNodeClick={(node) => onNodeClick?.(node)}
        onNodeHover={(node) => setHoveredNode(node || null)}
        cooldownTicks={100}
        d3AlphaDecay={0.02}
        d3VelocityDecay={0.3}
        enableNodeDrag={true}
      />
    </div>
  );
}
