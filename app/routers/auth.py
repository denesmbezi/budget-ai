from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from app.services import supabase_client as sb

router = APIRouter(prefix="/auth", tags=["auth"])


class SignupIn(BaseModel):
    email: str = Field(min_length=3)
    password: str = Field(min_length=6)
    full_name: str = ""


class LoginIn(BaseModel):
    email: str = Field(min_length=3)
    password: str = Field(min_length=1)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=1)


class ProfileIn(BaseModel):
    full_name: str = Field(min_length=1, max_length=100)


class ForgotPasswordIn(BaseModel):
    email: str = Field(min_length=3)


class ChangePasswordIn(BaseModel):
    password: str = Field(min_length=6)


def _format_user(raw: dict) -> dict:
    meta = raw.get("user_metadata") or {}
    return {
        "id": raw.get("id"),
        "email": raw.get("email"),
        "full_name": (meta.get("full_name") or "").strip(),
    }


def _extract_bearer(authorization: Optional[str]) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Please sign in first.")
    token = authorization[7:].strip()
    if not token:
        raise HTTPException(401, "Please sign in first.")
    return token


def _handle_sb_error(err: sb.SupabaseError) -> HTTPException:
    code = err.status_code if err.status_code in (400, 401, 403, 404, 409, 422, 429, 502, 503) else 400
    return HTTPException(code, err.message)


def get_current_user(authorization: Optional[str] = Header(default=None)) -> dict:
    token = _extract_bearer(authorization)
    try:
        raw = sb.get_user(token)
    except sb.SupabaseError as err:
        if err.status_code in (401, 403):
            raise HTTPException(401, "Your session expired. Please sign in again.")
        raise _handle_sb_error(err)
    user = _format_user(raw)
    if not user["id"]:
        raise HTTPException(401, "Invalid session. Please sign in again.")
    user["access_token"] = token
    return user


def _session_response(data: dict) -> dict:
    return {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token"),
        "expires_in": data.get("expires_in"),
        "user": _format_user(data.get("user") or {}),
    }


@router.post("/signup")
def signup(payload: SignupIn):
    email = payload.email.strip().lower()
    full_name = payload.full_name.strip()
    try:
        data = sb.signup(email, payload.password, full_name)
    except sb.SupabaseError as err:
        raise _handle_sb_error(err)

    # Supabase returns a session immediately if email confirmation is disabled;
    # otherwise it returns only the user object with no access_token.
    if data.get("access_token"):
        return {**_session_response(data), "needs_email_confirmation": False}
    return {
        "needs_email_confirmation": True,
        "message": "Account created! Check your email to confirm your account before signing in.",
        "user": _format_user(data.get("user") or data),
    }


@router.post("/login")
def login(payload: LoginIn):
    try:
        data = sb.signin(payload.email.strip().lower(), payload.password)
    except sb.SupabaseError as err:
        raise _handle_sb_error(err)
    if not data.get("access_token"):
        raise HTTPException(401, "Could not sign in. Please check your credentials.")
    return _session_response(data)


@router.post("/refresh")
def refresh(payload: RefreshIn):
    try:
        data = sb.refresh_session(payload.refresh_token)
    except sb.SupabaseError as err:
        if err.status_code in (400, 401, 403):
            raise HTTPException(401, "Session expired. Please sign in again.")
        raise _handle_sb_error(err)
    if not data.get("access_token"):
        raise HTTPException(401, "Session expired. Please sign in again.")
    return _session_response(data)


@router.post("/logout")
def logout(user: dict = Depends(get_current_user)):
    try:
        sb.signout(user["access_token"])
    except sb.SupabaseError:
        pass
    return {"ok": True}


@router.get("/me")
def me(user: dict = Depends(get_current_user)):
    full_name = user["full_name"]
    try:
        rows = sb.select(
            "profiles",
            user["access_token"],
            params={"select": "full_name", "id": f"eq.{user['id']}", "limit": "1"},
        )
        if rows and rows[0].get("full_name"):
            full_name = rows[0]["full_name"]
    except sb.SupabaseError:
        pass
    return {"id": user["id"], "email": user["email"], "full_name": full_name}


@router.patch("/me")
def update_me(payload: ProfileIn, user: dict = Depends(get_current_user)):
    full_name = payload.full_name.strip()
    try:
        sb.update_auth_user(user["access_token"], {"data": {"full_name": full_name}})
        sb.upsert(
            "profiles",
            user["access_token"],
            {"id": user["id"], "full_name": full_name},
            on_conflict="id",
        )
    except sb.SupabaseError as err:
        raise _handle_sb_error(err)
    return {"id": user["id"], "email": user["email"], "full_name": full_name}


@router.post("/forgot-password")
def forgot_password(payload: ForgotPasswordIn):
    try:
        sb.recover_password(payload.email.strip().lower())
    except sb.SupabaseError as err:
        raise _handle_sb_error(err)
    return {"ok": True, "message": "If that email exists, a password reset link has been sent."}


@router.post("/change-password")
def change_password(payload: ChangePasswordIn, user: dict = Depends(get_current_user)):
    try:
        sb.update_auth_user(user["access_token"], {"password": payload.password})
    except sb.SupabaseError as err:
        raise _handle_sb_error(err)
    return {"ok": True, "message": "Password updated successfully."}
