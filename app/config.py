from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    # Gemini
    gemini_api_key: str
    gemini_model_name: str = "gemini-2.5-flash"
    
    # Neo4j
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_username: str = "neo4j"
    neo4j_password: str
    
    # Vector Store
    chroma_persist_dir: str = "./chroma_db"

    # Document Processing
    upload_dir: str = "./uploads"
    chunk_size: int = 800
    chunk_overlap: int = 100
    similarity_threshold: float = 0.85

    # JWT Authentication
    jwt_secret_key: str = "change-me-in-production-use-a-real-secret"
    jwt_algorithm: str = "HS256"
    jwt_expire_hours: int = 24

    # Pydantic v2 config to read from .env
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

@lru_cache()
def get_settings() -> Settings:
    """
    Creates and caches a singleton instance of the settings.
    Import this function wherever you need config values.
    """
    return Settings()