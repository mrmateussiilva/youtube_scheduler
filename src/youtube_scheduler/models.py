from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone


STATUSES = ("pendente", "enviando", "agendado", "erro")


@dataclass
class Video:
    arquivo: str
    titulo: str
    descricao: str = ""
    publicar_em: str = ""
    categoria_id: str = "22"
    feito_para_criancas: bool = False
    status: str = "pendente"
    youtube_video_id: str = ""
    erro: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    criado_em: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    atualizado_em: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Video:
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in known}
        return cls(**filtered)

    def touch(self) -> None:
        self.atualizado_em = datetime.now(timezone.utc).isoformat()
