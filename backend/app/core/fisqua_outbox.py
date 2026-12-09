"""Delivering each handed-over volume's capture manifest to Fisqua, and polling its status (contract 1.2).

Every call is the unit's: HTTPS to `<tenant>.fisqua.org` (or the staging
host) with this unit's token (CAPTUA_FISQUA_ENV, CAPTUA_FISQUA_TOKEN; see
app.core.config). The HTTP calls and the reading of Fisqua's answers are in
app.core.fisqua_http, and every name on Fisqua's side in
app.core.fisqua_contract. Here:

* **Enqueue at handover** (enqueue_handover). A handover that promotes at
  least one record adds a `waiting_for_upload` row in the same transaction,
  with a fresh manifest id, whatever the configuration and the mode
  (NEH-320): the row waits until the unit is in fisqua mode with Fisqua
  configured, so whether a volume reaches Fisqua no longer depends on the
  configuration at handover time. A volume's reference
  code is its recorded external_id, else its stem
  (capture_manifest.reference_code); a volume whose recorded external_id is
  not its stem is `refused` (`not_exportable`) at once, with the problem
  `reference_code_differs` (contract 1.2 §8). A volume with no stem is
  refused at promotion, for `no_stem`. Any older row of the
  volume not yet sent (`waiting_for_upload`, `ready`, `failed`) becomes
  `superseded`, and a take-back makes those rows `withdrawn`
  (withdraw_unsent), whatever the configuration. A row being sent, or
  already delivered or refused, is left as it is: nothing is sent to Fisqua
  on a take-back, and Fisqua replaces an older manifest with a newer one
  until a run has started on it, after which it refuses the newer one.
* **Promotion to ready** (run_fisqua_outbox). A row of a volume Captua
  keeps on the unit (kept_on_unit, app.core.kept_volumes) is never
  promoted: it stays `waiting_for_upload`, neither superseded nor refused,
  until an admin releases the volume. Any other `waiting_for_upload` row is
  promoted once the volume is received (app.core.image_upload's received
  indicator: every object verified in the bucket). The manifest is built
  then, under export_jobs.hold_for_reading, with the row's manifest id, and
  stored on the row, so a retry sends the same document; Fisqua answers a
  repeated id with its original answer, so a resend is safe. A volume the
  builder refuses is `refused` with refusal `not_exportable` and the
  builder's problems on the row. A volume with no stem can never be
  received, so it is built at once, and refused for that.
* **Sending**, after each image upload run. Each `ready` row, and each
  `failed` row whose `next_attempt_at` has come, is claimed (`sending`, one
  more attempt) and handed to the transport. Its answer makes the row
  `delivered` or `refused` (refusal `fisqua`); a transient error makes it
  `failed`, to be tried again after retry_delay, or after Fisqua's
  Retry-After when that is longer. Retries never stop: the unit is often
  offline for days. A configuration error (401, 403, 404 or any redirect)
  stops sending and polling for the whole unit (record_config_error) until
  the environment, the base URL or the token changes: the row goes back to
  `ready`. A 400 for `version`, `envelope` or `shape` (Fisqua cannot read
  what this software writes) refuses its manifest for good and stops the
  unit with reason `version` until the software changes or Fisqua reads
  its manifests again. Nothing is built meanwhile, and manifests built but
  never sent are built again under new ids, except for a retest: every
  CAPTUA_FISQUA_RETRY_MAX seconds (six hours) from the stop or the last
  retest, one manifest, for the oldest volume handed over and received, is
  built and sent as any other (_retest_version_stop). If Fisqua accepts it
  the stop is removed; refused again for version, the stop holds for
  another interval. Once an update or a retest clears the stop, each volume
  whose newest manifest was refused for version is handed over again under
  a new id, and a retest manifest still unanswered when an update cleared
  the stop is built again under a new id (_rebuild_stale_retest).
* **The offsite upload hold** (app.core.offsite_hold). While its file exists
  a send pass and a poll tick each answer "held" at their start, with no
  call to Fisqua and nothing promoted; removing it resumes the next pass.
* **Status poll** (poll_fisqua_status), on its own ten-minute schedule
  (FisquaStatusScheduler). Every volume with a manifest that has reached
  Fisqua, or may have, is asked for by its reference code
  (the recorded external_id, else the stem: the manifest's `externalId`), in batches of at
  most MAX_REFS_PER_CALL, leaving DECISIONS_RESERVED_CALLS of the shared
  call budget for decisions reads and starting each tick after the last
  reference asked for, so no batch is starved (by the reference the manifest was sent under,
  fisqua_outbox.reference_code), until Fisqua reports a final state for the
  volume's latest manifest. The answer is kept in fisqua_status. `unknown`
  (Fisqua does not know the volume; usually its manifest was not received)
  is kept and shown, and is not final. An answer naming the manifest id of
  a row whose send failed marks that row delivered, so a lost answer to a
  POST is recovered. An entry whose `decisionsId` is neither the set last
  applied nor one already seen stale has its QC decisions read and applied
  (§9.5, app.core.fisqua_decisions), within the same tick, the same
  transport rules and the same hold.
* **The digitisation queue** (contract 1.7, app.core.fisqua_queue): each
  scheduler tick, after the status poll, sends the unit's users when due
  and polls, applies and acknowledges the queue, through the same
  transport, call budget, configuration stop and hold.
* **The unit's mode** (app.core.unit_mode). The send pass and the poll
  make no call outside fisqua mode. Handovers still queue their rows while
  Fisqua is configured, whatever the mode, and those rows wait until the
  unit returns to fisqua.

Every state change is a conditional UPDATE on the state the worker read, so
a take-back or a new handover committed while the worker runs is not
overwritten. The worker takes no lock on records or on the volume row. The
handover paths write these rows after locking the volume's records, which is
the order every path takes (records, then the volume). The send step and
the poll run in different threads and are serialised by _step_lock.

The token is never logged, stored or returned: redact() takes it out of
every string the transport returns (answer, problems, status, ids, errors,
at any depth) before anything is written to a row or a log, scrub() out of
every error text, and the settings hold it as a SecretStr. The unit-level
configuration error keeps only a short fingerprint of the configuration
(environment, base URL, token) that failed.

The outbox is split by concern. This module holds the configuration and the
transport, the unit-level configuration stop, the call budget and the step
lock, the enqueue at handover and take-back, and the row helpers the other
two share (_move, _end_send, _redacted, _rebuild_unsent). The send pass, the
promotion and the version stop's retest are in app.core.fisqua_outbox_send;
the status poll, its scheduler and the outbox's state for the volume and
system pages in app.core.fisqua_outbox_status. Both read this module's
state here (fisqua_outbox.call_budget, fisqua_outbox.config_error and the
rest) and log under its logger name, app.core.fisqua_outbox.

Its tests are in backend/tests/unit (test_fisqua_outbox.py,
test_fisqua_outbox_trace.py, test_fisqua_http.py); run them with pytest from
backend/.

Version: 0.5.0
"""

import hashlib
import json
import logging
import os
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional, Protocol

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core import config
from app.core import fisqua_contract as fc

logger = logging.getLogger(__name__)

UNSENT = ("waiting_for_upload", "ready", "failed")

# The problem recorded for a handover of a volume whose recorded Fisqua
# reference code (volumes.external_id) is not its file name stem, in the
# shape of capture_manifest's problems.
def reference_code_differs_problem(stem: str, reference_code: str) -> dict:
    """The problem for a volume whose reference code is not its file name stem (contract 1.2 §8)."""
    return {
        "rule": "reference_code_differs",
        "message": (f"The volume's Fisqua reference code ({reference_code}) is not its file name stem "
                    f"({stem}). Fisqua takes a volume's file name stem as its reference code, unchanged, "
                    "so the volume is not sent to Fisqua while the two differ."),
        "record_ids": [],
        "image_ids": [],
    }


LAST_ERROR_LIMIT = 2000


def _now() -> datetime:
    """Naive UTC, as every DateTime column here holds it."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _naive(value: Optional[datetime]) -> Optional[datetime]:
    if value is None or value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _token() -> str:
    return config.settings.FISQUA_TOKEN.get_secret_value().strip()


def fisqua_environment() -> Optional[str]:
    """`production` or `staging`, or None when CAPTUA_FISQUA_ENV is empty or names neither."""
    env = config.settings.FISQUA_ENV.strip().lower()
    return env if env in fc.ENVIRONMENTS else None


def _tenant() -> Optional[str]:
    from app.core.image_upload_status import configured_tenant_or_none

    return configured_tenant_or_none()


def token_invalid() -> bool:
    """True when a token is set but is not 64 lowercase hex characters (contract 1.2)."""
    token = _token()
    return bool(token) and fc.TOKEN_PATTERN.match(token) is None


def fisqua_configured() -> bool:
    """True when the environment, a well-formed token and a valid offsite tenant are all set."""
    token = _token()
    return (fisqua_environment() is not None and bool(token) and fc.TOKEN_PATTERN.match(token) is not None
            and _tenant() is not None)


_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
_warned_overrides: set = set()


def _usable_override(value: str, name: str = "CAPTUA_FISQUA_BASE_URL") -> Optional[str]:
    """The override `name` when it is https://, or http:// to a loopback host (tests); else None, with a warning."""
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(value)
        host = parts.hostname
    except ValueError:
        parts, host = None, None
    if parts is not None and host and parts.scheme == "https":
        return value.rstrip("/")
    if parts is not None and parts.scheme == "http" and host in _LOOPBACK_HOSTS:
        return value.rstrip("/")
    if value not in _warned_overrides:
        _warned_overrides.add(value)
        logger.warning("%s %r is ignored: it must be https://, or http:// to 127.0.0.1, "
                       "localhost or [::1] for tests; the environment's host is used", name, value)
    return None


def base_url() -> Optional[str]:
    """Fisqua's base URL for this unit: CAPTUA_FISQUA_BASE_URL if set, else the environment's host for the tenant."""
    if not fisqua_configured():
        return None
    override = config.settings.FISQUA_BASE_URL.strip()
    if override:
        usable = _usable_override(override)
        if usable is not None:
            return usable
    return fc.ENVIRONMENTS[fisqua_environment()].format(tenant=_tenant())


def config_fingerprint() -> str:
    """8 hex digits of the sha256 of (environment, base URL, token, installed code, rotateDeg setting).

    Enough to tell two configurations apart. The base URL is the one calls
    go to, so a change of CAPTUA_FISQUA_BASE_URL or of the tenant changes it
    too. The installed code is app.core.version.code_identity (the backend
    commit and the release, or the process start when no commit can be
    read), so that an update, or failing that a restart, clears a stop for
    a manifest Fisqua could not read (reason `version`); a retest that
    Fisqua accepts clears it too, without any change here
    (_retest_version_stop). CAPTUA_FISQUA_ROTATE_DEG decides whether the
    manifests carry rotateDeg (app.core.capture_manifest), so changing it
    clears a version stop in the same way. Neither the token nor
    a full hash of it is kept anywhere.
    """
    from app.core import version

    parts = [fisqua_environment() or "", base_url() or "", _token(), version.code_identity(),
             bool(config.settings.FISQUA_ROTATE_DEG)]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:8]


def scrub(text: Any) -> str:
    """`text` as a string with the token taken out, truncated to LAST_ERROR_LIMIT."""
    return redact(str(text))[:LAST_ERROR_LIMIT]


def redact(value: Any) -> Any:
    """`value` with the token taken out of every string in it, keys included, at any depth.

    Applied to everything a transport returns before it is stored, logged or
    served: Fisqua's answer, its problems, its status and ids.
    """
    token = _token()
    if not token:
        return value
    if isinstance(value, str):
        return value.replace(token, "[token]")
    if isinstance(value, dict):
        return {redact(k): redact(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value


def retry_delay(attempts: int) -> timedelta:
    """The wait after the `attempts`-th failed attempt: the base, doubled each time, capped."""
    base = max(1, config.settings.FISQUA_RETRY_BASE_SECONDS)
    cap = max(base, config.settings.FISQUA_RETRY_MAX_SECONDS)
    exponent = min(max(attempts, 1) - 1, 32)
    return timedelta(seconds=min(base * (2 ** exponent), cap))


# ---------------------------------------------------------------------------
# The transport
# ---------------------------------------------------------------------------

@dataclass
class TransportResult:
    """What one call to Fisqua came to.

    `outcome` is `delivered` or `refused` for send_manifest, `status` for
    get_status, `decisions` for get_decisions, `config_error` for any of them
    when Fisqua refuses the unit's configuration, and `error` when Fisqua
    could not be reached or gave no usable answer (retried). `response` is Fisqua's answer as it
    returned it, when there is one.
    """

    outcome: str
    response: Any = None
    external_id: Optional[str] = None
    error: Optional[str] = None
    problems: Any = None
    status: Optional[str] = None
    status_at: Optional[datetime] = None
    # The HTTP status of the answer, when there was one.
    status_code: Optional[int] = None
    # Seconds Fisqua asked the unit to wait (Retry-After), when it did.
    retry_after: Optional[float] = None
    # get_status: one entry per volume Fisqua reported.
    volumes: Optional[list] = None
    # config_error: `token`, `not_found` or `redirect`.
    reason: Optional[str] = None
    # get_queue: the ETag of a 200, without its quotes.
    etag: Optional[str] = None


class FisquaTransport(Protocol):
    def send_manifest(self, manifest: dict) -> TransportResult: ...

    def get_status(self, refs: list) -> TransportResult: ...

    def get_decisions(self, ref: str) -> TransportResult: ...

    # Contract 1.7 (app.core.fisqua_queue).
    def put_operators(self, body: dict) -> TransportResult: ...

    def get_queue(self, revision: Optional[str]) -> TransportResult: ...

    def post_queue_ack(self, body: dict) -> TransportResult: ...

    # Contract 1.8 (app.core.fisqua_lookup.check_reference_code).
    def get_description(self, ref: str) -> TransportResult: ...

    # Contract 1.10 (app.core.fisqua_lookup.search_descriptions).
    def search_descriptions(self, q: str) -> TransportResult: ...


class NullTransport:
    """Sends nothing, for a unit with Fisqua not configured. The worker leaves `ready` rows as they are."""

    def send_manifest(self, manifest: dict) -> TransportResult:
        return TransportResult(outcome="error", error="Fisqua is not configured")

    def get_status(self, refs: list) -> TransportResult:
        return TransportResult(outcome="error", error="Fisqua is not configured")

    def get_decisions(self, ref: str) -> TransportResult:
        return TransportResult(outcome="error", error="Fisqua is not configured")

    def put_operators(self, body: dict) -> TransportResult:
        return TransportResult(outcome="error", error="Fisqua is not configured")

    def get_queue(self, revision: Optional[str]) -> TransportResult:
        return TransportResult(outcome="error", error="Fisqua is not configured")

    def post_queue_ack(self, body: dict) -> TransportResult:
        return TransportResult(outcome="error", error="Fisqua is not configured")

    def get_description(self, ref: str) -> TransportResult:
        return TransportResult(outcome="error", error="Fisqua is not configured")

    def search_descriptions(self, q: str) -> TransportResult:
        return TransportResult(outcome="error", error="Fisqua is not configured")


def get_transport(bypass_mode: bool = False) -> FisquaTransport:
    """The HTTPS transport to the configured Fisqua, or NullTransport when it is not configured.

    Its every request is refused outside fisqua mode (fisqua_http.HttpFisquaTransport)
    unless `bypass_mode`, which only app.core.unit_mode asks for.
    """
    url = base_url()
    if url is None:
        return NullTransport()
    from app.core.fisqua_http import HttpFisquaTransport

    return HttpFisquaTransport(url, _token(), timeout=config.settings.FISQUA_TIMEOUT_SECONDS,
                               bypass_mode=bypass_mode)


def close_transport(transport) -> None:
    """Close a transport a call obtained for itself, when the call ends. Never raises.

    Every call that obtains its own transport (one from get_transport, its
    caller having passed none) closes it in a finally, and a transport a
    caller passes in is left open for that caller. The backend keeps no
    client for the process: a unit's pairing can change while the process
    runs, and a client kept across calls could be used for the old pairing.
    A transport closed after each call has no state to invalidate, and is
    safe on the scheduler thread and on request threads. An object without
    a close() (NullTransport, a test stand-in) is left as it is.
    """
    close = getattr(transport, "close", None)
    if close is None:
        return
    try:
        close()
    except Exception:
        logger.exception("Closing the Fisqua transport raised")


# ---------------------------------------------------------------------------
# The unit-level configuration error
# ---------------------------------------------------------------------------
#
# A file in the data directory rather than a row: it is one fact about the
# unit, not about a volume, and it has to survive a restart, or each restart
# would send once more to a Fisqua that has already said the configuration
# is wrong.

CONFIG_ERROR_FILE = "fisqua-config-error.json"
_config_lock = threading.Lock()


def _config_error_path():
    return config.settings.data_dir / CONFIG_ERROR_FILE


def _write_stop(entry: dict) -> None:
    """Write the stop file atomically. The caller holds _config_lock."""
    path = _config_error_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(entry), encoding="utf-8")
    os.replace(tmp, path)


def record_config_error(status_code: Optional[int], reason: Optional[str], now: datetime) -> None:
    """Stop sending and polling. Keeps the time, the HTTP status, why, and the fingerprint.

    A stop for `token`, `not_found` or `redirect` holds until the
    configuration changes. A stop for `version` holds until the software
    changes, or until a retest (_retest_version_stop) finds that Fisqua
    reads this software's manifests again. Recording a stop replaces any
    earlier one, and with it the time of the last retest.
    """
    entry = {"at": now.isoformat(), "status_code": status_code, "reason": reason,
             "config_fingerprint": config_fingerprint()}
    with _config_lock:
        old = _read_stop_file()
        entry.update({key: old[key] for key in PENDING_KEYS if key in old})
        if old.get("reason") == fc.VERSION_REASON and reason != fc.VERSION_REASON:
            # A configuration stop in place of a version stop: what the
            # retests built is still the refused code's, to be built again
            # once this stop goes (_current_stop, _rebuild_stale_retest).
            entry[REBUILD_UNSENT_KEY] = True
            if isinstance(old.get("retest_row"), int):
                entry[REBUILD_KEY] = old["retest_row"]
        _write_stop(entry)
    if reason == fc.VERSION_REASON:
        logger.error("Fisqua answered HTTP %s (%s) for this unit's manifests (fingerprint %s); sending and "
                     "polling stop until the software is updated, or until a retest every %s s finds that "
                     "Fisqua reads its manifests", status_code, reason, entry["config_fingerprint"],
                     int(_retest_interval().total_seconds()))
        return
    logger.error("Fisqua answered HTTP %s (%s) for this unit's configuration (fingerprint %s); sending and "
                 "polling stop until CAPTUA_FISQUA_ENV, CAPTUA_FISQUA_BASE_URL or CAPTUA_FISQUA_TOKEN is changed",
                 status_code, reason, entry["config_fingerprint"])


def _parse_stop_time(value: Any) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(value) if value is not None else None
    except (TypeError, ValueError):
        return None


# Keys, in the stop file, of work left by a version stop an update cleared
# (_rebuild_stale_retest): the retest row to build again, and whether the
# manifests built but never sent are to be built again.
REBUILD_KEY = "rebuild_retest_row"
REBUILD_UNSENT_KEY = "rebuild_unsent"
PENDING_KEYS = (REBUILD_KEY, REBUILD_UNSENT_KEY)


def _read_stop_file() -> dict:
    """The stop file's content as a dict ({} when absent or unreadable). The caller holds _config_lock."""
    try:
        entry = json.loads(_config_error_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return entry if isinstance(entry, dict) else {}


def _current_stop() -> Optional[dict]:
    """The stop file's entry, while the configuration is still the one that failed; None otherwise.

    A record for another configuration is removed: it was changed, so sending
    resumes. When that record is a version stop (or carries work one left),
    the file keeps only that work (PENDING_KEYS): the last retest row, and
    the manifests built but never sent, for the next send pass to build
    again under the new code (_rebuild_stale_retest). They were built by
    the code Fisqua refused. No database work is done here, under
    _config_lock.
    """
    path = _config_error_path()
    with _config_lock:
        try:
            entry = _stop_entry(path)
        except FileNotFoundError:
            return None
        if entry is not None and entry.get("config_fingerprint") == config_fingerprint():
            return entry
        if entry and set(entry) <= set(PENDING_KEYS):
            return None  # only work left by a cleared version stop: no stop
        _keep_only(path, _work_left_by(entry))
        if entry is not None:
            logger.info("The Fisqua configuration was changed since Fisqua refused it; sending resumes")
        return None


def _stop_entry(path) -> Optional[dict]:
    """The stop file's entry: a dict, {} for JSON that is not an object, None when it cannot be read.

    FileNotFoundError when there is no stop file. The caller holds _config_lock.
    """
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise
    except (OSError, ValueError):
        return None
    if not isinstance(entry, dict):
        return None if entry is None else {}
    return entry


def _work_left_by(entry: Optional[dict]) -> dict:
    """What a stop for a changed configuration leaves to be built again (PENDING_KEYS); {} when nothing.

    The work it carried already, and, for a version stop, the manifests
    built but never sent and its last retest row.
    """
    if not entry:
        return {}
    pending = {key: entry[key] for key in PENDING_KEYS if key in entry}
    if entry.get("reason") == fc.VERSION_REASON:
        pending[REBUILD_UNSENT_KEY] = True
        if isinstance(entry.get("retest_row"), int):
            pending[REBUILD_KEY] = entry["retest_row"]
    return pending


def _keep_only(path, pending: dict) -> None:
    """Leave the stop file holding only `pending`, or remove it when that is empty; a failure is ignored.

    The caller holds _config_lock.
    """
    try:
        if pending:
            _write_stop(pending)
        else:
            path.unlink()
    except OSError:
        pass


def _rebuild_stale_retest(db: Session) -> None:
    """Build again what a version stop's retests built, once an update cleared the stop. Commits.

    Those manifests were built by the code Fisqua refused; sent as they are,
    they would be refused again and stop the unit under the new code. Built
    and never sent (a retest that found no call left in the budget, or a
    shutdown): _rebuild_unsent, as after any version refusal. The last
    retest row, still `ready` or `failed` (its answer lost or a transient
    failure), goes back to `waiting_for_upload` the same way, under a new
    manifest id (Fisqua may hold the old one) and with no attempt. Run at
    the start of a send pass, under _step_lock and outside _config_lock,
    once the file holds only these keys; they are then removed from it.
    """
    with _config_lock:
        entry = _read_stop_file()
        row_id, unsent = entry.get(REBUILD_KEY), entry.get(REBUILD_UNSENT_KEY)
    # Only once no stop holds: under a stop that carries them (a
    # configuration stop that replaced a version stop) the code may still
    # be the refused one.
    if "config_fingerprint" in entry or (not isinstance(row_id, int) and not unsent):
        return
    if unsent:
        _rebuild_unsent(db)
    if isinstance(row_id, int) and _move(
            db, row_id, ("ready", "failed"), state="waiting_for_upload", manifest=None, reference_code=None,
            manifest_id=str(uuid.uuid4()), attempts=0, next_attempt_at=None, last_error=None, response=None):
        logger.info("Fisqua retest manifest of outbox row %s is built again under the updated software", row_id)
    with _config_lock:
        entry = _read_stop_file()
        if (entry.get(REBUILD_KEY), entry.get(REBUILD_UNSENT_KEY)) != (row_id, unsent):
            return
        for key in PENDING_KEYS:
            entry.pop(key, None)
        try:
            if entry:
                _write_stop(entry)
            else:
                _config_error_path().unlink()
        except OSError:
            pass


def config_error() -> Optional[dict]:
    """The recorded stop, while the configuration is still the one that failed; None otherwise.

    A record for another configuration (environment, base URL, token or
    installed code: config_fingerprint) is removed, so sending resumes. A
    stop for `version` is also removed when a retest is accepted
    (_retest_version_stop); `retest_at` is the time of its last retest, or
    None before the first.
    """
    entry = _current_stop()
    if entry is None:
        return None
    return {"at": _parse_stop_time(entry.get("at")), "status_code": entry.get("status_code"),
            "reason": entry.get("reason"), "config_fingerprint": entry["config_fingerprint"],
            "retest_at": _parse_stop_time(entry.get("retest_at"))}


def _retest_interval() -> timedelta:
    """How long a version stop waits between retests: CAPTUA_FISQUA_RETRY_MAX (six hours by default)."""
    return timedelta(seconds=max(1, config.settings.FISQUA_RETRY_MAX_SECONDS))


def _note_retest(fingerprint: str, now: datetime, row_id: int) -> None:
    """Keep the time of a retest, and the row it sends, on the version stop it tests. Under _config_lock."""
    with _config_lock:
        try:
            entry = json.loads(_config_error_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if (not isinstance(entry, dict) or entry.get("reason") != fc.VERSION_REASON
                or entry.get("config_fingerprint") != fingerprint):
            return
        entry["retest_at"] = now.isoformat()
        entry["retest_row"] = row_id
        _write_stop(entry)


def _clear_version_stop(fingerprint: str) -> bool:
    """Remove the version stop with this fingerprint, if it is still the one recorded. True if it was."""
    path = _config_error_path()
    with _config_lock:
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if (not isinstance(entry, dict) or entry.get("reason") != fc.VERSION_REASON
                or entry.get("config_fingerprint") != fingerprint):
            return False
        try:
            path.unlink()
        except OSError:
            return False
        return True


# Serialises the send step (the upload thread) and the status poll (its own thread).
_step_lock = threading.Lock()


class CallBudget:
    """The contract's calls a minute (fisqua_contract.CALLS_PER_MINUTE), shared by every request to Fisqua.

    A sliding window: a call may be made when fewer than `limit` were made
    in the last `window` seconds. One per process, taken by each manifest
    POST, status GET and decisions GET before it is made; a pass that finds
    it spent stops, and its remaining work waits for the next pass.
    Thread-safe: the send step and the poll run in different threads.
    """

    def __init__(self, limit: int = fc.CALLS_PER_MINUTE, window: float = 60.0,
                 clock: Callable[[], float] = time.monotonic):
        self._limit = limit
        self._window = window
        self._clock = clock
        self._calls: deque = deque()
        self._lock = threading.Lock()

    def cool_down(self, seconds: float) -> None:
        """Hold back polling and decisions requests for `seconds` (Fisqua's Retry-After); a later, longer one wins."""
        with self._lock:
            until = self._clock() + max(0.0, float(seconds))
            self._cool_until = max(getattr(self, "_cool_until", 0.0), until)

    def cooling_for(self) -> float:
        """The seconds left of the latest Retry-After; 0 when it has passed."""
        with self._lock:
            return max(0.0, getattr(self, "_cool_until", float("-inf")) - self._clock())

    def cooling(self) -> bool:
        """Whether a Retry-After from a status or decisions answer has not yet passed."""
        with self._lock:
            return self._clock() < getattr(self, "_cool_until", float("-inf"))

    def take(self, reserve: int = 0) -> bool:
        """Count one call and return True, or return False when the window is full.

        With `reserve`, False already when only that many calls are left:
        status batches keep DECISIONS_RESERVED_CALLS for decisions reads.
        """
        with self._lock:
            now = self._clock()
            while self._calls and self._calls[0] <= now - self._window:
                self._calls.popleft()
            if len(self._calls) >= self._limit - max(0, reserve):
                return False
            self._calls.append(now)
            return True


call_budget = CallBudget()


# ---------------------------------------------------------------------------
# Enqueue, at handover and take-back
# ---------------------------------------------------------------------------

def enqueue_handover(db: Session, volume):
    """Queue a new manifest for a volume just handed over; supersede its unsent ones.

    Does not commit: the caller commits it with the handover. Returns the new
    row, queued whatever the configuration (NEH-320): on a unit without
    Fisqua configured, or outside fisqua mode, it waits, and nothing is sent
    (run_fisqua_outbox answers `disabled` or `off_in_this_mode`).
    """
    from app.models.fisqua import FisquaOutbox

    # Whatever the configuration: a manifest queued while Fisqua was
    # configured is no longer the volume's handover, and must not be sent
    # if the configuration returns.
    db.execute(
        update(FisquaOutbox)
        .where(FisquaOutbox.volume_id == volume.id, FisquaOutbox.state.in_(UNSENT))
        .values(state="superseded", next_attempt_at=None)
        .execution_options(synchronize_session=False)
    )
    _cancel_sending(db, volume.id, "superseded")
    row = FisquaOutbox(volume_id=volume.id, manifest_id=str(uuid.uuid4()),
                       stem=volume.filename_stem, state="waiting_for_upload", attempts=0,
                       created_at=_now())
    problem = _reference_problem(volume)
    if problem is not None:
        row.state, row.refusal, row.problems = "refused", "not_exportable", [problem]
        row.last_error = problem["message"]
    db.add(row)
    return row


def handed_over_before(db: Session, volume_id: Optional[int]) -> bool:
    """Whether the volume has been handed over to Fisqua before: it has an outbox row, whatever its state."""
    from app.models.fisqua import FisquaOutbox

    if volume_id is None:
        return False
    return db.query(FisquaOutbox.id).filter(FisquaOutbox.volume_id == volume_id).first() is not None


def hand_over_again_after_missing_change(db: Session, volume_id: Optional[int]):
    """Queue a new handover after a volume's missing records changed, when one is due (contract 1.9 §10.4).

    Called in the transaction of a change to a volume's missing records:
    placeholders inserted (POST /volumes/{id}/records/missing-opening or
    a Fisqua request), a page marked missing (POST /records/{id}/missing-page
    or a Fisqua decision), or a missing record closed (POST
    /records/{id}/close-missing), after that path's record locks, as
    promotion queues its handover after its own. It takes the volume's row
    first (app.core.volume_stem.locked_volume_query), so two changes on one
    volume take turns. Due when the volume has
    been handed over before (it has an outbox row) and now holds no captured
    record other than open missing ones, which the manifest lists as
    missing, and no record waiting for a retake, which would refuse its
    promotion (app.core.recapture_turn.retake_clause). Then it is
    enqueue_handover, as promotion does. Does not commit. Returns the new
    row, or None when none was queued.
    """
    from app.core.recapture_turn import open_missing_clause, retake_clause
    from app.models.volume import Volume
    from app.models.record import Record

    from app.core import volume_stem

    if volume_id is None:
        return None
    # The volume's row, after the caller's record locks, so two missing
    # changes on one volume take turns and only one queues a live handover.
    # The routes and apply_decisions take it before any status change, so
    # here it is usually held already; kept for callers that came without it.
    volume_stem.locked_volume_query(db, volume_id).first()
    if not handed_over_before(db, volume_id):
        return None
    db.flush()
    held = db.query(Record.id).filter(
        Record.volume_id == volume_id,
        ((Record.status == "captured") & ~open_missing_clause()) | retake_clause(),
    ).first()
    volume = db.get(Volume, volume_id)
    if held is not None or volume is None:
        return None
    return enqueue_handover(db, volume)


def _reference_problem(volume) -> Optional[dict]:
    """The reference_code_differs problem when the volume's recorded code is not its stem; else None.

    Contract 1.2 §8: the stem is the reference code, unchanged. Keys use the
    stem and status is polled by the reference code, so a volume whose
    recorded code differs would be filed under one and asked for by the
    other. With no code recorded the stem is the code; a volume with no stem
    is refused for that when its manifest is built.

    The model refuses such a pair for every ORM writer
    (app.models.volume, ReferenceCodeDiffersFromStemError), so the API
    cannot produce one. The check runs here, at handover and again when the
    manifest is built, for rows written before the model had that rule or
    around it (raw SQL).
    """
    recorded = (volume.external_id or "").strip()
    if volume.filename_stem is not None and recorded and recorded != volume.filename_stem:
        return reference_code_differs_problem(volume.filename_stem, volume.external_id)
    return None


def withdraw_unsent(db: Session, volume_id: int) -> None:
    """Withdraw a volume's unsent manifests when its handover is taken back. Does not commit.

    Whatever the configuration, so a row queued while Fisqua was configured
    is not sent for an undone handover once the configuration returns.
    """
    from app.models.fisqua import FisquaOutbox

    db.execute(
        update(FisquaOutbox)
        .where(FisquaOutbox.volume_id == volume_id, FisquaOutbox.state.in_(UNSENT))
        .values(state="withdrawn", next_attempt_at=None)
        .execution_options(synchronize_session=False)
    )
    _cancel_sending(db, volume_id, "withdrawn")


def _cancel_sending(db: Session, volume_id: int, state: str) -> None:
    """Mark the volume's row being sent, if any, to become `state` unless the send delivers it. Does not commit.

    The worker owns a `sending` row until the send ends, so the request asks
    rather than writes the state: delivered or refused stand (Fisqua's
    supersede rule handles a later manifest), anything else takes `state`
    instead of a retry.
    """
    from app.models.fisqua import FisquaOutbox

    db.execute(
        update(FisquaOutbox)
        .where(FisquaOutbox.volume_id == volume_id, FisquaOutbox.state == "sending")
        .values(cancel_requested=state)
        .execution_options(synchronize_session=False)
    )


def _end_send(db: Session, row_id: int, **values) -> Optional[str]:
    """End a `sending` row that was not delivered or refused: `values`, or the state a cancel asked for.

    Commits. Returns the state the row took (None if it was no longer
    sending). One conditional UPDATE each way, so a cancel committed while
    the answer was being read is not lost.
    """
    from app.models.fisqua import FisquaOutbox

    done = db.execute(
        update(FisquaOutbox)
        .where(FisquaOutbox.id == row_id, FisquaOutbox.state == "sending",
               FisquaOutbox.cancel_requested.is_(None))
        .values(**values)
        .execution_options(synchronize_session=False)
    ).rowcount
    if done:
        db.commit()
        return values.get("state")
    cancelled = db.execute(
        update(FisquaOutbox)
        .where(FisquaOutbox.id == row_id, FisquaOutbox.state == "sending",
               FisquaOutbox.cancel_requested.isnot(None))
        .values(state=FisquaOutbox.cancel_requested, next_attempt_at=None,
                last_error=values.get("last_error"))
        .execution_options(synchronize_session=False)
    ).rowcount
    state = db.query(FisquaOutbox.state).filter(FisquaOutbox.id == row_id).scalar() if cancelled else None
    db.commit()
    return state


# ---------------------------------------------------------------------------
# Row helpers of the send pass (app.core.fisqua_outbox_send) and the status
# poll (app.core.fisqua_outbox_status)
# ---------------------------------------------------------------------------

def _move(db: Session, row_id: int, from_states, **values) -> bool:
    """Set `values` on the row if it is still in one of `from_states`; commit. True if it was."""
    from app.models.fisqua import FisquaOutbox

    if isinstance(from_states, str):
        from_states = (from_states,)
    done = db.execute(
        update(FisquaOutbox)
        .where(FisquaOutbox.id == row_id, FisquaOutbox.state.in_(from_states))
        .values(**values)
        .execution_options(synchronize_session=False)
    ).rowcount
    db.commit()
    return bool(done)


def _redacted(answer: TransportResult) -> TransportResult:
    """The transport's answer with the token taken out of every payload it carries."""
    return TransportResult(outcome=answer.outcome, response=redact(answer.response),
                           external_id=redact(answer.external_id), error=redact(answer.error),
                           problems=redact(answer.problems), status=redact(answer.status),
                           status_at=answer.status_at, status_code=answer.status_code,
                           retry_after=answer.retry_after, volumes=redact(answer.volumes),
                           reason=answer.reason, etag=redact(answer.etag))


def _rebuild_unsent(db: Session) -> None:
    """Put manifests built but never sent back to be built again, under new ids. Commits.

    After a version refusal, a `ready` row with no attempt was built by the
    software Fisqua refused. Fisqua has never seen its id, so a new one is
    safe; the manifest is built again, by the updated software, once the
    stop clears.
    """
    from app.models.fisqua import FisquaOutbox

    for (row_id,) in (db.query(FisquaOutbox.id)
                      .filter(FisquaOutbox.state == "ready", FisquaOutbox.attempts == 0).all()):
        _move(db, row_id, "ready", state="waiting_for_upload", manifest=None, reference_code=None,
              manifest_id=str(uuid.uuid4()))
