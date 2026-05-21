from pydantic import BaseModel, Field, EmailStr
from typing import List, Optional

# ─── Auth Models ──────────────────────────────────────────────────────────────

class UserCreate(BaseModel):
    email: str
    username: str
    password: str = Field(min_length=6)

class UserLogin(BaseModel):
    email: str
    password: str

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str
    username: str
    email: str

class UserProfile(BaseModel):
    user_id: str
    email: str
    username: str
    created_at: str = ""

# ─── Graph Representation Models ──────────────────────────────────────────────

class NodeData(BaseModel):
    id: str
    label: str
    entity_type: str = "CONCEPT"
    summary: Optional[str] = None
    document_ids: List[str] = Field(default_factory=list)
    mention_count: int = 1

class EdgeData(BaseModel):
    source: str
    target: str
    relation: str
    weight: float = 1.0

class GraphResponse(BaseModel):
    nodes: List[NodeData]
    edges: List[EdgeData]
    document_id: Optional[str] = None

class NodeDetailResponse(BaseModel):
    node: NodeData
    neighbors: List[NodeData]
    edges: List[EdgeData]
    source_chunks: List[str] = Field(default_factory=list)

# ─── Query & RAG Models ───────────────────────────────────────────────────────

class QueryRequest(BaseModel):
    question: str
    document_id: Optional[str] = None
    max_hops: int = 2

class QueryResponse(BaseModel):
    answer: str
    confidence: Optional[float] = None
    reasoning_path: List[str] = Field(default_factory=list)
    source_chunks: List[str] = Field(default_factory=list)

# ─── Document Upload Models ───────────────────────────────────────────────────

class DocumentUploadResponse(BaseModel):
    message: str
    document_id: str
    filename: str = ""
    chunk_count: int = 0
    status: str = "processing"

class DocumentStatus(BaseModel):
    document_id: str
    filename: Optional[str] = None
    status: str = "processing"
    node_count: int = 0
    edge_count: int = 0
    created_at: Optional[str] = None
    error: Optional[str] = None