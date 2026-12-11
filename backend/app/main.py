# Version: 0.5.0

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from contextlib import asynccontextmanager
import logging
import threading

from app.core.db import init_db
from app.core.schema import assert_schema_at_head
from app.core.config import log_environment_names, settings
from app.core.logging_setup import configure_logging

# Before the routers are imported, so their import-time lines are kept too.
configure_logging()
# Which settings came under CAPTUA_ names and which under the older DTK_ names.
log_environment_names()

from app.api.records import router as records_router
from app.api.cameras import router as cameras_router
from app.api.projects import router as projects_router
from app.api.volumes import router as volumes_router
from app.api.colour_card import router as colour_card_router
from app.api.auth import router as auth_router, users_router
from app.api.system import router as system_router
from app.api.activity import router as activity_router
from app.api.imports import router as imports_router
from app.api.fisqua import router as fisqua_router
from app.api.network import router as network_router
from app.api.quick_scan import router as quick_scan_router
from app.api.quick_scan_admin import router as quick_scan_admin_router
from app.api.space import enforce_space

# How long the shutdown waits for the CHDK start-up scan to end before it
# closes the backend. Closing waits for an enumeration in progress anyway;
# this bound covers a scan still building the backend.
CAMERA_STARTUP_JOIN_S = 30.0


def _start_camera_startup_scan(backend_name):
    """Build the CHDK backend and enumerate once, in a background thread.

    The backend is otherwise built on the first camera request, so until
    someone opens the dashboard no body is open and the keep-alive has no
    backend to run in (capture/backends/chdk_keepalive.py, _KEEPALIVE_INTERVAL_S).
    Start-up does not wait for the cameras, and a failure is logged at
    WARNING and is not fatal. Nothing is done for the other backends.

    Once shutdown has begun (restart_latch.begin_shutdown) no backend is
    built and no enumeration started; the shutdown joins this thread before
    it closes the backend.

    Returns:
        The thread, or None for a backend other than chdk.
    """
    if backend_name != "chdk":
        return None
    from app.core import restart_latch
    from capture import service as capture_service
    from capture import service_log

    def scan():
        try:
            if restart_latch.shutting_down():
                return
            backend = capture_service.get_backend()
            if restart_latch.shutting_down():
                return
            backend.list_devices()
        except Exception as exc:
            service_log.subprocess_logger.warning(
                f"[chdk] start-up camera scan failed ({exc!r}); the cameras "
                "are opened at the first camera request instead"
            )

    thread = threading.Thread(target=scan, name="chdk-startup-scan", daemon=True)
    thread.start()
    return thread


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    # Refuse to serve against an un-migrated schema so the failure is loud at startup rather than a later 500 in the field
    assert_schema_at_head()
    # Key directories in /dev/shm that an earlier backend left when it was killed (app.core.provision_runner).
    from app.core import provision_runner
    if provision_runner.DEV_SHM.is_dir():
        provision_runner.sweep_abandoned(provision_runner.DEV_SHM)
    # Never serve with a CAMERA_BACKEND this build does not have (NEH-268).
    # Checked here rather than where the backend is built, because that
    # happens lazily on the first capture. apply_at_startup sets an unknown
    # explicit value aside and resolves a kind the build has (NEH-405), so the
    # guard passes and the service starts; it refuses only a kind resolution
    # did not settle. Imported inside the lifespan, as shutdown_backend is, so
    # importing the application does not pull in the capture stack.
    from capture.service import assert_camera_backend_configured
    # Which kind of camera the unit drives: the administrator's stored
    # choice, an explicit CAMERA_BACKEND, detection, or the kind last used
    # (app.core.camera_kind), written where the guard and the drivers read it.
    from app.core import camera_kind

    camera_kind.apply_at_startup()
    camera_backend = assert_camera_backend_configured()
    # Finish or discard any project rename interrupted by a crash/power loss before serving requests
    from app.core.db import SessionLocal
    from app.core.project_rename_recovery import reconcile_pending_rename
    db = SessionLocal()
    try:
        reconcile_pending_rename(db)
        # Finish or undo an adoption of captures a crash interrupted, before
        # the layout migration's repair of volumes' manifests could copy the
        # source's records into the target under their old names
        # (app.core.adopt_journal).
        from app.core.adopt_journal import recover_adoption_at_startup
        recover_adoption_at_startup(db)
        # Move the files of each volume with a file name stem from the
        # name-based layout into `<stem>/`, completing a batch a crash
        # interrupted; a no-op once every such volume is done
        # (app.core.volume_layout).
        from app.core.volume_layout import migrate_volume_layout_at_startup
        migrate_volume_layout_at_startup(db)
        # A quick scan whose removal a stop cut short is open again, so its
        # owner can collect or remove what is left (app.core.quick_scan). A
        # failure is logged and the start goes on: the session then waits in
        # `removing` until the next start.
        from app.core.quick_scan_removal import reopen_interrupted_removals
        try:
            reopen_interrupted_removals(db)
        except Exception as exc:
            logging.getLogger(__name__).warning(f"Quick scan: interrupted removals not reopened at start: {exc!r}")
    finally:
        db.close()
    # The quick scans' accounting of running time takes its starting point,
    # before any request (app.core.quick_scan_expiry); the time the backend
    # was not running is not counted.
    from app.core.quick_scan_expiry import start_accounting

    start_accounting()
    # Remove the temporary full-size files whose day is over, and the staging
    # files of a fetch the last stop cut short (app.core.full_size_fetch).
    from app.core import full_size_fetch

    full_size_fetch.sweep(at_startup=True)
    # Write the unit's mode on first start after the upgrade that brought it,
    # with the mode the configuration implies (app.core.unit_mode); a no-op
    # once written. Before the schedulers, whose runs read it.
    from app.core import unit_mode

    unit_mode.initialise()
    # Write the unit's device id on first start (app.core.device_id); a
    # no-op once written. A file that does not hold one is logged and kept,
    # and the unit cannot ask Fisqua for a pairing code until it is repaired.
    from app.core import device_id

    device_id.initialise()
    # Schedule the offsite catalogue dump (NEH-249). A no-op on a unit with no
    # offsite remote configured.
    from app.core.catalogue_backup import catalogue_backup_scheduler

    catalogue_backup_scheduler.start()
    # Schedule the offsite image upload (NEH-227). A no-op on a unit with no
    # offsite remote or no tenant prefix configured.
    from app.core.image_upload_schedule import image_upload_scheduler

    image_upload_scheduler.start()
    # Poll Fisqua for the status of sent volumes, every ten minutes
    # (app.core.fisqua_outbox). A no-op on a unit with Fisqua not configured.
    from app.core.fisqua_outbox_status import fisqua_status_scheduler

    fisqua_status_scheduler.start()
    # Remove expired testing material every hour, whether the testing space
    # is on or off (app.core.testing_space).
    from app.core.testing_space_purge import testing_expiry_scheduler

    testing_expiry_scheduler.start()
    # Remove every hour the quick-scan pictures nobody collected in time
    # (app.core.quick_scan_expiry).
    from app.core.quick_scan_expiry import quick_scan_expiry_scheduler

    quick_scan_expiry_scheduler.start()
    # Open the CHDK cameras now rather than at the first camera request, so
    # the keep-alive covers a body switched on before anyone opens the
    # dashboard. Last, so a start-up step that fails leaves no camera open.
    camera_scan = _start_camera_startup_scan(camera_backend)
    yield
    # First: from here no provisioning run starts and pairing starts no
    # scheduler (app.core.restart_latch).
    from app.core import restart_latch

    restart_latch.begin_shutdown()
    # End any pairing session (app.core.fisqua_pairing_service): its secret
    # is dropped and its thread joined.
    from app.core.fisqua_pairing_service import pairing_registry

    pairing_registry.shutdown()
    testing_expiry_scheduler.stop()
    quick_scan_expiry_scheduler.stop()
    fisqua_status_scheduler.stop()
    image_upload_scheduler.stop()
    catalogue_backup_scheduler.stop()
    # The CHDK start-up scan sees the shutdown flag and builds nothing more;
    # one already under way is waited for, so the backend it builds is the
    # one shutdown_backend closes.
    # Not covered: a scan that has passed its second shutdown check and
    # stalls for the whole bound before list_devices takes the layout lock
    # would enumerate a backend that cleanup has already closed. cleanup
    # leaves a backend usable, so nothing refuses that enumeration.
    if camera_scan is not None:
        camera_scan.join(CAMERA_STARTUP_JOIN_S)
    # The camera backends hold a PTP claim on each body for the life of the
    # process. Closing them here waits for whatever capture is still running
    # and releases the cameras, so a restart finds them free rather than
    # claimed by a process that has gone.
    from capture.service import shutdown_backend

    shutdown_backend()

# A request that names a volume by its 0.4.0 name (collection_id and the
# others) is refused on every route before the route's own dependencies and
# its handler run (app.core.old_api_names); removed in 0.6.0.
from app.core.old_api_names import refuse_old_api_names

app = FastAPI(lifespan=lifespan, dependencies=[Depends(refuse_old_api_names)])

# A request that can change something (any method but GET, HEAD and OPTIONS)
# is refused unless it says it comes from an interface build of this
# backend's own version (app.core.interface_version). A middleware, not a
# dependency, so it runs before routing, before FastAPI reads and parses a
# body, and for every route of every router alike. Added first, so it runs
# after the CORS middlewares below: they answer preflights, and a refusal of
# a cross-origin request carries their headers.
from app.core.interface_version import (
    BACKEND_HEADER as BACKEND_VERSION_HEADER,
    HEADER as INTERFACE_VERSION_HEADER,
    BackendVersionMiddleware,
    InterfaceVersionMiddleware,
)

app.add_middleware(InterfaceVersionMiddleware)

# Allow Svelte frontend API access. Origins use a deployment allowlist. On an
# appliance the kiosk opens the frontend container at http://localhost:3000
# while the API is reached through nginx at http://<host>/api, so the kiosk is
# cross-origin too, not only the dev server. A response header the frontend
# reads must be listed in expose_headers: Retry-After is, so the login page
# can say how long a lockout lasts, and X-Captua-Backend-Version is, so the
# page can check which release answered (app.core.interface_version).
# The browser session is an httpOnly cookie (app/api/auth_request.py), so credentials
# are allowed and the origins must be an explicit list, never "*"
# (app/core/config.py refuses to start with one). X-Requested-With is the
# CSRF header that a cookie-authenticated state change must carry, and
# X-Captua-Interface-Version the version of the interface that sends it.
# Methods and headers are restricted to those required by the app.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Bootstrap-Token", "X-Requested-With",
                   INTERFACE_VERSION_HEADER],
    expose_headers=["X-Capture-Seconds", "X-Capture-Bytes", "X-Focal-Length", "X-Page-Layout", "Retry-After",
                    BACKEND_VERSION_HEADER],
)
# The kiosk's first-run page, at http://localhost, asks the backend's
# loopback address for GET /auth/setup/status and POST /auth/register, and
# nothing else, without credentials (app.core.first_run_cors). Added after
# CORSMiddleware so it runs before it.
from app.core.first_run_cors import FirstRunCORSMiddleware

app.add_middleware(FirstRunCORSMiddleware, configured_origins=settings.CORS_ORIGINS)
# The quick scan screen on the kiosk asks the backend's loopback address for
# its USB drives and the start of a copy, with the session cookie, and for
# nothing else (app.core.kiosk_cors); those routes answer local requests only.
from app.core.kiosk_cors import KioskCORSMiddleware

app.add_middleware(KioskCORSMiddleware, configured_origins=settings.CORS_ORIGINS)
# Every answer states the release this backend runs, so that a page of
# another build uses nothing from it (app.core.interface_version). Added
# last, so it runs first and its header is on the CORS middlewares' own
# answers too.
app.add_middleware(BackendVersionMiddleware)

# Every router runs the testing space's access rule (app.api.space), so a
# route added to any of them later runs it too.
_SPACE = [Depends(enforce_space)]
app.include_router(records_router, prefix="/records", tags=["records"], dependencies=_SPACE)
app.include_router(cameras_router, prefix="/cameras", tags=["cameras"], dependencies=_SPACE)
app.include_router(projects_router, prefix="/projects", tags=["projects"], dependencies=_SPACE)
app.include_router(volumes_router, prefix="/volumes", tags=["volumes"], dependencies=_SPACE)
app.include_router(colour_card_router, prefix="/volumes", tags=["colour-card"], dependencies=_SPACE)
app.include_router(auth_router, prefix="/auth", tags=["auth"], dependencies=_SPACE)
app.include_router(users_router, prefix="/users", tags=["users"], dependencies=_SPACE)
app.include_router(system_router, prefix="/system", tags=["system"], dependencies=_SPACE)
app.include_router(activity_router, prefix="/activity", tags=["activity"], dependencies=_SPACE)
app.include_router(imports_router, prefix="/imports", tags=["imports"], dependencies=_SPACE)
app.include_router(fisqua_router, prefix="/fisqua", tags=["fisqua"], dependencies=_SPACE)
app.include_router(network_router, prefix="/network", tags=["network"], dependencies=_SPACE)
app.include_router(quick_scan_router, prefix="/quick-scan", tags=["quick-scan"], dependencies=_SPACE)
app.include_router(quick_scan_admin_router, prefix="/quick-scan", tags=["quick-scan"], dependencies=_SPACE)


from app.core.storage_override import StorageUnavailableError
from app.models.volume import (
    ReferenceCodeDiffersFromStemError,
    StemDirectoryCollisionError,
    StemHeldOffsiteError,
)


@app.exception_handler(StorageUnavailableError)
async def storage_unavailable(request: Request, exc: StorageUnavailableError):
    """A write into the projects tree refused because the override root is not usable."""
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(StemDirectoryCollisionError)
async def stem_directory_taken(request: Request, exc: StemDirectoryCollisionError):
    """A stem and a project's directory name refused at a flush that no route checked first."""
    return JSONResponse(status_code=409, content={"detail": {"message": str(exc)}})


@app.exception_handler(StemHeldOffsiteError)
async def stem_held_offsite(request: Request, exc: StemHeldOffsiteError):
    """A stem with offsite objects keyed under it, refused at a flush."""
    return JSONResponse(status_code=409, content={"detail": {"message": str(exc)}})


@app.exception_handler(ReferenceCodeDiffersFromStemError)
async def reference_code_differs_from_stem(request: Request, exc: ReferenceCodeDiffersFromStemError):
    """A volume's reference code and stem set to different values, refused at a flush."""
    return JSONResponse(status_code=409, content={"detail": {
        "message": str(exc), "reason": exc.reason,
        "external_id": exc.external_id, "filename_stem": exc.filename_stem,
    }})


from app.models.project import TestingSpaceError
from app.schemas.user import PasswordRefused
from fastapi.exceptions import RequestValidationError
from app.core.validation_errors import plain_errors


@app.exception_handler(RequestValidationError)
async def validation_refused(request: Request, exc: RequestValidationError):
    """Every router's 422 (app.core.validation_errors.plain_errors).

    Errors raised at the request-validation boundary carry `type`, `loc` and
    `msg` and no submitted value. A route's own HTTPException message may
    name a non-credential parameter it refused (for example an unknown time
    zone or a resolution). No credential, hash or token is ever placed in a
    response or a log line.
    """
    return JSONResponse(status_code=422, content={"detail": plain_errors(exc.errors())})


@app.exception_handler(PasswordRefused)
async def password_refused(request: Request, exc: PasswordRefused):
    """A new password the rule refuses (app.schemas.user.check_new_password): 422 with its code, never the password."""
    return JSONResponse(status_code=422, content={"detail": exc.detail()})


@app.exception_handler(TestingSpaceError)
async def testing_space_refused(request: Request, exc: TestingSpaceError):
    """A write that would put testing and real work together, refused at a flush that no route checked first.

    The detail carries the code and its public message, never the stored
    values the exception names.
    """
    from app.core import testing_space

    code = exc.code or testing_space.CROSS_SPACE
    message = testing_space.NAMESPACE_MESSAGES.get(code, testing_space.CROSS_SPACE_MESSAGE)
    return JSONResponse(status_code=409, content={"detail": {"code": code, "message": message}})


@app.get("/health")
def health():
    return {"status": "ok"}
