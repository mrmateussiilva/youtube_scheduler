from __future__ import annotations

import json
import tempfile
from pathlib import Path

from youtube_scheduler.models import MetadataGenerationContext, Video

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
VIDEOS_FILE = DATA_DIR / "videos.json"
AI_SETTINGS_FILE = DATA_DIR / "ai_settings.json"


def _ensure_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def _load_raw() -> list[dict]:
    _ensure_dir()
    if not VIDEOS_FILE.exists():
        return []
    try:
        with open(VIDEOS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def _write_raw(items: list[dict]) -> None:
    _ensure_dir()
    fd, tmp = tempfile.mkstemp(
        dir=DATA_DIR, suffix=".tmp", prefix="videos_"
    )
    try:
        with open(fd, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
        Path(tmp).replace(VIDEOS_FILE)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _write_json(path: Path, data: dict) -> None:
    _ensure_dir()
    fd, tmp = tempfile.mkstemp(
        dir=DATA_DIR, suffix=".tmp", prefix="settings_"
    )
    try:
        with open(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        Path(tmp).replace(path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _load_json(path: Path) -> dict:
    _ensure_dir()
    if not path.exists():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def list_videos() -> list[Video]:
    return [Video.from_dict(d) for d in _load_raw()]


def get_video(video_id: str) -> Video | None:
    for v in list_videos():
        if v.id == video_id:
            return v
    return None


def create_video(video: Video) -> Video:
    items = _load_raw()
    items.append(video.to_dict())
    _write_raw(items)
    return video


def update_video(video_id: str, changes: dict) -> Video | None:
    items = _load_raw()
    for i, item in enumerate(items):
        if item.get("id") == video_id:
            item.update(changes)
            item["atualizado_em"] = Video.from_dict(item).atualizado_em
            _write_raw(items)
            return Video.from_dict(item)
    return None


def delete_video(video_id: str) -> bool:
    items = _load_raw()
    new_items = [it for it in items if it.get("id") != video_id]
    if len(new_items) == len(items):
        return False
    _write_raw(new_items)
    return True


def save_videos(videos: list[Video]) -> None:
    _write_raw([v.to_dict() for v in videos])


def load_ai_settings() -> MetadataGenerationContext:
    raw = _load_json(AI_SETTINGS_FILE)
    return MetadataGenerationContext.from_dict(raw)


def save_ai_settings(settings: MetadataGenerationContext) -> None:
    _write_json(AI_SETTINGS_FILE, settings.to_dict())
