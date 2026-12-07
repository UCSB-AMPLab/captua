"""This module deals with the versions of the interface and the backend: each refuses to act on the other's requests or answers unless both run the same release.

A browser tab that loaded the interface before the unit was updated keeps
running the old code against the new backend. When a release changes what
the API answers, the old page can misread an answer and then send a write
that names the wrong record: in 0.5.0, a DELETE /records/{id} from a gallery
that kept another volume's list, or a missing-page decision from a retakes
page that lost the volumes. Such a write carries nothing that tells it
apart from a current one, except the build that sent it. The same holds the
other way after a rollback: a 0.5.0 page left open reads the 0.4.0
backend's answers in 0.5.0 terms.

Requests. Every request the interface makes carries HEADER, the version of
the build that sent it, taken from the frontend's package.json when the
bundle was built (frontend/src/lib/interface-version.ts).
InterfaceVersionMiddleware refuses a request whose method is not GET, HEAD
or OPTIONS unless HEADER equals own_version() exactly, as strings: absent,
empty or different, the answer is STATUS with the detail {"code": CODE,
"message": MESSAGE}, and the request goes no further, so no route,
permission check, body parsing or handler runs. What this covers: a page of
another build cannot change records, volumes, settings or files through a
write method. It does not cover GET routes that have effects (a lookup that
closes an unknown request id, the pairing heartbeat, a Fisqua search that
spends the call budget, a camera preview or settings read that opens the
camera's session, a thumbnail generated again, a Wi-Fi rescan, audit
rows): those are answered to any signed-in page, whatever its build. A read
that names a volume the 0.4.0 way is refused by app.core.old_api_names.

Answers. BackendVersionMiddleware puts BACKEND_HEADER, own_version(), on
every answer the backend gives: a route's own answer, a 404, the refusal
above, a CORS preflight, a streamed download, and the 500 for an error a
handler raised, which this middleware sends itself when no answer has
begun, and then raises the error again so that it is logged. The interface
uses nothing from a successful answer whose BACKEND_HEADER is absent or not
its own version, sends nothing more and asks for the page to be reloaded
(frontend/src/lib/backend-version.ts). A 0.4.0 backend sends no such
header.

own_version() is the release this process started with
(app.core.version.release_version: the superproject's VERSION, or
APP_VERSION when set), read once, when this module is imported, which the
import of app.main does before the server accepts a connection. An update
replaces the checkout, and so VERSION, while the previous backend still
serves; that backend keeps comparing with, and stating, the version it
runs. The frontend's package.json and VERSION are set to the same release
in the release commit (scripts/stamp-versions.py --set-release-files), and
a frontend test checks that they agree, so on a unit the bundle and the
backend built from one checkout carry the same string. A unit whose
APP_VERSION is set to another value refuses every write of every page, and
every page stops at its first answer, until APP_VERSION is unset or
corrected.

EXEMPT lists the writes that are answered without the header, each with
its reason. Only the interface sends the backend anything but GET, HEAD or
OPTIONS: the scripts ask it only for GET /health, nginx forwards the
browser's requests and sends none of its own, and Captua sends requests to
Fisqua but receives none from it.

app.main adds InterfaceVersionMiddleware before the CORS middlewares, so it
runs after them: a preflight is answered by them, and a refusal of a
cross-origin request carries their headers, so the page can read the
message. It adds BackendVersionMiddleware after them, so it runs first and
its header is on their answers too; each of them exposes BACKEND_HEADER to
the pages it answers.

Version: 0.5.0
"""

from __future__ import annotations

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.version import release_version

HEADER = "X-Captua-Interface-Version"
BACKEND_HEADER = "X-Captua-Backend-Version"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

CODE = "page_from_earlier_version"
STATUS = 400
# The page that receives this may be from an earlier version, which shows a
# refusal's `message` as it is and cannot translate a code it does not
# know, so the message is in both of the interface's languages.
MESSAGE = (
    "This page is from an earlier version of Captua, and nothing was changed. "
    "Reload the page and try again. / "
    "Esta página es de una versión anterior de Captua, así que no se cambió nada. "
    "Recarga la página y vuelve a intentarlo."
)

EXEMPT = {
    ("POST", "/auth/login"): (
        "A sign-in changes no record. A person at the sign-in page of an old tab who was "
        "refused would see the old page's 'cannot reach Captua' message, which it shows for "
        "any answer it does not know; signed in, the old page shows the refusal of its first "
        "write, which says to reload."
    ),
    ("POST", "/auth/logout"): (
        "A sign-out only ends the session that sends it. The old page clears its own state "
        "whatever the answer, so a refusal would leave the session open in the browser, on a "
        "unit that several people use, while the page shows nobody signed in."
    ),
}


# Read at import, before the server accepts a connection: never at a request.
_STARTED_WITH = release_version()


def own_version() -> str:
    """The release this process started with."""
    return _STARTED_WITH


def refusal() -> JSONResponse:
    return JSONResponse(status_code=STATUS, content={"detail": {"code": CODE, "message": MESSAGE}})


class InterfaceVersionMiddleware:
    """Refuse a write whose HEADER is not own_version(), before routing."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in SAFE_METHODS:
            await self.app(scope, receive, send)
            return
        if (scope["method"], scope.get("path", "")) in EXEMPT:
            await self.app(scope, receive, send)
            return
        if Headers(scope=scope).get(HEADER) != own_version():
            await refusal()(scope, receive, send)
            return
        await self.app(scope, receive, send)


class BackendVersionMiddleware:
    """Put BACKEND_HEADER on every answer, a handler's unhandled error included."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def send_with_version(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                MutableHeaders(scope=message)[BACKEND_HEADER] = own_version()
            await send(message)

        try:
            await self.app(scope, receive, send_with_version)
        except Exception:
            # The answer Starlette's ServerErrorMiddleware would give, with the
            # header; that middleware sees the answer begun and sends nothing.
            if not started:
                await PlainTextResponse("Internal Server Error", status_code=500)(
                    scope, receive, send_with_version)
            raise
