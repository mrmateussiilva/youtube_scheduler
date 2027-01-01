"""API local e fila SQLite com um único consumidor."""

import fcntl
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import time
from contextlib import asynccontextmanager, closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Event, Lock, Thread
from typing import Annotated
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
from zoneinfo import available_timezones

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

import google_api as google

DATA = Path(os.getenv("DATA_DIR", "data/v2"))
PROCESSING_TIMEOUT = int(os.getenv("PROCESSING_TIMEOUT_SECONDS", "7200"))
if PROCESSING_TIMEOUT < 1:
    raise ValueError("PROCESSING_TIMEOUT_SECONDS deve ser positivo")
PUBLIC = "id, channel_id, state, video_id, error, created_at, updated_at"
FIELDS = {
    "channel",
    "drive_file_id",
    "title",
    "description",
    "tags",
    "category_id",
    "made_for_kids",
    "contains_synthetic_media",
    "idempotency_key",
}


def now():
    return datetime.now(UTC).isoformat()


def database():
    db = sqlite3.connect(DATA / "jobs.sqlite3", timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    return db


def initialize():
    with closing(database()) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, key TEXT UNIQUE NOT NULL, payload TEXT NOT NULL,
            channel_id TEXT NOT NULL, state TEXT NOT NULL, video_id TEXT,
            error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )""")
        columns = {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}
        for name in ("deadline", "next_check", "delay", "retry_sync"):
            if name not in columns:
                db.execute(f"ALTER TABLE jobs ADD COLUMN {name} INTEGER")
        for name in ("confirmed", "published", "visibility", "thumbnail", "checked"):
            if name not in columns:
                db.execute(f"ALTER TABLE jobs ADD COLUMN {name} TEXT")
        db.executescript("""
          CREATE TABLE IF NOT EXISTS events (
              seq INTEGER PRIMARY KEY, at TEXT, level TEXT, job TEXT, message TEXT);
          CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT);
          CREATE TABLE IF NOT EXISTS admins (
              email TEXT PRIMARY KEY, sub TEXT NOT NULL, bound_at TEXT NOT NULL);
          CREATE TRIGGER IF NOT EXISTS created AFTER INSERT ON jobs BEGIN
              INSERT INTO events(at,level,job,message) VALUES(NEW.created_at,'info',NEW.id,NEW.state);
          END;
          CREATE TRIGGER IF NOT EXISTS changed AFTER UPDATE OF state ON jobs WHEN NEW.state!=OLD.state BEGIN
              INSERT INTO events(at,level,job,message) VALUES(NEW.updated_at,
                  CASE WHEN NEW.error IS NULL THEN 'info' ELSE 'error' END,NEW.id,coalesce(NEW.error,NEW.state));
          END;
        """)
        db.execute("""CREATE INDEX IF NOT EXISTS queued_jobs ON jobs(created_at)
                      WHERE state='queued'""")
        db.execute("""CREATE INDEX IF NOT EXISTS processing_due ON jobs(next_check)
                      WHERE state='processing'""")
        db.execute(
            """UPDATE jobs SET state='processing', error=NULL,
                      deadline=coalesce(deadline, ?), next_check=coalesce(next_check, 0)
                      WHERE video_id IS NOT NULL AND state IN
                      ('queued','downloading','uploading','verifying','processing','uncertain')""",
            (time.time() + PROCESSING_TIMEOUT,),
        )
        db.execute(
            """UPDATE jobs SET state='uncertain', error='reconcile_upload',
                      updated_at=? WHERE state='uploading'""",
            (now(),),
        )
        db.execute(
            "UPDATE jobs SET state='queued', updated_at=? WHERE state='downloading'",
            (now(),),
        )
    for path in DATA.glob("job-*"):
        if not re.fullmatch(r"job-[a-f0-9]{32}-[a-z0-9_]{8}", path.name):
            continue
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)


def update(job_id, state, error=None, video_id=None):
    with closing(database()) as db:
        db.execute(
            """UPDATE jobs SET state=?, error=?, video_id=coalesce(?, video_id),
                      updated_at=? WHERE id=?""",
            (state, error, video_id, now(), job_id),
        )


def process(job):
    job_id = job["id"]
    # Uma referência antiga da fila nunca autoriza um segundo envio.
    with closing(database()) as db:
        job = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if job["state"] not in ("queued", "processing"):
        return
    data = json.loads(job["payload"])
    video_id, deadline = job["video_id"], job["deadline"]
    if deadline and time.time() >= deadline:
        update(job_id, "failed", "processing_timeout")
        return
    stage = "channel"
    try:
        client = google.youtube(data["channel"], job["channel_id"])
        with TemporaryDirectory(dir=DATA, prefix=f"job-{job_id}-") as folder:
            video = Path(folder) / "video"
            if not video_id:
                if job["state"] != "queued":
                    update(job_id, "failed", "missing_video_id")
                    return
                stage = "download"
                with closing(database()) as db:
                    if not db.execute(
                        "UPDATE jobs SET state='downloading', updated_at=? WHERE id=? AND state='queued' AND video_id IS NULL",
                        (now(), job_id),
                    ).rowcount:
                        return
                progress[job_id] = 0
                google.progress.set(lambda value: progress.update({job_id: value}))
                mime = google.retry(
                    lambda: google.download(data["drive_file_id"], video)
                )
                if data["publish_at"] and data["publish_at"] <= now():
                    stage = "schedule_expired"
                    raise ValueError
                with closing(database()) as db:
                    if not db.execute(
                        "UPDATE jobs SET state='uploading',updated_at=? WHERE id=? AND state='downloading'",
                        (now(), job_id),
                    ).rowcount:
                        return
                progress[job_id] = 0
                stage = "upload"
                video_id = google.upload(client, data, video, mime)
                if not video_id:
                    raise ValueError
                deadline = time.time() + PROCESSING_TIMEOUT
                with closing(database()) as db:
                    db.execute(
                        """UPDATE jobs SET state='processing', video_id=?,
                                  deadline=?, next_check=0, updated_at=? WHERE id=?""",
                        (video_id, deadline, now(), job_id),
                    )
                stage = "cleanup"
                video.unlink()
            stage = "verification"
            result = google.verify(client, video_id, data)
            if result == "processing":
                delay = min(300, (job["delay"] or 15) * 2)
                with closing(database()) as db:
                    db.execute(
                        """UPDATE jobs SET delay=?, next_check=?, updated_at=?
                                  WHERE id=?""",
                        (delay, min(deadline, time.time() + delay), now(), job_id),
                    )
                return
            if result != "done":
                update(job_id, "failed", result)
                return
            with closing(database()) as db:
                db.execute(
                    "UPDATE jobs SET confirmed=?,visibility=?,checked=NULL WHERE id=?",
                    (data["publish_at"], data["privacy"], job_id),
                )
            if thumb := data["thumbnail_file_id"]:
                stage = "thumbnail"
                image = Path(folder) / "thumbnail"
                mime = google.retry(
                    lambda: google.download(thumb, image, thumbnail=True)
                )
                google.thumbnail(client, video_id, image, mime)
        update(job_id, "done")
    except Exception as exc:  # noqa: BLE001 - isola cada job de erros do SDK
        # Nunca expor mensagens do SDK, URLs de sessão ou tokens.
        refused = isinstance(exc, google.UploadRefused)
        detail = str(exc) if refused else google.error_code(exc)
        event(detail, job_id, "error")
        logging.getLogger("uvicorn.error").warning(
            "job %s etapa %s: %s", job_id, stage, detail
        )
        if refused:
            update(job_id, "failed", "upload_refused")
        elif stage == "upload":
            update(job_id, "uncertain", "reconcile_upload", video_id)
        else:
            with closing(database()) as db:
                db.execute(
                    "UPDATE jobs SET state='failed',error=?,updated_at=? WHERE id=? AND state!='cancelled'",
                    (stage, now(), job_id),
                )
    finally:
        google.progress.set(lambda value: None)
        progress.pop(job_id, None)


def worker(stop):
    next_sync = time.monotonic() + 10
    while not stop.is_set():
        if time.monotonic() >= next_sync:
            next_sync = time.monotonic() + 60
            reconcile()
        with closing(database()) as db:
            job = db.execute(
                """SELECT * FROM jobs WHERE state='processing' AND next_check<=?
                                ORDER BY next_check, rowid LIMIT 1""",
                (time.time(),),
            ).fetchone()
            if not job:
                job = db.execute("""SELECT * FROM jobs WHERE state='queued'
                                    ORDER BY created_at, rowid LIMIT 1""").fetchone()
        if job:
            process(job)
        else:
            stop.wait(0.5)


@asynccontextmanager
async def lifespan(app):
    token = integration_token()
    if not token or not token.isascii() or not token.isprintable() or " " in token:
        raise RuntimeError("Configure API_TOKEN")
    app.state.token = token
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (DATA / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        initialize()
        app.state.auth = admin_config()
        app.state.sessions = {}
        app.state.logins = {}
        app.state.integrations = {}
        event("service_start")
        if not app.state.auth["ready"]:
            event("login_unconfigured", level="warning")
        stop = Event()
        thread = Thread(target=worker, args=(stop,), name="youtube-worker")
        app.state.worker = thread
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()


async def authenticate(request: Request):
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not secrets.compare_digest(
        token.encode(), request.app.state.token.encode()
    ):
        raise HTTPException(401, "Unauthorized", headers={"WWW-Authenticate": "Bearer"})


app = FastAPI(
    version="2.0.0",
    lifespan=lifespan,
    openapi_url=None,
)
api = APIRouter(dependencies=[Depends(authenticate)])


def validate(data):
    invalid = HTTPException(422, "Metadados inválidos")
    if (
        not isinstance(data, dict)
        or not FIELDS <= data.keys()
        or data.keys() - FIELDS - {"thumbnail_file_id", "privacy", "publish_at"}
    ):
        raise invalid
    data.setdefault("privacy", "private")
    data.setdefault("thumbnail_file_id", None)
    data.setdefault("publish_at", None)
    for key in (
        "channel",
        "drive_file_id",
        "title",
        "description",
        "category_id",
        "idempotency_key",
    ):
        if not isinstance(data[key], str):
            raise invalid
    if not google.ALIAS.fullmatch(data["channel"]) or not re.fullmatch(
        r"[0-9]{1,6}", data["category_id"]
    ):
        raise invalid
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", data["idempotency_key"]):
        raise invalid
    for key in ("drive_file_id", "thumbnail_file_id"):
        value = data[key]
        if value is not None and (
            not isinstance(value, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", value)
        ):
            raise invalid
    if not all(
        isinstance(data[k], bool) for k in ("made_for_kids", "contains_synthetic_media")
    ):
        raise invalid
    if (
        not data["title"].strip()
        or len(data["title"]) > 100
        or len(data["description"].encode()) > 5000
    ):
        raise invalid
    tags = data["tags"]
    if not isinstance(tags, list) or not all(
        isinstance(t, str) and t.strip() for t in tags
    ):
        raise invalid
    if len(",".join(tags)) + sum(2 for t in tags if " " in t) > 500:
        raise invalid
    if re.search(r"[<>\x00]", data["title"] + data["description"] + "".join(tags)):
        raise invalid
    if data["privacy"] not in ("private", "unlisted", "public"):
        raise invalid
    when = data["publish_at"]
    if when is not None:
        if (
            data["privacy"] != "private"
            or not isinstance(when, str)
            or not re.fullmatch(
                r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)", when
            )
        ):
            raise HTTPException(422, "Agendamento exige private e data com fuso")
        data["publish_at"] = datetime.fromisoformat(when).astimezone(UTC).isoformat()


@api.get("/health")
def health():
    if not app.state.worker.is_alive():
        raise HTTPException(503, "Worker parado")
    with closing(database()) as db:
        db.execute("SELECT id FROM jobs LIMIT 1")
    return {"status": "ok"}


@api.get("/channels")
def channels():
    return google.channels()


@api.post("/upload", status_code=202)
async def upload(request: Request):
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 65536:
            raise HTTPException(413, "JSON excede 64 KiB")
    try:
        data = json.loads(body)
        validate(data)
        payload = json.dumps(data, sort_keys=True, ensure_ascii=False)
        payload.encode()
    except (ValueError, OverflowError, RecursionError):
        raise HTTPException(422, "JSON ou data inválida") from None
    return await run_in_threadpool(enqueue, data, payload)


def enqueue(data, payload):
    key = data["idempotency_key"]
    with closing(database()) as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            "SELECT id, payload FROM jobs WHERE key=?", (key,)
        ).fetchone()
        if existing:
            if existing["payload"] != payload:
                raise HTTPException(409, "Chave já usada com outros dados")
            return {"id": existing["id"]}
        if data["publish_at"] and data["publish_at"] <= now():
            raise HTTPException(422, "Data deve estar no futuro")
        channel_id = google.channels().get(data["channel"])
        if not channel_id:
            raise HTTPException(422, "Canal desconhecido")
        job_id, created = uuid4().hex, now()
        db.execute(
            """INSERT INTO jobs (id,key,payload,channel_id,state,created_at,updated_at)
                      VALUES (?,?,?,?,'queued',?,?)""",
            (job_id, key, payload, channel_id, created, created),
        )
        db.commit()
    return {"id": job_id}


@api.get("/jobs/{id}")
def get_job(id: str):
    with closing(database()) as db:
        job = db.execute(f"SELECT {PUBLIC} FROM jobs WHERE id=?", (id,)).fetchone()
    if not job:
        raise HTTPException(404, "Job desconhecido")
    return dict(job)


app.include_router(api)
BASE = Path(__file__).resolve().parent
DOCKER = os.getenv("SCHEDULER_DOCKER") == "1"
ENV_FILE = DATA / "api-token.env" if DOCKER else BASE / ".env.v2"


def integration_token():
    if DOCKER and ENV_FILE.is_file():
        return ENV_FILE.read_text().strip().removeprefix("API_TOKEN=")
    return os.environ.get("API_TOKEN", "")


ORIGIN = "http://127.0.0.1:8082"
LOGIN_MESSAGES = {
    "denied": "Autorização cancelada no Google.",
    "expired": "A tentativa de login expirou. Tente novamente.",
    "failed": "Não foi possível validar sua identidade no Google.",
    "unauthorized": "Esta conta não tem acesso administrativo.",
    "config": "Login não configurado. Confira as variáveis de ambiente no README.",
}
progress = {}
settings_lock = Lock()
schedule_lock = Lock()


def event(message, job=None, level="info"):
    with closing(database()) as db:
        db.execute(
            "INSERT INTO events(at,level,job,message) VALUES(?,?,?,?)",
            (now(), level, job, message),
        )


def reconcile():
    # No máximo um lote por minuto. Priorizar agendas vencidas, sem consultar o Google pelo polling da UI.
    with closing(database()) as db:
        due = db.execute("""SELECT id,video_id,channel_id,json_extract(payload,'$.channel') AS alias,
                  visibility,confirmed,published FROM jobs WHERE video_id IS NOT NULL
                  AND state IN ('done','failed') AND (checked IS NULL OR retry_sync<=unixepoch() OR
                  julianday(checked) < julianday('now') - CASE
                    WHEN confirmed IS NOT NULL AND julianday(confirmed)<=julianday('now') THEN 5.0/1440
                    WHEN confirmed IS NOT NULL THEN 1.0/24 ELSE 0.5 END)
                  ORDER BY checked LIMIT 500""").fetchall()
    if not due:
        return
    alias = due[0]["alias"]
    batch = [
        r
        for r in due
        if r["alias"] == alias and r["channel_id"] == due[0]["channel_id"]
    ][:50]
    stamp = now()
    with closing(database()) as db:
        db.executemany(
            "UPDATE jobs SET checked=?,retry_sync=NULL WHERE id=?",
            [(stamp, r["id"]) for r in batch],
        )
    try:
        with schedule_lock:
            client = google.youtube(alias, due[0]["channel_id"])
            items = google.observations(client, [r["video_id"] for r in batch])
            with closing(database()) as db:
                for row in batch:
                    item = items.get(row["video_id"])
                    if not item or item["snippet"]["channelId"] != row["channel_id"]:
                        db.execute(
                            """UPDATE jobs SET visibility='unavailable',confirmed=NULL,
                                      published=NULL,thumbnail=NULL WHERE id=? AND checked=?""",
                            (row["id"], stamp),
                        )
                        if row["visibility"] != "unavailable":
                            event("video_unavailable", row["id"], "warning")
                        continue
                    status = item["status"]
                    visibility = status["privacyStatus"]
                    confirmed = status.get("publishAt")
                    published = (
                        item["snippet"].get("publishedAt")
                        if visibility == "public"
                        and status.get("uploadStatus") == "processed"
                        else None
                    )
                    thumbnail = (
                        item["snippet"]
                        .get("thumbnails", {})
                        .get("default", {})
                        .get("url")
                    )
                    db.execute(
                        """UPDATE jobs SET visibility=?,confirmed=?,published=?,thumbnail=?
                                  WHERE id=? AND checked=?""",
                        (visibility, confirmed, published, thumbnail, row["id"], stamp),
                    )
                    if (visibility, confirmed, published) != (
                        row["visibility"],
                        row["confirmed"],
                        row["published"],
                    ):
                        event("published" if published else "youtube_sync", row["id"])
    except Exception:  # noqa: BLE001
        with closing(database()) as db:
            db.executemany(
                "UPDATE jobs SET retry_sync=? WHERE id=? AND checked=?",
                [(time.time() + 300, r["id"], stamp) for r in batch],
            )
        event("sync_failed", level="warning")


def public_origin(value):
    """Normaliza PUBLIC_URL. HTTP só é aceito em loopback."""
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        return None
    host = url.hostname
    if (
        not host
        or url.username
        or url.password
        or url.query
        or url.fragment
        or url.path not in ("", "/")
        or not (
            url.scheme == "https"
            or url.scheme == "http"
            and host in ("127.0.0.1", "localhost")
        )
    ):
        return None
    if port not in (None, 443 if url.scheme == "https" else 80):
        host = f"{host}:{port}"
    return f"{url.scheme}://{host}"


def admin_config():
    # Configuração incompleta desativa só o login. A API Bearer continua ativa.
    origin = public_origin(os.getenv("PUBLIC_URL", "").strip())
    emails = frozenset(
        email.strip().lower()
        for email in os.getenv("ADMIN_EMAILS", "").split(",")
        if email.strip()
    )
    return {
        "origin": origin or ORIGIN,
        "emails": emails,
        "ready": bool(origin and emails and google.web_client()),
    }


def atomic_write(path, text):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        out.write(text)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, path)


@app.middleware("http")
async def local_admin(request, call_next):
    path = request.url.path
    if path in ("/upload", "/health", "/channels") or path.startswith("/jobs/"):
        return await call_next(request)
    origin = request.app.state.auth["origin"]
    scheme, host = origin.split("://")
    if scheme == "https":
        trusted = request.headers.getlist("x-forwarded-proto") == ["https"]
    else:
        trusted = (
            request.client
            and (DOCKER or request.client.host in ("127.0.0.1", "::1"))
            and not any(
                name in request.headers
                for name in (
                    "cf-connecting-ip",
                    "cf-ray",
                    "x-forwarded-for",
                    "forwarded",
                    "x-forwarded-host",
                    "x-forwarded-proto",
                )
            )
        )
    if request.headers.get("host") != host or not trusted:
        return JSONResponse({}, 404)
    if request.method != "GET" and request.headers.getlist("origin") != [origin]:
        return JSONResponse({}, 403)
    response = await call_next(request)
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "Referrer-Policy": "same-origin" if path == "/" else "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; img-src 'self' https://i.ytimg.com https://i9.ytimg.com https://*.googleusercontent.com; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self' https://accounts.google.com",
        }
    )
    return response


def session(request: Request):
    key = request.cookies.get("scheduler")
    current = app.state.sessions.get(key)
    if (
        not current
        or current["expires"] <= time.time()
        or current["email"] not in app.state.auth["emails"]
    ):
        raise HTTPException(401, "Sessão expirada")
    return current


async def form_data(request):
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 65536:
            raise HTTPException(413)
    try:
        if request.headers.get("content-type", "").split(";")[0] == "application/json":
            result = json.loads(body)
        else:
            result = {k: v[-1] for k, v in parse_qs(body.decode()).items()}
        if isinstance(result, dict):
            return result
    except (ValueError, RecursionError):
        pass
    raise HTTPException(422, "Dados inválidos")


async def checked(request: Request):
    current = session(request)
    data = await form_data(request)
    csrf = request.headers.get("x-csrf-token") or data.pop("csrf", None)
    if csrf != current["csrf"]:
        raise HTTPException(403, "CSRF inválido")
    return data


def bind_admin(identity):
    """O primeiro login fixa o sub do e-mail; outro sub é recusado depois."""
    with closing(database()) as db:
        db.execute(
            "INSERT OR IGNORE INTO admins VALUES (?,?,?)",
            (identity["email"], identity["sub"], now()),
        )
        row = db.execute(
            "SELECT sub FROM admins WHERE email=?", (identity["email"],)
        ).fetchone()
    return row["sub"] == identity["sub"]


def same_state(request, pending):
    return (
        bool(pending)
        and pending["expires"] > time.time()
        and secrets.compare_digest(
            request.query_params.get("state", "").encode(), pending["state"].encode()
        )
    )


@app.post("/auth/google/login")
async def login(request: Request):
    auth = app.state.auth
    if not auth["ready"]:
        return RedirectResponse("/?login=config", 303)
    t = time.time()
    logins = app.state.logins
    logins.pop(request.cookies.get("scheduler_login"), None)
    for key, item in list(logins.items()):
        if item["expires"] <= t:
            logins.pop(key, None)
    # Rota sem autenticação: limitar a memória usada por tentativas abandonadas.
    while len(logins) >= 500:
        logins.pop(next(iter(logins)), None)
    flow, url, state, nonce = google.begin_login(auth["origin"] + google.LOGIN_PATH)
    key = secrets.token_urlsafe(32)
    logins[key] = {"flow": flow, "state": state, "nonce": nonce, "expires": t + 600}
    response = RedirectResponse(url, 303)
    response.set_cookie(
        "scheduler_login",
        key,
        httponly=True,
        samesite="lax",
        secure=True,
        max_age=600,
    )
    return response


def sign_in(request):
    pending = app.state.logins.pop(request.cookies.get("scheduler_login"), None)
    if not same_state(request, pending):
        return "expired", None
    code = request.query_params.get("code")
    if "error" in request.query_params or not code:
        return "denied", None
    try:
        identity = google.finish_login(pending["flow"], code, pending["nonce"])
    except Exception:  # noqa: BLE001 - não expor respostas OAuth nem o ID Token
        return "failed", None
    if identity["email"] not in app.state.auth["emails"] or not bind_admin(identity):
        return "unauthorized", None
    return None, identity


@app.get(google.LOGIN_PATH)
def login_callback(request: Request):
    error, identity = sign_in(request)
    if error:
        event("login_failed", level="warning")
        response = RedirectResponse("/?login=" + error, 303)
    else:
        t = time.time()
        sessions = app.state.sessions
        for k, current in list(sessions.items()):
            if current["expires"] <= t or k == request.cookies.get("scheduler"):
                sessions.pop(k, None)
        sid = secrets.token_urlsafe(32)
        sessions[sid] = {
            **identity,
            "expires": t + 28800,
            "csrf": secrets.token_urlsafe(32),
        }
        response = RedirectResponse("/", 303)
        response.set_cookie(
            "scheduler",
            sid,
            httponly=True,
            samesite="lax",
            secure=True,
            max_age=28800,
        )
        event("login")
    response.delete_cookie("scheduler_login", secure=True, httponly=True)
    return response


@app.post("/admin/logout")
def logout(request: Request, data: Annotated[dict, Depends(checked)]):
    app.state.sessions.pop(request.cookies["scheduler"], None)
    response = JSONResponse({})
    response.delete_cookie("scheduler", secure=True, httponly=True)
    return response


@app.get("/static/{name}")
def assets(name: str, request: Request):
    if name == "app.js":
        session(request)
    if name not in ("style.css", "app.js"):
        raise HTTPException(404)
    return FileResponse(BASE / "static" / name)


@app.get("/")
def index(request: Request):
    page = BASE / "static/index.html"
    try:
        session(request)
    except HTTPException:
        reason = request.query_params.get("login")
        if not app.state.auth["ready"]:
            reason = "config"
        html = page.read_text().split("<!-- painel -->", 1)[0]
        return HTMLResponse(
            html.replace('id="login" hidden', 'id="login"').replace(
                'role="alert"></p>',
                f'role="alert">{LOGIN_MESSAGES.get(reason, "")}</p>',
            )
            + "</body></html>"
        )
    return FileResponse(page)


@app.get(google.INTEGRATION_PATH)
def oauth_callback(request: Request):
    current = session(request)
    pending = current.pop("oauth", None)
    if not same_state(request, pending):
        raise HTTPException(403, "Fluxo OAuth inválido")
    alias = pending["alias"]
    try:
        info = google.finish_oauth(
            pending["flow"], request.query_params["code"], alias, pending["expected"]
        )
        with settings_lock:
            if (
                alias
                and google.channels().get(alias, pending["expected"])
                != pending["expected"]
            ):
                raise ValueError
            target = (
                google.TOKENS / "channels" / f"{alias}.json"
                if alias
                else google.TOKENS / "drive.json"
            )
            atomic_write(target, json.dumps(info))
            app.state.integrations.pop(alias, None)
        event("oauth_ok")
        result = "ok"
    except Exception:  # noqa: BLE001
        event("oauth_failed", level="error")
        result = "failed"
    return RedirectResponse(
        "/?oauth=" + result + ("#channels" if alias else "#settings"), 303
    )


@app.post("/admin/oauth")
def oauth(request: Request, data: Annotated[dict, Depends(checked)]):
    alias = data.get("alias")
    if alias is not None and (not isinstance(alias, str) or not alias):
        raise HTTPException(422, "Alias inválido")
    expected = data.get("channel_id")
    if alias is not None and (
        not isinstance(alias, str)
        or not google.ALIAS.fullmatch(alias)
        or not isinstance(expected, str)
        or not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", expected)
        or google.channels().get(alias, expected) != expected
    ):
        raise HTTPException(422, "Confira o alias e o ID do canal")
    if (
        alias in google.channels()
        or (not alias and (google.TOKENS / "drive.json").exists())
    ) and data.get("confirm") != "yes":
        raise HTTPException(409, "Confirme a reautorização")
    try:
        flow, url, state = google.begin_oauth(
            alias,
            data.get("edit") == "yes",
            app.state.auth["origin"] + google.INTEGRATION_PATH,
        )
    except Exception:  # noqa: BLE001
        raise HTTPException(422, "Configure o cliente OAuth") from None
    session(request)["oauth"] = {
        "flow": flow,
        "state": state,
        "alias": alias,
        "expected": expected,
        "expires": time.time() + 600,
    }
    return RedirectResponse(url, 303)


@app.get("/admin/state")
def dashboard(request: Request, current: Annotated[dict, Depends(session)]):
    with closing(database()) as db:
        jobs = []
        for row in db.execute("SELECT * FROM jobs ORDER BY created_at DESC"):
            job = {
                k: row[k]
                for k in (
                    *PUBLIC.split(", "),
                    "confirmed",
                    "published",
                    "visibility",
                    "thumbnail",
                    "checked",
                    "next_check",
                )
            }
            job["data"] = json.loads(row["payload"])
            job["progress"] = (
                progress.get(row["id"])
                if row["state"] in ("uploading", "downloading")
                else None
            )
            jobs.append(job)
        events = [
            dict(r)
            for r in db.execute("SELECT * FROM events ORDER BY seq DESC LIMIT 500")
        ]
        prefs = {
            "timezone": "America/Sao_Paulo",
            "channel": "",
            "category_id": "22",
            "privacy": "private",
        }
        prefs.update(dict(db.execute("SELECT name,value FROM settings")))
    integrations = app.state.integrations
    channels = [
        {"alias": k, "id": v, **integrations.get(k, {})}
        for k, v in google.channels().items()
    ]
    return {
        "csrf": current["csrf"],
        "user": {k: current[k] for k in ("name", "email", "picture")},
        "callbacks": [
            app.state.auth["origin"] + path
            for path in (google.LOGIN_PATH, google.INTEGRATION_PATH)
        ],
        "worker": app.state.worker.is_alive(),
        "jobs": jobs,
        "events": events,
        "channels": channels,
        "prefs": prefs,
        "drive": {
            "registered": (google.TOKENS / "drive.json").exists(),
            **integrations.get(None, {}),
        },
        "limits": {
            "timeout": PROCESSING_TIMEOUT,
            "video": google.MAX_VIDEO,
            "reserve": google.RESERVE,
            "free": shutil.disk_usage(DATA).free,
        },
    }


@app.get("/admin/jobs/{job_id}/events", dependencies=[Depends(session)])
def timeline(job_id: str):
    with closing(database()) as db:
        return [
            dict(r)
            for r in db.execute(
                "SELECT * FROM events WHERE job=? ORDER BY seq", (job_id,)
            )
        ]


@app.post("/admin/integration")
def integration(data: Annotated[dict, Depends(checked)]):
    alias = data.get("alias") or None
    if alias is not None and (
        not isinstance(alias, str) or alias not in google.channels()
    ):
        raise HTTPException(404)
    cached = app.state.integrations.get(alias)
    if cached and cached["time"] > time.time() - 60:
        return cached
    try:
        status = {**google.auth_status(alias), "ok": True}
    except Exception:  # noqa: BLE001
        status = {"ok": False}
    status["time"] = time.time()
    app.state.integrations[alias] = status
    event(
        "integration_ok" if status["ok"] else "integration_failed",
        level="info" if status["ok"] else "warning",
    )
    return status


@app.post("/admin/settings")
def preferences(data: Annotated[dict, Depends(checked)]):
    if (
        set(data) != {"channel", "timezone", "privacy", "category_id"}
        or not all(isinstance(v, str) for v in data.values())
        or data["timezone"] not in available_timezones()
        or data["privacy"] not in ("private", "unlisted")
        or not re.fullmatch("[0-9]{1,6}", data["category_id"])
        or data["channel"]
        and data["channel"] not in google.channels()
    ):
        raise HTTPException(422, "Preferências inválidas")
    with closing(database()) as db:
        db.execute("BEGIN IMMEDIATE")
        db.executemany("INSERT OR REPLACE INTO settings VALUES (?,?)", data.items())
        db.commit()
    event("settings_saved")
    return {}


@app.post("/admin/rotate")
def rotate(data: Annotated[dict, Depends(checked)]):
    if data.get("confirm") is not True:
        raise HTTPException(409, "Confirme a rotação")
    with settings_lock:
        token = secrets.token_hex(32)
        text = ENV_FILE.read_text() if ENV_FILE.exists() else ""
        lines = [
            line
            for line in text.splitlines()
            if not re.match(r"^\s*API_TOKEN\s*=", line)
        ]
        atomic_write(ENV_FILE, "\n".join([*lines, "API_TOKEN=" + token, ""]))
        app.state.token = token
    event("token_rotated", level="warning")
    return {}


@app.post("/admin/jobs", status_code=202)
def manual(data: Annotated[dict, Depends(checked)]):
    confirmed = data.pop("confirm", False)
    try:
        validate(data)
        payload = json.dumps(data, sort_keys=True, ensure_ascii=False)
        payload.encode()
    except (ValueError, OverflowError):
        raise HTTPException(422, "Dados inválidos") from None
    if (data["privacy"] == "public" or data["publish_at"]) and confirmed is not True:
        raise HTTPException(409, "Confirme a publicação")
    return enqueue(data, payload)


@app.post("/admin/jobs/{job_id}/{action}")
def action_job(job_id: str, action: str, data: Annotated[dict, Depends(checked)]):
    if data.get("confirm") is not True:
        raise HTTPException(409, "Confirmação obrigatória")
    with closing(database()) as db:
        if action == "cancel":
            result = db.execute(
                """UPDATE jobs SET state='cancelled',updated_at=?
                WHERE id=? AND state IN ('queued','downloading') AND video_id IS NULL""",
                (now(), job_id),
            )
        elif action == "retry":
            result = db.execute(
                """UPDATE jobs SET state=CASE WHEN video_id IS NULL THEN 'queued' ELSE 'processing' END,
                 deadline=CASE WHEN video_id IS NOT NULL THEN ? END, delay=NULL,next_check=0,error=NULL,updated_at=?
                 WHERE id=? AND state='failed' AND ((video_id IS NULL AND error IN ('channel','download','upload_refused'))
                 OR (video_id IS NOT NULL AND error IN ('processing_timeout','verification','channel','thumbnail','cleanup')))""",
                (time.time() + PROCESSING_TIMEOUT, now(), job_id),
            )
        elif action == "schedule":
            with schedule_lock:
                row = db.execute(
                    "SELECT * FROM jobs WHERE id=? AND state='done' AND confirmed IS NOT NULL",
                    (job_id,),
                ).fetchone()
                if not row:
                    raise HTTPException(409, "Sem agendamento confirmado")
                alias = json.loads(row["payload"])["channel"]
                if not google.can_edit(alias):
                    raise HTTPException(
                        409, "Reautorize o canal com permissão de edição"
                    )
                try:
                    when = datetime.fromisoformat(data["publish_at"])
                    if not when.tzinfo or when <= datetime.now(UTC):
                        raise ValueError
                    when = when.astimezone(UTC).isoformat()
                except (KeyError, ValueError, TypeError, OverflowError):
                    raise HTTPException(422, "Horário inválido") from None
                try:
                    client = google.youtube(alias, row["channel_id"])
                    google.reschedule(client, row["video_id"], row["confirmed"], when)
                except Exception:  # noqa: BLE001
                    db.execute("UPDATE jobs SET checked=NULL WHERE id=?", (job_id,))
                    event("schedule_failed", job_id, "warning")
                    raise HTTPException(
                        409, "Alteração não confirmada. Confira o Studio."
                    ) from None
                result = db.execute(
                    "UPDATE jobs SET confirmed=?,checked=?,updated_at=? WHERE id=?",
                    (when, now(), now(), job_id),
                )
                event("rescheduled", job_id)
        else:
            raise HTTPException(404)
        if not result.rowcount:
            raise HTTPException(409, "A operação não é segura no estado atual")
    return {}
