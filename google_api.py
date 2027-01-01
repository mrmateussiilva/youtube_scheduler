"""OAuth local, download privado do Drive e publicação no YouTube."""

import argparse
import json
import logging
import os
import re
import secrets
import shutil
import time
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests
from google.auth.exceptions import TransportError
from google.auth.transport.requests import AuthorizedSession
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow, InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

for logger in (
    "googleapiclient",
    "google.auth",
    "google_auth_httplib2",
    "urllib3",
    "requests_oauthlib",
):
    logging.getLogger(logger).setLevel(logging.CRITICAL)

progress = ContextVar("progress", default=lambda value: None)
ROOT = Path(os.getenv("CREDENTIALS_DIR", "credentials"))
TOKENS = ROOT / "v2"
ALIAS = re.compile(r"[a-zA-Z0-9_-]{1,64}")
SCOPES = "https://www.googleapis.com/auth/"
DRIVE = [SCOPES + "drive.readonly"]
YOUTUBE = [SCOPES + "youtube.upload", SCOPES + "youtube.readonly"]
# Nomes completos: o Google devolve os escopos assim e o oauthlib exige igualdade.
IDENTITY = ["openid", SCOPES + "userinfo.email", SCOPES + "userinfo.profile"]
LOGIN_PATH = "/auth/google/callback"
INTEGRATION_PATH = "/oauth/google/callback"
MAX_VIDEO = int(os.getenv("MAX_VIDEO_BYTES", "4294967296"))
RESERVE = int(os.getenv("MIN_FREE_BYTES", "1073741824"))
if MAX_VIDEO <= 0 or RESERVE < 0:
    raise ValueError("Limites de disco inválidos")


TRANSIENT = {408, 429, 500, 502, 503, 504}


class UploadRefused(Exception):
    """O YouTube recusou abrir a sessão: nenhum byte foi enviado."""


def error_code(exc):
    """Resumo seguro para registro: sem mensagens, URLs ou tokens."""
    if not isinstance(exc, HttpError):
        return type(exc).__name__
    try:
        reason = json.loads(exc.content)["error"]["errors"][0]["reason"]
    except (ValueError, KeyError, IndexError, TypeError):
        reason = ""
    if not isinstance(reason, str) or not re.fullmatch(r"[A-Za-z0-9_.]{1,80}", reason):
        reason = "unknown"
    return f"youtube {exc.resp.status} {reason}"


def retry(call):
    for attempt in range(3):
        try:
            return call()
        except HttpError as exc:
            if exc.resp.status not in TRANSIENT or attempt == 2:
                raise
        except requests.HTTPError as exc:
            if exc.response.status_code not in TRANSIENT or attempt == 2:
                raise
        except (
            TransportError,
            requests.RequestException,
            ConnectionError,
            TimeoutError,
        ):
            if attempt == 2:
                raise
        time.sleep(2**attempt)


def channels():
    return {
        p.stem: json.loads(p.read_text())["channel_id"]
        for p in sorted((TOKENS / "channels").glob("*.json"))
        if ALIAS.fullmatch(p.stem)
    }


def identity(client):
    result = retry(client.channels().list(part="id", mine=True).execute)
    items = result["items"]
    if len(items) != 1 or result.get("nextPageToken"):
        raise ValueError("Selecione exatamente um canal")
    return items[0]["id"]


def youtube(channel, expected):
    if not ALIAS.fullmatch(channel):
        raise ValueError("Canal inválido")
    info = json.loads((TOKENS / "channels" / f"{channel}.json").read_text())
    creds = Credentials.from_authorized_user_info(
        info, YOUTUBE + ([EDIT] if EDIT in info.get("scopes", []) else [])
    )
    client = build("youtube", "v3", credentials=creds, cache_discovery=False)
    if info["channel_id"] != expected or identity(client) != expected:
        raise ValueError("Identidade divergente")
    return client


def download(file_id, path, thumbnail=False):
    limit = 2 * 1024**2 if thumbnail else MAX_VIDEO
    creds = Credentials.from_authorized_user_file(str(TOKENS / "drive.json"), DRIVE)
    url = f"https://www.googleapis.com/drive/v3/files/{file_id}"
    with AuthorizedSession(creds) as session:
        path.unlink(missing_ok=True)
        response = session.get(
            url,
            params={"fields": "size,mimeType", "supportsAllDrives": "true"},
            timeout=30,
        )
        response.raise_for_status()
        meta = response.json()
        mime = meta["mimeType"]
        if thumbnail and mime not in ("image/jpeg", "image/png"):
            raise ValueError("Thumbnail inválida")
        if not thumbnail and not mime.startswith("video/"):
            raise ValueError("Vídeo inválido")
        size = int(meta["size"])
        if (
            not 0 < size <= limit
            or shutil.disk_usage(path.parent).free < size + RESERVE
        ):
            raise ValueError("Limite de disco ou tamanho excedido")
        with session.get(
            url,
            params={"alt": "media", "supportsAllDrives": "true"},
            stream=True,
            timeout=60,
        ) as stream:
            stream.raise_for_status()
            with path.open("wb") as out:
                for chunk in stream.iter_content(1024**2):
                    if out.tell() + len(chunk) > size or shutil.disk_usage(
                        path.parent
                    ).free < RESERVE + len(chunk):
                        raise ValueError("Limite excedido")
                    out.write(chunk)
                    progress.get()(int(out.tell() * 100 / size))
                if out.tell() != size:
                    raise ConnectionError("Download incompleto")
        return mime


def upload(client, data, path, mime):
    status = {
        "privacyStatus": data["privacy"],
        "selfDeclaredMadeForKids": data["made_for_kids"],
        "containsSyntheticMedia": data["contains_synthetic_media"],
    }
    if when := data["publish_at"]:
        status["publishAt"] = when
    snippet = {key: data[key] for key in ("title", "description", "tags")}
    snippet["categoryId"] = data["category_id"]
    media = MediaFileUpload(
        str(path), mimetype=mime, chunksize=8 * 1024**2, resumable=True
    )
    request = client.videos().insert(
        part="snippet,status",
        body={"snippet": snippet, "status": status},
        media_body=media,
    )

    def send_chunk():
        if when and datetime.fromisoformat(when) <= datetime.now(UTC):
            raise ValueError("Agendamento vencido")
        return request.next_chunk(num_retries=0)

    # Reusar a mesma sessão permite ao SDK consultar o progresso após falha.
    while True:
        try:
            chunk, result = retry(send_chunk)
        except HttpError as exc:
            status = exc.resp.status
            if request.resumable_uri is None and 400 <= status < 500:
                if status not in TRANSIENT:
                    raise UploadRefused(error_code(exc)) from None
            raise
        if chunk:
            progress.get()(int(chunk.progress() * 100))
        if result is not None:
            return result["id"]


def verify(client, video_id, data):
    request = client.videos().list(part="status,processingDetails", id=video_id)
    items = retry(request.execute)["items"]
    if not items:
        return "processing"
    item = items[0]
    status = item["status"]
    upload_status = status.get("uploadStatus")
    processing = item.get("processingDetails", {}).get("processingStatus")
    if upload_status in ("failed", "rejected", "deleted"):
        return f"upload_{upload_status}"
    if processing in ("failed", "terminated"):
        return f"processing_{processing}"
    if upload_status != "processed" or processing != "succeeded":
        return "processing"
    if status["privacyStatus"] != data["privacy"]:
        return "verification"
    when = data["publish_at"]
    actual = status.get("publishAt")
    if bool(actual) != bool(when) or (
        when and datetime.fromisoformat(actual) != datetime.fromisoformat(when)
    ):
        return "verification"
    return "done"


def thumbnail(client, video_id, path, mime):
    media = MediaFileUpload(str(path), mimetype=mime)
    result = retry(client.thumbnails().set(videoId=video_id, media_body=media).execute)
    if not any(
        size.get("url") for item in result.get("items", []) for size in item.values()
    ):
        raise ValueError("Thumbnail sem confirmação")


def authorize():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(required=True)
    commands.add_parser("drive")
    channel = commands.add_parser("channel")
    channel.add_argument("alias")
    channel.add_argument("channel_id")
    args = parser.parse_args()
    alias = getattr(args, "alias", None)
    if alias is not None and not ALIAS.fullmatch(alias):
        parser.error("Alias inválido")
    target = TOKENS / "channels" / f"{alias}.json" if alias else TOKENS / "drive.json"
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if target.exists():
        parser.error("Credencial já existe")
    flow = InstalledAppFlow.from_client_secrets_file(
        str(ROOT / "client_secret.json"), YOUTUBE if alias else DRIVE
    )
    creds = flow.run_local_server(
        port=0,
        access_type="offline",
        prompt="consent",
        authorization_prompt_message=None,
    )
    if not creds.refresh_token:
        raise ValueError("Sem refresh token")
    info = json.loads(creds.to_json())
    if alias:
        client = build("youtube", "v3", credentials=creds, cache_discovery=False)
        if identity(client) != args.channel_id:
            parser.error("Canal diferente do esperado")
        info["channel_id"] = args.channel_id
    # Publicar arquivo completo com modo 0600, sem substituir tokens existentes.
    with NamedTemporaryFile(mode="w", dir=target.parent) as temp:
        json.dump(info, temp)
        temp.flush()
        os.link(temp.name, target)
    print("Autorização salva.")


EDIT = SCOPES + "youtube.force-ssl"


def web_client():
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    if not client_id.endswith(".apps.googleusercontent.com") or not client_secret:
        return None
    return {"client_id": client_id, "client_secret": client_secret}


def web_flow(scopes, redirect_uri):
    client = web_client()
    if not client:
        raise ValueError("Cliente OAuth não configurado")
    config = {
        **client,
        "auth_uri": "https://accounts.google.com/o/oauth2/v2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
    return Flow.from_client_config(
        {"web": config},
        scopes,
        redirect_uri=redirect_uri,
        autogenerate_code_verifier=True,
    )


def begin_login(redirect_uri):
    flow = web_flow(IDENTITY, redirect_uri)
    nonce = secrets.token_urlsafe(32)
    # O login só precisa de identidade: sem refresh token.
    url, state = flow.authorization_url(
        access_type="online", prompt="select_account", nonce=nonce
    )
    return flow, url, state, nonce


def finish_login(flow, code, nonce):
    """Troca o código e devolve a identidade de um ID Token validado."""
    flow.fetch_token(code=code, timeout=30)
    client_id = flow.client_config["client_id"]
    # Confere assinatura, emissor, audiência e expiração.
    claims = id_token.verify_oauth2_token(
        flow.oauth2session.token["id_token"],
        GoogleRequest(),
        client_id,
        clock_skew_in_seconds=10,
    )
    subject, email = claims.get("sub"), claims.get("email")
    if (
        not secrets.compare_digest(
            str(claims.get("nonce", "")).encode(), nonce.encode()
        )
        or claims.get("azp", client_id) != client_id
        or claims.get("email_verified") is not True
        or not isinstance(subject, str)
        or not subject
        or not isinstance(email, str)
        or not email
    ):
        raise ValueError("Identidade não confirmada")
    return {
        "sub": subject,
        "email": email.lower(),
        "name": str(claims.get("name") or email),
        "picture": str(claims.get("picture") or ""),
    }


def begin_oauth(alias, edit, redirect_uri):
    # Cada fluxo pede só os próprios escopos. Sem include_granted_scopes, o token
    # do Drive não acumula permissões do YouTube nem da identidade do administrador.
    scopes = YOUTUBE + ([EDIT] if edit else []) if alias else DRIVE
    flow = web_flow(scopes, redirect_uri)
    url, state = flow.authorization_url(
        access_type="offline", prompt="consent select_account"
    )
    return flow, url, state


def finish_oauth(flow, code, alias, expected):
    flow.fetch_token(code=code, timeout=30)
    creds = flow.credentials
    if not creds.refresh_token:
        raise ValueError
    info = json.loads(creds.to_json())
    if alias:
        client = build("youtube", "v3", credentials=creds, cache_discovery=False)
        if identity(client) != expected:
            raise ValueError
        info["channel_id"] = expected
    else:
        with AuthorizedSession(creds) as session:
            session.get(
                "https://www.googleapis.com/drive/v3/about?fields=user", timeout=20
            ).raise_for_status()
    return info


def auth_status(alias=None):
    if not alias:
        creds = Credentials.from_authorized_user_file(str(TOKENS / "drive.json"), DRIVE)
        with AuthorizedSession(creds) as session:
            session.get(
                "https://www.googleapis.com/drive/v3/about?fields=user", timeout=20
            ).raise_for_status()
        return {}
    expected = channels()[alias]
    client = youtube(alias, expected)
    item = client.channels().list(part="snippet", mine=True).execute()["items"][0]
    if item["id"] != expected:
        raise ValueError
    return {"name": item["snippet"]["title"], "edit": can_edit(alias)}


def can_edit(alias):
    return EDIT in json.loads((TOKENS / "channels" / f"{alias}.json").read_text()).get(
        "scopes", []
    )


def observations(client, ids):
    response = (
        client.videos()
        .list(
            part="status,snippet",
            id=",".join(ids),
            fields="items(id,status(privacyStatus,publishAt,uploadStatus),snippet(channelId,publishedAt,thumbnails(default(url))))",
        )
        .execute()
    )
    return {item["id"]: item for item in response["items"]}


def reschedule(client, video_id, previous, when):
    videos = client.videos()
    current = videos.list(part="status", id=video_id).execute()["items"][0]["status"]
    if (
        current["privacyStatus"] != "private"
        or not previous
        or datetime.fromisoformat(current["publishAt"])
        != datetime.fromisoformat(previous)
        or min(datetime.fromisoformat(previous), datetime.fromisoformat(when))
        <= datetime.now(UTC)
    ):
        raise ValueError
    status = {
        k: current[k]
        for k in (
            "license",
            "embeddable",
            "publicStatsViewable",
            "selfDeclaredMadeForKids",
            "containsSyntheticMedia",
        )
        if k in current
    }
    status.update(privacyStatus="private", publishAt=when)
    videos.update(part="status", body={"id": video_id, "status": status}).execute()
    actual = videos.list(part="status", id=video_id).execute()["items"][0]["status"]
    if actual["privacyStatus"] != "private" or datetime.fromisoformat(
        actual["publishAt"]
    ) != datetime.fromisoformat(when):
        raise ValueError


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    try:
        authorize()
    except Exception:  # noqa: BLE001 - ocultar respostas OAuth
        raise SystemExit(
            "Falha na autorização. Confira o cliente OAuth e as permissões."
        ) from None
