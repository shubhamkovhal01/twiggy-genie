"""Tokens: the same login works for the API and the MCP server."""

import hashlib

from sqlalchemy import select

from app.models import LoginToken, User


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def find_user(session, authorization):
    """authorization is the header text: 'Bearer <token>'."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    hashed = hash_token(token)
    login = session.get(LoginToken, hashed)  # a log-in token
    if login:
        return session.get(User, login.user_id)
    return session.scalar(select(User).where(User.token_hash == hashed))  # an eval token