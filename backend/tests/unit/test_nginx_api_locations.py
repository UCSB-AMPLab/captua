"""This suite pins the API paths that nginx.conf names, at the repository's root, against the routes the backend declares.

nginx strips /api and passes every request under it to the backend; the
nested locations under /api/ change a timeout or the error log's level for
particular paths. A location whose path the backend does not route never
matches a request the frontend makes, and nothing else reports it. Every
exact location must name a route, and every regex location must match at
least one. The location that logs only crit must cover the export download
under /volumes/ and the image downloads, and also the export download under
/collections/, which a page loaded from Captua before NEH-61 still requests
with a session token in its query string (the location's own comment says
why). nginx's regexes here are PCRE, in the subset Python's re module reads
the same way.

Version: 0.5.0
"""

import re
from pathlib import Path

import pytest

NGINX_CONF = Path(__file__).resolve().parents[3] / "nginx.conf"
# Fits every path parameter of the routes, a quick scan's 32-hex session id included.
SAMPLE = "0123456789abcdef0123456789abcdef"


def _conf() -> str:
    return NGINX_CONF.read_text(encoding="utf-8")


def _backend_paths() -> list:
    """Every route path of the backend under /api, with each parameter replaced by SAMPLE."""
    from app.main import app
    # The OpenAPI schema, as test_api.py reads it: in starlette 1.x an
    # included router's entries in app.routes carry no path.
    paths = app.openapi()["paths"]
    return sorted("/api" + re.sub(r"\{[^}]+\}", SAMPLE, p) for p in paths)


def _exact_locations() -> list:
    return re.findall(r"^\s*location = (/api/\S+) \{", _conf(), re.M)


def _regex_locations() -> list:
    return re.findall(r'^\s*location ~ "?(\^/api/[^\s"]+)"? \{', _conf(), re.M)


def _crit_location() -> str:
    """The regex of the location whose block sets the error log to crit."""
    conf = _conf()
    for match in re.finditer(r"^\s*location ~ (\^/api/\S+) \{([^}]*)\}", conf, re.M):
        if "error_log" in match.group(2) and "crit" in match.group(2):
            return match.group(1)
    raise AssertionError("nginx.conf has no location that logs only crit")


def test_the_file_names_api_locations():
    assert _exact_locations() and _regex_locations()


@pytest.mark.parametrize("path", _exact_locations())
def test_every_exact_location_names_a_backend_route(path):
    assert path in _backend_paths(), f"{path} is not a backend route"


@pytest.mark.parametrize("pattern", _regex_locations())
def test_every_regex_location_matches_a_backend_route(pattern):
    assert any(re.search(pattern, p) for p in _backend_paths()), f"{pattern} matches no backend route"


@pytest.mark.parametrize("route", [
    "/api/volumes/7/export/download",
    "/api/records/images/7/thumbnail",
    "/api/records/images/7/file",
    "/api/records/images/7/preview",
    # A page loaded before NEH-61 requests this path, with ?token=.
    "/api/collections/7/export/download",
])
def test_the_crit_location_covers_the_downloads(route):
    assert re.search(_crit_location(), route)


def test_the_crit_location_names_backend_routes():
    """The downloads it covers under /volumes/ and /records/ are routes of the backend."""
    paths = _backend_paths()
    for route in ("/api/volumes/{x}/export/download", "/api/records/images/{x}/thumbnail"):
        assert route.replace("{x}", SAMPLE) in paths


def test_no_crit_coverage_of_other_paths():
    pattern = _crit_location()
    for path in ("/api/volumes/7", "/api/volumes/7/export", "/api/records/images/7"):
        assert not re.search(pattern, path)


def test_a_regex_location_with_braces_is_quoted():
    """nginx reads an unquoted `{` in a location's regex as the start of its
    block, and then refuses the whole file ("unknown directive"), so nginx
    never starts. A regex that has a brace is written between double quotes."""
    unquoted = [
        line.strip()
        for line in _conf().splitlines()
        if re.match(r"\s*location\s+~\*?\s+[^\"\s]", line)
        and re.search(r"[{}]", line.strip().rsplit("{", 1)[0])
    ]
    assert unquoted == []
