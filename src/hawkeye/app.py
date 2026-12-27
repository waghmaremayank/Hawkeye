import asyncio
import json
import logging
import secrets
import shutil
import uuid
from contextlib import asynccontextmanager
from urllib.parse import unquote

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from hawkeye import store
from hawkeye.frigate import Frigate
from hawkeye.models import weights_ready
from hawkeye.pipeline import Processor
from hawkeye.settings import DATA, ROOT, MAX_BYTES, AppError

session_token = secrets.token_urlsafe(32)
ingest_lock = asyncio.Lock()


@asynccontextmanager
async def lifespan(app):
    store.init()
    app.state.processor = Processor()
    yield
    app.state.processor.close()


app = FastAPI(title="Hawkeye", version="0.3.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])


@app.middleware("http")
async def local_session(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        if not secrets.compare_digest(request.cookies.get("hawkeye_session", ""), session_token):
            return JSONResponse({"code": "SESSION_REQUIRED", "message": "Open the Hawkeye dashboard to start a local session."}, status_code=401)
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse({"code": "ORIGIN_DENIED", "message": "Use the dashboard on this server."}, status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(AppError)
async def app_error(request, exc):
    return JSONResponse({"code": exc.code, "message": exc.message}, status_code=exc.status)


@app.exception_handler(Exception)
async def unexpected_error(request, exc):
    reference = uuid.uuid4().hex[:12]
    logging.getLogger("hawkeye").exception("Unexpected failure %s", reference, exc_info=exc)
    return JSONResponse({"code": "SERVER_ERROR", "message": f"An unexpected error occurred. Check the local server log for reference {reference}. Refresh the clip list before retrying."}, status_code=500)


@app.get("/")
def index():
    response = FileResponse(ROOT / "dashboard/index.html")
    response.set_cookie("hawkeye_session", session_token, httponly=True, samesite="strict")
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/health")
def health():
    return {"models_ready": weights_ready(), "frigate_configured": bool(Frigate().url), "mode": "Local clip review", "version": "0.3.0"}


@app.get("/api/clips")
def clips():
    return store.all_jobs()


def reserve(name, source):
    if sum(j["status"] in {"uploading", "queued", "processing"} for j in store.all_jobs()) >= 4:
        raise AppError("QUEUE_FULL", "Four clips are already queued. Wait for a clip to finish before adding another.", 429)
    job_id = uuid.uuid4().hex
    folder = DATA / job_id
    folder.mkdir()
    store.create(job_id, name[:160], source)
    return job_id, folder


def enqueue(job_id):
    job = store.update(job_id, status="queued", stage="Queued")
    app.state.processor.submit(job_id)
    return job


@app.post("/api/clips", status_code=202)
async def upload(request: Request):
    name = unquote(request.headers.get("x-filename", "clip.mp4")).replace("\\", "/").split("/")[-1]
    if not name.lower().endswith((".mp4", ".mov", ".avi", ".webm", ".mkv")):
        raise AppError("FILE_TYPE", "Choose an MP4, MOV, AVI, MKV, or WebM clip.")
    async with ingest_lock:
        job_id, folder = reserve(name, "Uploaded clip")
        try:
            total = 0
            with (folder / "source").open("wb") as output:
                async for chunk in request.stream():
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise AppError("UPLOAD_LIMIT", "Choose a clip smaller than 150 MB.", 413)
                    output.write(chunk)
            if total == 0:
                raise AppError("EMPTY_UPLOAD", "The file is empty. Choose a video clip.")
        except Exception:
            (folder / "source").unlink(missing_ok=True)
            store.update(job_id, status="failed", error={"code": "UPLOAD_FAILED", "message": "Upload did not finish. Upload the clip again."})
            raise
        return enqueue(job_id)


@app.post("/api/example", status_code=202)
async def example():
    path = ROOT / "data/raw/example.mp4"
    if not path.exists():
        raise AppError("EXAMPLE_MISSING", "The local example is unavailable. Upload your own authorized clip.", 404)
    async with ingest_lock:
        job_id, folder = reserve("Bus interior · example", "User-provided dataset clip")
        shutil.copyfile(path, folder / "source")
        return enqueue(job_id)


@app.get("/api/clips/{job_id}/results")
def results(job_id: str):
    job = store.get(job_id)
    if job["status"] != "complete":
        raise AppError("NOT_READY", "Analysis is still processing or needs attention.", 409)
    return json.loads((DATA / job_id / "results.json").read_text(encoding="utf-8"))


@app.get("/api/clips/{job_id}/video")
def video(job_id: str):
    store.get(job_id)
    path = DATA / job_id / "playback.mp4"
    if not path.exists():
        raise AppError("VIDEO_NOT_READY", "Playback is being prepared. Wait for preparation to finish.", 409)
    return FileResponse(path, media_type="video/mp4")


@app.post("/api/clips/{job_id}/retry", status_code=202)
async def retry(job_id: str):
    async with ingest_lock:
        job = store.get(job_id)
        if job["status"] != "failed":
            raise AppError("ALREADY_RUNNING", "Only failed analyses can be retried.", 409)
        if not (DATA / job_id / "source").exists():
            raise AppError("SOURCE_MISSING", "Upload the source clip again.", 409)
        if sum(j["status"] in {"queued", "processing"} for j in store.all_jobs()) >= 4:
            raise AppError("QUEUE_FULL", "Wait for a queued clip to finish, then retry.", 429)
        return enqueue(job_id)


@app.get("/api/frigate/events")
async def frigate_events():
    return await Frigate().events()


@app.post("/api/frigate/events/{event_id}/import", status_code=202)
async def frigate_import(event_id: str):
    async with ingest_lock:
        job_id, folder = reserve(f"Frigate · {event_id}", "Frigate recording")
        try:
            await Frigate().download(event_id, folder / "source")
        except Exception:
            (folder / "source").unlink(missing_ok=True)
            store.update(job_id, status="failed", error={"code": "FRIGATE_IMPORT_FAILED", "message": "Recording import failed. Check the Frigate connection and import again."})
            raise
        return enqueue(job_id)


app.mount("/static", StaticFiles(directory=ROOT / "dashboard"), name="static")
