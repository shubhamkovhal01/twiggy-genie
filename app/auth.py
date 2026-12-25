"""Tokens: the same login works for the API and the MCP server."""

import hashlib

from sqlalchemy import select

from app.models import User


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def find_user(session, authorization):
    """authorization is the header text: 'Bearer <token>'."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    return session.scalar(select(User).where(User.token_hash == hash_token(token)))