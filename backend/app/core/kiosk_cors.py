"""CORS for the quick scan screen on the unit's own screen: two routes, two origins, with the session cookie (NEH-354).

A quick scan's pictures are copied to a USB drive only at the unit's own
screen (app.api.quick_scan): the drive list and the start of a copy answer
only a request the backend counts as local (app.api.auth.request_is_local:
a loopback socket peer, no forwarding header, a loopback Host). The kiosk
opens the unit's pages at http://localhost through nginx, which reaches the
backend from the Docker bridge, so the page sends these two requests to the
backend's loopback address directly, http://localhost:8000, as the
first-run page does (app.core.first_run_cors): a cross-origin request.

Unlike the first-run page's, these two requests carry the session. The
session cookie is host-only for the name the page was opened at
(`localhost` or `127.0.0.1`) and SameSite=Strict; a browser sends it to the
same name on another port, which is the same site. So this middleware
answers exactly:

* origins KIOSK_ORIGINS (http://localhost, http://127.0.0.1), when the
  deployment's CORS_ORIGINS does not list them already (CORSMiddleware
  then answers them, with credentials, for every route);
* GET /quick-scan/usb-drives and POST /quick-scan/sessions/<id>/usb-copy
  only, each for its own method, with the request headers KIOSK_HEADERS
  (the CSRF header and the interface's version among them,
  app.core.interface_version);
* with Access-Control-Allow-Credentials, so the page reads the answer to a
  request that carried its cookie, and with X-Captua-Backend-Version among
  the exposed headers, so the page can check which release answered
  (app.core.interface_version).

An origin is the scheme, the host and the port: http://localhost is the
page nginx serves on port 80 of the unit and nothing else, and a page on any
other device has its own name as origin. The routes themselves refuse every
request that is not local, so an answer this middleware lets a page read is
never one a remote request obtained. Every other request goes to the
application's CORSMiddleware unchanged. A request this middleware answers
reaches the application without its Origin header. It is added after
CORSMiddleware in app.main, so it runs first.

Version: 0.5.0
"""

from __future__ import annotations

import re
from typing import Iterable

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.interface_version import BACKEND_HEADER

KIOSK_ORIGINS = ("http://localhost", "http://127.0.0.1")
KIOSK_ROUTES = (
    (re.compile(r"/quick-scan/usb-drives"), "GET"),
    (re.compile(r"/quick-scan/sessions/[0-9a-f]{32}/usb-copy"), "POST"),
)
KIOSK_HEADERS = ("content-type", "x-requested-with", "x-captua-interface-version")
MAX_AGE = "600"


def _method_of(path: str):
    return next((method for pattern, method in KIOSK_ROUTES if pattern.fullmatch(path)), None)


class KioskCORSMiddleware:
    def __init__(self, app: ASGIApp, configured_origins: Iterable[str]) -> None:
        self.app = app
        configured = set(configured_origins)
        self.origins = frozenset(o for o in KIOSK_ORIGINS if o not in configured)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        method = _method_of(scope.get("path", ""))
        headers = Headers(scope=scope)
        origin = headers.get("origin")
        if method is None or origin not in self.origins:
            await self.app(scope, receive, send)
            return
        if scope["method"] == "OPTIONS" and "access-control-request-method" in headers:
            await self._preflight(method, origin, headers)(scope, receive, send)
            return

        scope = dict(scope)
        scope["headers"] = [(k, v) for k, v in scope["headers"] if k != b"origin"]

        async def send_with_origin(message: Message) -> None:
            if message["type"] == "http.response.start":
                out = MutableHeaders(scope=message)
                out["Access-Control-Allow-Origin"] = origin
                out["Access-Control-Allow-Credentials"] = "true"
                out["Access-Control-Expose-Headers"] = BACKEND_HEADER
                out.add_vary_header("Origin")
            await send(message)

        await self.app(scope, receive, send_with_origin)

    @staticmethod
    def _preflight(method: str, origin: str, headers: Headers) -> PlainTextResponse:
        requested = headers["access-control-request-method"].strip().upper()
        asked = {h.strip().lower() for h in headers.get("access-control-request-headers", "").split(",")
                 if h.strip()}
        if requested != method or not asked <= set(KIOSK_HEADERS):
            return PlainTextResponse("Disallowed CORS request", status_code=400, headers={"Vary": "Origin"})
        return PlainTextResponse("OK", status_code=200, headers={
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Credentials": "true",
            "Access-Control-Allow-Methods": method,
            "Access-Control-Allow-Headers": ", ".join(h.title() for h in KIOSK_HEADERS),
            "Access-Control-Max-Age": MAX_AGE,
            "Vary": "Origin",
        })
