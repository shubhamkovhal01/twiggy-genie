"""Sign-up, log-in, profile, and the check for "who is calling"."""

import hashlib
import hmac
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import find_user, hash_token
from app.db import engine
from app.models import CartItem, Chat, LoginToken, Restaurant, User, UserName
from app.safety import clean_allergens

router = APIRouter()
bearer = HTTPBearer()


def get_session():
    with Session(engine) as session:
        yield session


def current_user(
    auth: HTTPAuthorizationCredentials = Depends(bearer),
    session: Session = Depends(get_session),
):
    user = find_user(session, f"Bearer {auth.credentials}")
    if user is None:
        raise HTTPException(401, "invalid token")
    return user


def hash_password(password, salt=None):
    """Slow, salted hash: a leaked database does not reveal passwords."""
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}:{digest.hex()}"


def password_matches(password, stored):
    salt = bytes.fromhex(stored.split(":")[0])
    return hmac.compare_digest(hash_password(password, salt), stored)


class Profile(BaseModel):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: list[str] = []
    city: str
    budget: int = Field(500, gt=0)
    address: str | None = Field(None, max_length=200)
    name: str | None = Field(None, max_length=40)


class Login(BaseModel):
    email: str = Field(max_length=100, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=100)


class SignUp(Profile, Login):
    pass


def checked_profile(session, profile):
    """Profile fields ready for the database, or a clear 422 error."""
    try:
        allergens = clean_allergens(profile.allergens)
    except ValueError as error:
        raise HTTPException(422, str(error))
    city = session.scalar(
        select(Restaurant.city).where(func.lower(Restaurant.city) == profile.city.strip().lower())
    )
    if city is None:
        raise HTTPException(422, f"we do not deliver in {profile.city}")
    return {"diet": profile.diet, "allergens": allergens, "city": city, "budget": profile.budget,
            "address": (profile.address or "").strip() or None}


def save_name(session, user, name):
    """None means "leave it as it is"; an empty name means Guest."""
    if name is None:
        return
    row = session.get(UserName, user.id)
    if not name.strip():
        if row:
            session.delete(row)
    elif row:
        row.name = name.strip()
    else:
        session.add(UserName(user_id=user.id, name=name.strip()))


def new_login(session, user):
    token = secrets.token_urlsafe(32)
    session.add(LoginToken(token_hash=hash_token(token), user_id=user.id))
    session.commit()
    return {"token": token}


@router.post("/api/eval/token")
def create_eval_user(profile: Profile, session: Session = Depends(get_session)):
    token = secrets.token_urlsafe(32)
    session.add(User(token_hash=hash_token(token), **checked_profile(session, profile)))
    session.commit()
    return {"token": token}


@router.post("/api/auth/signup")
def sign_up(body: SignUp, session: Session = Depends(get_session)):
    email = body.email.lower()
    taken = HTTPException(409, "this email already has an account, log in instead")
    if session.scalar(select(User).where(User.email == email)):
        raise taken
    # token_hash must be filled: this random one is thrown away, logins have their own tokens
    user = User(email=email, password_hash=hash_password(body.password),
                token_hash=hash_token(secrets.token_urlsafe(32)), **checked_profile(session, body))
    session.add(user)
    try:
        session.commit()
    except IntegrityError:  # two sign-ups at the same moment
        raise taken
    save_name(session, user, body.name)
    return new_login(session, user)


@router.post("/api/auth/login")
def log_in(body: Login, session: Session = Depends(get_session)):
    user = session.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not password_matches(body.password, user.password_hash):
        raise HTTPException(401, "wrong email or password. New here? Sign up below.")  # never say which one was wrong
    return new_login(session, user)


@router.post("/api/auth/logout")
def log_out(
    auth: HTTPAuthorizationCredentials = Depends(bearer),
    session: Session = Depends(get_session),
):
    session.execute(delete(LoginToken).where(LoginToken.token_hash == hash_token(auth.credentials)))
    session.commit()
    return {"ok": True}


def show_profile(session, user):
    row = session.get(UserName, user.id)
    return {"name": row.name if row else None, "email": user.email, "diet": user.diet, "allergens": user.allergens,
            "city": user.city, "budget": user.budget, "address": user.address}


@router.get("/api/profile")
def get_profile(user: User = Depends(current_user), session: Session = Depends(get_session)):
    return show_profile(session, user)


@router.put("/api/profile")
def update_profile(
    profile: Profile,
    user: User = Depends(current_user),
    session: Session = Depends(get_session),
):
    rules = (user.diet, sorted(user.allergens), user.city)
    for field, value in checked_profile(session, profile).items():
        setattr(user, field, value)
    if rules != (user.diet, sorted(user.allergens), user.city):
        # the old cart and chat were made under the old rules, so start clean
        session.execute(delete(CartItem).where(CartItem.user_id == user.id))
        session.execute(delete(Chat).where(Chat.user_id == user.id))
    elif chat := session.get(Chat, user.id):
        chat.pending = None  # a new address needs a new bill before "yes"
    save_name(session, user, profile.name)
    session.commit()
    return show_profile(session, user)