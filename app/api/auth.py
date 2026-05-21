"""
api/auth.py
───────────
Authentication endpoints:
  POST /auth/register  — Create a new user account
  POST /auth/login     — Authenticate and receive JWT
  GET  /auth/me        — Get current user profile
"""

import uuid
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Depends, status

from app.models.schemas import UserCreate, UserLogin, TokenResponse, UserProfile
from app.services.neo4j_service import Neo4jService
from app.services.auth_utils import (
    hash_password,
    verify_password,
    create_access_token,
    get_current_user,
)
from app.dependencies import get_neo4j_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    data: UserCreate,
    neo4j: Neo4jService = Depends(get_neo4j_service),
):
    """Create a new user account and return a JWT token."""
    # Check if user already exists
    existing = await neo4j.get_user_by_email(data.email)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user_id = str(uuid.uuid4())
    password_hash = hash_password(data.password)

    await neo4j.create_user(
        user_id=user_id,
        email=data.email,
        username=data.username,
        password_hash=password_hash,
    )

    token = create_access_token(user_id=user_id, email=data.email)

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user_id=user_id,
        username=data.username,
        email=data.email,
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    data: UserLogin,
    neo4j: Neo4jService = Depends(get_neo4j_service),
):
    """Authenticate a user and return a JWT token."""
    user = await neo4j.get_user_by_email(data.email)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not verify_password(data.password, user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    token = create_access_token(user_id=user["id"], email=user["email"])

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user_id=user["id"],
        username=user.get("username", ""),
        email=user["email"],
    )


@router.get("/me", response_model=UserProfile)
async def get_me(
    current_user: dict = Depends(get_current_user),
    neo4j: Neo4jService = Depends(get_neo4j_service),
):
    """Get the currently authenticated user's profile."""
    user = await neo4j.get_user_by_email(current_user["email"])
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    return UserProfile(
        user_id=user["id"],
        email=user["email"],
        username=user.get("username", ""),
        created_at=user.get("created_at", ""),
    )
