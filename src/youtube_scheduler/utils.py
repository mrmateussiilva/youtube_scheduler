from __future__ import annotations

import re
from pathlib import Path


def generate_title_from_filename(filename: str) -> str:
    stem = Path(filename).stem
    title = re.sub(r"[-_]+", " ", stem)
    title = re.sub(r"\s+", " ", title).strip()
    return title.title() if title else filename


def parse_boolean(value: str | bool | int) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "1", "sim", "yes"}
