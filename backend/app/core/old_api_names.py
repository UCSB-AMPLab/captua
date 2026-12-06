"""This module deals with requests that name a volume by its 0.4.0 name: every route refuses them.

Release 0.5.0 renamed the entity "collection" to "volume" in the API. A
browser tab that loaded the 0.4.0 interface before the unit was updated
keeps running the old code against the new backend, and sends the old
names. FastAPI ignores a query parameter that no route declares, and the
request models ignore a key they do not declare, so a handler would answer
such a request as if the name were absent: `GET /records/?collection_id=7`
would list every record of the space, a `POST /records/` with
`collection_id` would create a record in no volume, and a PATCH with it
would apply the rest of the body and leave the record where it was.

refuse_old_api_names runs on every route (app.main gives it to the
application as a dependency, so FastAPI runs it before the routers' own
dependencies and before the handler) and refuses a request that carries
one of the old names, with 400 and a detail {"code":
"page_from_earlier_version", "message", "names"}. Nothing has been written
when it refuses.

The names are those the 0.4.0 API declared (its OpenAPI description, and
the routers and schemas at the 0.4.0 tag) that contain "collection":

* query parameters: collection_id (GET /records/ and /records/count),
  parent_collection_id (GET /collections/ and /collections/count) and
  target_collection_id (POST /collections/{id}/move-records);
* JSON body fields, at the top level of the body only, where 0.4.0 put
  every one of them: collection_id (POST /records/, PATCH /records/{id},
  POST /cameras/capture and /cameras/capture/dual), parent_collection_id
  and collection_type (POST /collections/, PATCH /collections/{id}).

0.4.0 had no list body and no bulk route that carried one of them, and no
form field so named. A key of the same name inside a JSON value is not
refused: a volume's archival_metadata is free-form. The names Captua keeps
on the wire with Fisqua (app.core.fisqua_contract: captuaCollectionId,
the acknowledgement's collectionId) are not in these lists: Captua sends
them, and the one file from Fisqua that a route receives, the digitisation
list, is a multipart upload, which is not read here.

Which bodies are read: only a JSON body (application/json or +json), only
on POST, PUT, PATCH and DELETE. On a route that declares a body FastAPI has
already read and parsed it, and Starlette's parsed copy is reused. On a
route that declares none, the body is read only when its Content-Length is
given and at most MAX_UNDECLARED_BODY_BYTES; such a handler ignores the body
anyway. A multipart upload, a streamed body and any other content type are
never read. A body that is not valid JSON is left to the route. A CORS
preflight is answered by the middlewares before any route is matched.

This module and its use in app.main are removed in 0.6.0, together with
the redirect of the old interface addresses (frontend/src/hooks.server.ts).

Version: 0.5.0
"""

from __future__ import annotations

import email.message

from fastapi import HTTPException, Request

OLD_QUERY_PARAMETERS = frozenset({"collection_id", "parent_collection_id", "target_collection_id"})
OLD_BODY_FIELDS = frozenset({"collection_id", "parent_collection_id", "collection_type"})

CODE = "page_from_earlier_version"
STATUS = 400
# The 0.4.0 page shows a refusal's `message` as it is and cannot translate a
# code it does not know, so the message is in both of the interface's
# languages.
MESSAGE = (
    "This page is from an earlier version of Captua, and nothing was changed. "
    "Reload the page and try again. / "
    "Esta página es de una versión anterior de Captua y no se cambió nada. "
    "Vuelve a cargar la página e inténtalo de nuevo."
)

BODY_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
MAX_UNDECLARED_BODY_BYTES = 64 * 1024


def _is_json(request: Request) -> bool:
    """Whether the request's content type is application/json or application/<x>+json."""
    content_type = request.headers.get("content-type")
    if not content_type:
        return False
    message = email.message.Message()
    message["content-type"] = content_type
    subtype = message.get_content_subtype()
    return message.get_content_maintype() == "application" and (subtype == "json" or subtype.endswith("+json"))


def _route_declares_body(request: Request) -> bool:
    """Whether the matched route takes a body, which FastAPI has then read before the dependencies run."""
    route = request.scope.get("route")
    flat = getattr(route, "_flat_dependant", None)
    if flat is None:
        dependant = getattr(route, "dependant", None)
        if dependant is None:
            return False
        from fastapi.dependencies.utils import get_flat_dependant

        flat = get_flat_dependant(dependant)
    return bool(flat.body_params)


def _small_enough(request: Request) -> bool:
    length = request.headers.get("content-length")
    return bool(length) and length.isdigit() and int(length) <= MAX_UNDECLARED_BODY_BYTES


async def _old_body_fields(request: Request) -> list[str]:
    if request.method not in BODY_METHODS or not _is_json(request):
        return []
    if not (_route_declares_body(request) or _small_enough(request)):
        return []
    try:
        body = await request.json()
    except Exception:
        return []
    if not isinstance(body, dict):
        return []
    return [key for key in body if key in OLD_BODY_FIELDS]


async def refuse_old_api_names(request: Request) -> None:
    """Refuse, with 400 `page_from_earlier_version`, a request that carries a 0.4.0 name of a volume."""
    names = [name for name in request.query_params.keys() if name in OLD_QUERY_PARAMETERS]
    names += await _old_body_fields(request)
    if names:
        raise HTTPException(
            status_code=STATUS,
            detail={"code": CODE, "message": MESSAGE, "names": sorted(set(names))},
        )
