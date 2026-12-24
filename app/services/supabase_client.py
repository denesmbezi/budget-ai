import os
from typing import Any, Optional

import httpx
from dotenv import load_dotenv

load_dotenv()

_http = httpx.Client(timeout=15.0)


class SupabaseError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def _config() -> tuple[str, str]:
    url = (os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL") or "").strip().rstrip("/")
    key = (
        os.getenv("SUPABASE_KEY")
        or os.getenv("SUPABASE_ANON_KEY")
        or os.getenv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY")
        or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
        or ""
    ).strip()
    if not url or not key:
        raise SupabaseError(
            503,
            "Supabase is not configured. Set NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY.",
        )
    return url, key


def _headers(access_token: Optional[str] = None, extra: Optional[dict[str, str]] = None) -> dict[str, str]:
    _, key = _config()
    h = {"apikey": key, "Content-Type": "application/json"}
    if access_token:
        h["Authorization"] = f"Bearer {access_token}"
    if extra:
        h.update(extra)
    return h


def _error_message(res: httpx.Response) -> str:
    try:
        body = res.json()
    except ValueError:
        return res.text.strip() or f"Supabase request failed ({res.status_code})"
    if isinstance(body, dict):
        for field in ("msg", "error_description", "message", "error"):
            val = body.get(field)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return f"Supabase request failed ({res.status_code})"


def _request(
    method: str,
    path: str,
    *,
    access_token: Optional[str] = None,
    params: Optional[dict[str, Any]] = None,
    json_body: Any = None,
    extra_headers: Optional[dict[str, str]] = None,
) -> Any:
    url, _ = _config()
    try:
        res = _http.request(
            method,
            f"{url}{path}",
            headers=_headers(access_token, extra_headers),
            params=params,
            json=json_body,
        )
    except httpx.HTTPError as err:
        raise SupabaseError(502, f"Could not reach Supabase: {err}") from err

    if res.status_code >= 400:
        raise SupabaseError(res.status_code, _error_message(res))
    if res.status_code == 204 or not res.content:
        return None
    return res.json()


# --- Auth (GoTrue /auth/v1) ---

def signup(email: str, password: str, full_name: str = "") -> dict:
    payload: dict[str, Any] = {"email": email, "password": password}
    if full_name:
        payload["data"] = {"full_name": full_name}
    return _request("POST", "/auth/v1/signup", json_body=payload)


def signin(email: str, password: str) -> dict:
    return _request(
        "POST",
        "/auth/v1/token",
        params={"grant_type": "password"},
        json_body={"email": email, "password": password},
    )


def refresh_session(refresh_token: str) -> dict:
    return _request(
        "POST",
        "/auth/v1/token",
        params={"grant_type": "refresh_token"},
        json_body={"refresh_token": refresh_token},
    )


def signout(access_token: str) -> None:
    _request("POST", "/auth/v1/logout", access_token=access_token)


def get_user(access_token: str) -> dict:
    return _request("GET", "/auth/v1/user", access_token=access_token)


def update_auth_user(access_token: str, payload: dict[str, Any]) -> dict:
    return _request("PUT", "/auth/v1/user", access_token=access_token, json_body=payload)


def recover_password(email: str) -> None:
    _request("POST", "/auth/v1/recover", json_body={"email": email})


# --- Database (PostgREST /rest/v1, enforced by RLS) ---

def select(table: str, access_token: str, params: Optional[dict[str, Any]] = None) -> list[dict]:
    data = _request("GET", f"/rest/v1/{table}", access_token=access_token, params=params)
    return data if isinstance(data, list) else []


def insert(table: str, access_token: str, row: dict[str, Any]) -> list[dict]:
    data = _request(
        "POST",
        f"/rest/v1/{table}",
        access_token=access_token,
        json_body=row,
        extra_headers={"Prefer": "return=representation"},
    )
    return data if isinstance(data, list) else []


def upsert(
    table: str,
    access_token: str,
    row: dict[str, Any],
    on_conflict: str,
) -> list[dict]:
    data = _request(
        "POST",
        f"/rest/v1/{table}",
        access_token=access_token,
        params={"on_conflict": on_conflict},
        json_body=row,
        extra_headers={"Prefer": "resolution=merge-duplicates,return=representation"},
    )
    return data if isinstance(data, list) else []


def delete(table: str, access_token: str, params: dict[str, Any]) -> list[dict]:
    data = _request(
        "DELETE",
        f"/rest/v1/{table}",
        access_token=access_token,
        params=params,
        extra_headers={"Prefer": "return=representation"},
    )
    return data if isinstance(data, list) else []
