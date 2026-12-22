"""Normalize a compact, authorized ElevenLabs profile. Never persist the submitted object."""
from __future__ import annotations

import base64
import json
import math
import re
import time
from typing import Any


def _text(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str) or any(ord(c) < 32 for c in value):
        raise ValueError("invalid profile text field")
    return value.strip()


def _seconds(value: Any) -> float:
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError("invalid profile expiry") from None
    if isinstance(value, bool) or not math.isfinite(result) or result < 0:
        raise ValueError("invalid profile expiry")
    return result / 1000 if result >= 1e11 else result


def _cookies(raw: Any) -> list[dict]:
    if isinstance(raw, str):
        pairs = [part.strip().partition("=") for part in _text(raw).split(";") if part.strip()]
        if any(not separator for _, separator, _ in pairs):
            raise ValueError("invalid profile cookie header")
        raw = [{"name": key, "value": value} for key, _, value in pairs]
    if isinstance(raw, dict):
        raw = [{"name": key, "value": value} for key, value in raw.items()]
    if not isinstance(raw, list) or len(raw) > 256:
        raise ValueError("expected a compact cookie list")
    cookies = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("invalid profile cookie")
        domain = _text(item.get("domain")).lower() or "elevenlabs.io"
        if domain not in ("elevenlabs.io", ".elevenlabs.io", "www.elevenlabs.io", ".www.elevenlabs.io"):
            continue
        host = domain.lstrip(".")
        name, value = _text(item.get("name")), _text(item.get("value"))
        path = _text(item.get("path")) or "/"
        if not re.fullmatch(r"[A-Za-z0-9_.~-]+", name) or ";" in value or not path.startswith("/"):
            raise ValueError("invalid profile cookie")
        cookie = {"name": name, "value": value, "url": "https://" + host + "/", "path": path,
                  "secure": True, "httpOnly": item.get("httpOnly", item.get("http_only", False)) is True}
        if domain.startswith(".") and not name.startswith("__Host-"):
            cookie["domain"] = domain
        if item.get("sameSite") in ("Lax", "Strict", "None"):
            cookie["sameSite"] = item["sameSite"]
        expiry = item.get("expires", item.get("expirationDate"))
        if expiry not in (None, -1, 0):
            cookie["expires"] = _seconds(expiry)
            if cookie["expires"] <= time.time():
                continue
        cookies.append(cookie)
    return cookies


def token_identity(token: str) -> dict:
    """Local identity consistency only. Account readiness requires server verification."""
    if not token:
        return {}
    try:
        encoded = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    except (IndexError, ValueError, RecursionError):
        return {}
    return claims if isinstance(claims, dict) else {}


def _one(*fields: Any, email: bool = False) -> str:
    values = {_text(value) for value in fields} - {""}
    if email:
        values = {value.casefold() for value in values}
    if len(values) > 1:
        raise ValueError("conflicting profile fields")
    return next(iter(values), "")


def normalize_profile(item: dict) -> tuple[dict, list[dict]]:
    profile = item["profile"]
    if not isinstance(profile, dict):
        raise ValueError("profile must be an object")
    data = {key: value for key, value in item.items() if key != "profile"}
    sessions = [profile[key] for key in ("session", "firebase", "firebaseUser", "firebase_user", "firebaseAuth", "firebase_auth", "auth")
                if key in profile]
    if len(sessions) > 1:
        raise ValueError("provide a single profile session")
    session = sessions[0] if sessions else profile
    browser = profile.get("browser", {})
    if not isinstance(session, dict) or not isinstance(browser, dict):
        raise ValueError("invalid profile session or browser")
    manager = session.get("stsTokenManager", {})
    if not isinstance(manager, dict):
        raise ValueError("invalid Firebase session")
    if any("password" in obj or "login_password" in obj for obj in (data, profile, session, browser)):
        raise ValueError("profile sync does not accept passwords")
    if any(k in data for k in ("accessToken", "access_token", "refreshToken", "refresh_token",
                                "firebase_api_key", "firebaseApiKey", "token_expires_at", "cookie")):
        raise ValueError("provide session fields inside profile only")

    def field(*keys):
        return _one(*(obj.get(key) for obj in (profile, session, manager) for key in keys))

    access = field("accessToken", "access_token", "idToken", "id_token")
    refresh = field("refreshToken", "refresh_token")
    api_key = field("apiKey", "firebaseApiKey", "firebase_api_key")
    if not api_key or not (access or refresh):
        raise ValueError("profile requires a Firebase API key and an authorized session")
    claims = token_identity(access)
    uid = _one(field("uid"), claims.get("sub"), claims.get("user_id"))
    email = _one(data.pop("email", None), data.pop("login_email", None), profile.get("email"), profile.get("login_email"),
                 session.get("email"), claims.get("email"), email=True)
    if email:
        data["login_email"] = email
    if not data.get("name") and profile.get("name"):
        data["name"] = _text(profile["name"])
    if not email and not data.get("name"):
        raise ValueError("profile requires an account name or email")
    expiry = next((obj[key] for obj in (manager, session, profile)
                   for key in ("expirationTime", "token_expires_at", "expiresAt", "expires_at")
                   if obj.get(key) is not None), claims.get("exp", 0))
    expiry = _seconds(expiry)
    if not access:
        expiry = 0  # Always perform the normal refresh grant for refresh-only profiles.
    if claims.get("exp"):
        expiry = min(expiry, _seconds(claims["exp"]))
    if not refresh and (not uid or not claims or expiry <= time.time() + 60):
        raise ValueError("profile needs a current Firebase session or a refresh token")
    if access and not (claims.get("user_id") or claims.get("sub")):
        raise ValueError("invalid profile access token")
    data.update(access_token=access, refresh_token=refresh, token_expires_at=expiry,
                firebase_api_key=api_key, auto_login=False)
    for name, alias in (("user_agent", "userAgent"), ("dfp", "dfp"), ("proxy_url", "proxy")):
        value = _one(*(obj.get(k) for obj in (data, profile, browser) for k in (name, alias)))
        if value:
            data[name] = value
    raw = next((obj[k] for obj in (profile, browser, session) for k in ("cookies", "cookie") if k in obj), [])
    cookies = _cookies(raw)
    data["cookie"] = "; ".join(row["name"] + "=" + row["value"] for row in cookies)
    return data, cookies
