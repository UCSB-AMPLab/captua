"""What the auth routes read from a request: its session token and its client address.

The session cookie and the CSRF header (NEH-61): the cookie's name and
flags, setting and clearing it, and where a request's token is found
(Authorization header or cookie), with the session generation check a
token must pass (_token_is_current). And the client address the sign-in
lockout counts under (_client_ip, NEH-430), read through TRUSTED_PROXIES.

The logger keeps the name app.api.auth, so every line the auth routes
write carries the same name whichever module the code sits in.

The routes and the dependencies that use these are in app.api.auth.

Tests: python -m pytest tests/unit/test_session_cookie.py tests/unit/test_client_address.py

Version: 0.5.0
"""

import ipaddress
import logging

from fastapi import HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from typing import Optional

from app.models.user import User
from app.core.config import settings

logger = logging.getLogger("app.api.auth")


# ---------------------------------------------------------------------------
# Session cookie (NEH-61)
#
# The browser app authenticates with an httpOnly cookie that holds the same
# signed token login issues. No page script can read the cookie, and no URL
# carries the token: the browser attaches the cookie itself to fetch calls,
# <img src> requests and download links. API clients and the e2e scripts
# authenticate with `Authorization: Bearer`; when a request carries both, the
# backend uses the header and ignores the cookie. The backend reads no
# `?token=` query parameter anywhere.
#
# CSRF: with SameSite=Strict, the browser leaves the cookie off any request
# that a cross-site page starts. In addition, a cookie-authenticated request
# with a state-changing method must carry an X-Requested-With header. A
# cross-site page can add a custom header only through a CORS preflight, and
# CORSMiddleware answers the preflight only for the origins in CORS_ORIGINS,
# so a forged form post or a no-cors fetch from another site cannot include
# it. The backend checks this header rather than Origin because the allowed
# origins differ per unit (the unit's host name or IP, localhost in the
# kiosk, the dev server), and an Origin check would have to repeat CORS_ORIGINS exactly.
# Bearer requests skip the check: a browser never adds an Authorization header
# on its own.
#
# Tokens are signed, not stored. A token carries its user's session
# generation (`ver`, users.token_version; 0 when absent), and every route
# that reads a token to a user refuses one whose `ver` is not the user's
# current value (_token_is_current). Raising token_version ends every
# session of that user. Logout raises it for every role but testing
# (end_sessions), set_user_active when it deactivates a user, and
# reset_password with the user's own new password, set_user_password with
# the new password an administrator gives another user, each in one UPDATE
# that adds one in the database; app.core.testing_space raises the testing
# account's when it deactivates it or gives it a new password.
# ---------------------------------------------------------------------------

SESSION_COOKIE_NAME = "captua_session"


CSRF_HEADER = "X-Requested-With"


_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _request_is_https(request: Request) -> bool:
    """True when the browser reached the backend over HTTPS, directly or through nginx.

    The appliance serves plain HTTP on the LAN (nginx.conf listens on 80
    only), and a browser never returns a Secure cookie over HTTP, so the
    backend sets Secure only when the request really is HTTPS. nginx passes
    the scheme it received in X-Forwarded-Proto; without that header the
    backend uses the scheme of the request it received.
    """
    forwarded = request.headers.get("x-forwarded-proto", "")
    if forwarded:
        return forwarded.split(",")[0].strip().lower() == "https"
    return request.url.scheme == "https"


def set_session_cookie(response: Response, request: Request, token: str) -> None:
    """Set the session cookie on `response`, with a Max-Age equal to the token's lifetime."""
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=settings.ACCESS_TOKEN_EXPIRE_SECONDS,
        path="/",
        httponly=True,
        samesite="strict",
        secure=_request_is_https(request),
    )


def clear_session_cookie(response: Response, request: Request) -> None:
    """Tell the browser to drop the session cookie (Max-Age=0, same Path and flags)."""
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="strict",
        secure=_request_is_https(request),
    )


def _require_csrf_header(request: Request) -> None:
    if not request.headers.get(CSRF_HEADER):
        raise HTTPException(status_code=403, detail=f"Missing {CSRF_HEADER} header")


def _session_token(
    request: Request, credentials: Optional[HTTPAuthorizationCredentials]
) -> tuple[Optional[str], Optional[str]]:
    """Return the raw token a request carries and where the backend found it.

    Returns (token, "bearer"), (token, "cookie") or (None, None). Raises 403
    when the token came from the cookie on a state-changing request that
    lacks the CSRF header.
    """
    if credentials:
        return credentials.credentials, "bearer"
    cookie = request.cookies.get(SESSION_COOKIE_NAME)
    if not cookie:
        return None, None
    if request.method.upper() not in _SAFE_METHODS:
        _require_csrf_header(request)
    return cookie, "cookie"


def _token_is_current(payload: dict, user: User) -> bool:
    """Whether a token's session generation (`ver`, 0 when absent) is the user's current one."""
    try:
        return int(payload.get("ver", 0)) == int(user.token_version or 0)
    except (TypeError, ValueError):
        return False


def _trusted_proxies() -> list:
    """The networks of TRUSTED_PROXIES; an entry that is not an address or a network is left out."""
    networks = []
    for entry in settings.TRUSTED_PROXIES.split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            logger.warning("TRUSTED_PROXIES: %r is not an address or a network; left out", entry)
    return networks


def _is_trusted_proxy(peer: str) -> bool:
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:
        return False
    return any(address in network for network in _trusted_proxies())


def _client_ip(request: Request) -> str:
    """The client address the sign-in lockout counts under (NEH-430).

    The socket peer, unless it is one of TRUSTED_PROXIES: then the address
    the proxy names. nginx reaches the backend from the appliance's Docker
    network and sets X-Real-IP to the address of the connection it received,
    replacing any the browser sent, and appends that address to
    X-Forwarded-For (nginx.conf); so X-Real-IP is read first, then the last
    entry of X-Forwarded-For, never an entry the browser wrote. From any
    other peer, the unit itself included, the headers are ignored: the
    backend listens on port 8000 of every interface, and a client reaching it
    there could otherwise name any address and spread its failures over as
    many machine counts as it liked. The peer is the socket's because
    uvicorn runs with --no-proxy-headers (pixi.toml); the per-account count
    holds whatever the address.
    """
    peer = request.client.host if request.client else "unknown"
    if not _is_trusted_proxy(peer):
        return peer
    xri = request.headers.get("x-real-ip", "").strip()
    if xri:
        return xri
    xff = [part.strip() for part in request.headers.get("x-forwarded-for", "").split(",") if part.strip()]
    if xff:
        return xff[-1]
    return peer
