"""This module deals with requests from an interface build other than the backend's own: no such request changes anything.

A browser tab that loaded the interface before the unit was updated keeps
running the old code against the new backend. When a release changes what
the API answers, the old page can misread an answer and then send a write
that names the wrong record: in 0.5.0, a DELETE /records/{id} from a gallery
that kept another volume's list, or a missing-page decision from a retakes
page that lost the volumes. Such a write carries nothing that tells it
apart from a current one, except the build that sent it.

Every request the interface makes carries HEADER, the version of the build
that sent it, taken from the frontend's package.json when the bundle was
built (frontend/src/lib/interface-version.ts). InterfaceVersionMiddleware
refuses a request whose method is not GET, HEAD or OPTIONS unless HEADER
equals own_version() exactly, as strings: absent, empty or different, the
answer is STATUS with the detail {"code": CODE, "message": MESSAGE}, and
the request goes no further, so no route, permission check, body parsing
or handler runs and nothing is written. Reads are answered whatever the
header says; a read that names a volume the 0.4.0 way is refused by
app.core.old_api_names.

own_version() is the release this process started with
(app.core.version.release_version: the superproject's VERSION, or
APP_VERSION when set), read once. An update replaces the checkout, and so
VERSION, while the previous backend still serves; that backend keeps
comparing with the version it runs. The frontend's package.json and VERSION
are set to the same release in the release commit (scripts/stamp-versions.py
--set-release-files), and a frontend test checks that they agree, so on a
unit the bundle and the backend built from one checkout carry the same
string. APP_VERSION, unset on a unit, would have to name that string too.

EXEMPT lists the writes that are answered without the header, each with
its reason. Only the interface sends the backend anything but GET, HEAD or
OPTIONS: the scripts ask it only for GET /health, nginx forwards the
browser's requests and sends none of its own, and Captua sends requests to
Fisqua but receives none from it.

app.main adds the middleware before the CORS middlewares, so it runs after
them: a preflight is answered by them, and a refusal of a cross-origin
request carries their headers, so the page can read the message.

Version: 0.5.0
"""

from __future__ import annotations

import functools

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.version import release_version

HEADER = "X-Captua-Interface-Version"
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


@functools.lru_cache(maxsize=1)
def own_version() -> str:
    """The release this process runs, read once."""
    return release_version()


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
