from __future__ import annotations

import csv
import io
from pathlib import Path

from youtube_scheduler.models import Video

CSV_COLUMNS = [
    "arquivo",
    "titulo",
    "descricao",
    "publicar_em",
    "categoria_id",
    "feito_para_criancas",
]

REQUIRED_COLUMNS = {"arquivo", "titulo", "publicar_em"}


def export_videos_to_csv(videos: list[Video]) -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    for v in videos:
        writer.writerow(
            {
                "arquivo": v.arquivo,
                "titulo": v.titulo,
                "descricao": v.descricao,
                "publicar_em": v.publicar_em,
                "categoria_id": v.categoria_id,
                "feito_para_criancas": str(v.feito_para_criancas),
            }
        )
    return buf.getvalue().encode("utf-8")


def import_videos_from_csv(file_content: str | bytes) -> tuple[list[dict], list[str]]:
    if isinstance(file_content, bytes):
        text = file_content.decode("utf-8-sig")
    else:
        text = file_content

    reader = csv.DictReader(io.StringIO(text))
    errors: list[str] = []
    rows: list[dict] = []

    if reader.fieldnames is None:
        errors.append("CSV vazio ou sem cabeçalho.")
        return [], errors

    field_set = set(reader.fieldnames)
    missing = REQUIRED_COLUMNS - field_set
    if missing:
        errors.append(
            "Colunas obrigatórias ausentes: "
            + ", ".join(sorted(missing))
        )
        return [], errors

    for line_num, row in enumerate(reader, start=2):
        stripped = {k: (v.strip() if isinstance(v, str) else v) for k, v in row.items()}

        all_empty = all(
            stripped.get(c, "") == "" for c in REQUIRED_COLUMNS
        )
        if all_empty:
            continue

        row_errors: list[str] = []

        if not stripped.get("arquivo"):
            row_errors.append("arquivo vazio")
        if not stripped.get("titulo"):
            row_errors.append("titulo vazio")
        if not stripped.get("publicar_em"):
            row_errors.append("publicar_em vazio")

        if row_errors:
            errors.append(f"Linha {line_num}: {'; '.join(row_errors)}")
            continue

        raw_kids = stripped.get("feito_para_criancas", "false")
        stripped["feito_para_criancas"] = raw_kids.lower() in {
            "true", "1", "sim", "yes"
        }

        if "categoria_id" not in stripped or not stripped["categoria_id"]:
            stripped["categoria_id"] = "22"

        rows.append(stripped)

    return rows, errors
