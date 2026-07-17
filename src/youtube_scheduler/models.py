from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone


STATUSES = ("pendente", "enviando", "agendado", "erro")

AI_ANALYSIS_STATUSES = ("nao_analisado", "analisando", "concluido", "erro", "desatualizado")

ANALYSIS_PROGRESS_STAGES = (
    "validando_arquivo",
    "enviando_arquivo",
    "processando_arquivo",
    "analisando_conteudo",
    "validando_resposta",
    "concluido",
)

YOUTUBE_TITLE_MAX = 100
YOUTUBE_DESCRIPTION_MAX = 5000
YOUTUBE_MAX_TAGS = 500
YOUTUBE_TAG_MAX_LENGTH = 30


@dataclass
class MetadataGenerationContext:
    channel_name: str = ""
    channel_description: str = ""
    target_audience: str = ""
    content_type: str = ""
    language: str = "pt-BR"
    tone: str = "direto, claro e natural"
    title_count: int = 5
    include_hashtags: bool = True
    additional_instructions: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> MetadataGenerationContext:
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in known}
        return cls(**filtered)


@dataclass
class GeneratedVideoMetadata:
    titles: list[str] = field(default_factory=list)
    description: str = ""
    tags: list[str] = field(default_factory=list)
    hashtags: list[str] = field(default_factory=list)
    summary: str = ""
    visual_summary: str = ""
    audio_summary: str = ""
    keywords: list[str] = field(default_factory=list)
    category_id: str = ""
    made_for_kids: bool = False
    confidence: float = 0.0
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> GeneratedVideoMetadata:
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in known}
        return cls(**filtered)

    def validate(self) -> list[str]:
        errors: list[str] = []

        self.titles = [t.strip() for t in self.titles if t.strip()]
        self.titles = list(dict.fromkeys(self.titles))

        if len(self.titles) < 3:
            errors.append(f"Poucos títulos gerados ({len(self.titles)}). Mínimo: 3.")
        if len(self.titles) > 10:
            self.titles = self.titles[:10]

        for i, title in enumerate(self.titles):
            if len(title) > YOUTUBE_TITLE_MAX:
                errors.append(
                    f"Título {i + 1} excede {YOUTUBE_TITLE_MAX} caracteres ({len(title)})."
                )

        if not self.description:
            errors.append("Descrição vazia.")
        elif len(self.description) > YOUTUBE_DESCRIPTION_MAX:
            errors.append(
                f"Descrição excede {YOUTUBE_DESCRIPTION_MAX} caracteres "
                f"({len(self.description)})."
            )

        self.tags = [t.strip() for t in self.tags if t.strip()]
        self.hashtags = [h.strip() for h in self.hashtags if h.strip()]
        self.keywords = [k.strip() for k in self.keywords if k.strip()]

        if len(self.tags) > YOUTUBE_MAX_TAGS:
            self.tags = self.tags[:YOUTUBE_MAX_TAGS]

        self.tags = [t for t in self.tags if len(t) <= YOUTUBE_TAG_MAX_LENGTH]

        self.warnings = [w.strip() for w in self.warnings if w.strip()]

        if not (0.0 <= self.confidence <= 1.0):
            self.confidence = max(0.0, min(1.0, self.confidence))
            errors.append("Confiança fora do intervalo 0-1, corrigido.")

        if self.category_id is not None and not isinstance(self.category_id, str):
            self.category_id = str(self.category_id)

        return errors


@dataclass
class AIAnalysisResult:
    status: str = "nao_analisado"
    model: str = ""
    generated_at: str = ""
    file_fingerprint: str = ""
    titles: list[str] = field(default_factory=list)
    description: str = ""
    tags: list[str] = field(default_factory=list)
    hashtags: list[str] = field(default_factory=list)
    summary: str = ""
    visual_summary: str = ""
    audio_summary: str = ""
    keywords: list[str] = field(default_factory=list)
    category_id: str = ""
    made_for_kids: bool = False
    confidence: float = 0.0
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> AIAnalysisResult:
        if not data:
            return cls()
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in known}
        return cls(**filtered)

    def to_metadata(self) -> GeneratedVideoMetadata:
        return GeneratedVideoMetadata(
            titles=list(self.titles),
            description=self.description,
            tags=list(self.tags),
            hashtags=list(self.hashtags),
            summary=self.summary,
            visual_summary=self.visual_summary,
            audio_summary=self.audio_summary,
            keywords=list(self.keywords),
            category_id=self.category_id,
            made_for_kids=self.made_for_kids,
            confidence=self.confidence,
            warnings=list(self.warnings),
        )

    def update_from_metadata(
        self, metadata: GeneratedVideoMetadata, model: str = ""
    ) -> None:
        self.titles = list(metadata.titles)
        self.description = metadata.description
        self.tags = list(metadata.tags)
        self.hashtags = list(metadata.hashtags)
        self.summary = metadata.summary
        self.visual_summary = metadata.visual_summary
        self.audio_summary = metadata.audio_summary
        self.keywords = list(metadata.keywords)
        self.category_id = metadata.category_id
        self.made_for_kids = metadata.made_for_kids
        self.confidence = metadata.confidence
        self.warnings = list(metadata.warnings)
        self.status = "concluido"
        self.generated_at = datetime.now(timezone.utc).isoformat()
        if model:
            self.model = model


@dataclass
class PartialGeneratedMetadata:
    titles: list[str] | None = None
    description: str | None = None
    tags: list[str] | None = None
    hashtags: list[str] | None = None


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
    ai_analysis: AIAnalysisResult = field(default_factory=AIAnalysisResult)
    ai_analysis_error: str = ""
    ai_analysis_attempts: int = 0
    ai_analysis_updated_at: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        d["ai_analysis"] = self.ai_analysis.to_dict()
        return d

    @classmethod
    def from_dict(cls, data: dict) -> Video:
        known = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in known}
        if "ai_analysis" in filtered:
            if isinstance(filtered["ai_analysis"], dict):
                filtered["ai_analysis"] = AIAnalysisResult.from_dict(filtered["ai_analysis"])
            else:
                del filtered["ai_analysis"]
        return cls(**filtered)

    def touch(self) -> None:
        self.atualizado_em = datetime.now(timezone.utc).isoformat()
