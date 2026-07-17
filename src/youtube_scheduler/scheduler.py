from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from youtube_scheduler.models import Video


class UploadError(Exception):
    pass


class VideoFileNotFoundError(UploadError):
    pass


class VideoAlreadyScheduledError(UploadError):
    pass


def _convert_to_utc_iso(publicar_em: str) -> str:
    try:
        dt = datetime.fromisoformat(publicar_em)
    except ValueError as e:
        raise UploadError(
            f"Data inválida: {publicar_em!r}. "
            "Use formato ISO 8601 com timezone, ex: 2026-07-20T18:00:00-03:00"
        ) from e

    if dt.tzinfo is None:
        raise UploadError(
            f"A data {publicar_em!r} não possui fuso horário."
        )

    if dt <= datetime.now(timezone.utc):
        raise UploadError(
            f"A data de publicação está no passado: {publicar_em}"
        )

    return (
        dt.astimezone(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _validate_before_upload(video: Video) -> Path:
    if video.status == "agendado" and video.youtube_video_id:
        raise VideoAlreadyScheduledError(
            f"Vídeo já agendado no YouTube (ID: {video.youtube_video_id})."
        )

    path = Path(video.arquivo).expanduser().resolve()
    if not path.exists():
        raise VideoFileNotFoundError(
            f"Arquivo de vídeo não encontrado: {path}"
        )

    if not video.titulo.strip():
        raise UploadError("Título do vídeo não pode ser vazio.")

    if len(video.titulo) > 100:
        raise UploadError(
            f"Título excede 100 caracteres ({len(video.titulo)})."
        )

    if len(video.descricao) > 5000:
        raise UploadError(
            f"Descrição excede 5000 caracteres ({len(video.descricao)})."
        )

    return path


def upload_and_schedule_video(
    youtube,
    video: Video,
    progress_callback: Callable[[int], None] | None = None,
) -> str:
    video_path = _validate_before_upload(video)
    publish_at_utc = _convert_to_utc_iso(video.publicar_em)

    body = {
        "snippet": {
            "title": video.titulo.strip(),
            "description": video.descricao.strip(),
            "categoryId": video.categoria_id.strip() or "22",
        },
        "status": {
            "privacyStatus": "private",
            "publishAt": publish_at_utc,
            "selfDeclaredMadeForKids": video.feito_para_criancas,
        },
    }

    media = MediaFileUpload(
        str(video_path),
        chunksize=8 * 1024 * 1024,
        resumable=True,
    )

    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
    )

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status and progress_callback:
            progress_callback(int(status.progress() * 100))

    if progress_callback:
        progress_callback(100)

    return response["id"]
