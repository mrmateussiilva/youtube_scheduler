from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from youtube_scheduler.ai_client import (
    GeminiClient,
    GeminiConfigurationError,
    GeminiResponseError,
    GeminiUploadError,
    GeminiProcessingError,
    VideoAnalysisTimeoutError,
)
from youtube_scheduler.models import (
    GeneratedVideoMetadata,
    MetadataGenerationContext,
    PartialGeneratedMetadata,
)

logger = logging.getLogger(__name__)

ANALYSIS_PROMPT_TEMPLATE = """\
Analise cuidadosamente o conteúdo visual e o áudio deste vídeo.

Você está gerando metadados para publicação no YouTube.

Contexto do canal:
- Nome: {channel_name}
- Descrição: {channel_description}
- Público-alvo: {target_audience}
- Tipo de conteúdo: {content_type}
- Idioma: {language}
- Tom: {tone}

Sua análise deve se basear apenas no conteúdo realmente identificado no vídeo.

Gere:
- {title_count} títulos diferentes;
- uma descrição completa para YouTube;
- tags relevantes;
- hashtags relevantes;
- resumo geral;
- resumo do conteúdo visual;
- resumo do conteúdo falado ou sonoro;
- principais palavras-chave;
- categoria sugerida do YouTube (use IDs numéricos padrão YouTube);
- indicação se o conteúdo foi feito para crianças;
- nível de confiança (entre 0 e 1);
- avisos sobre informações incertas.

Regras:
- não invente pessoas, produtos, assuntos ou promessas;
- não use clickbait falso;
- não afirme algo que não aparece no vídeo;
- não exagere no uso de emojis;
- não repita títulos quase idênticos;
- mantenha os títulos dentro do limite do YouTube (máximo 100 caracteres);
- escreva a descrição em linguagem natural;
- não inclua informações genéricas apenas para preencher espaço;
- informe incertezas em warnings;
- gere todo o conteúdo em {language}.

Instruções adicionais:
{additional_instructions}
"""

REGENERATE_PROMPT_TEMPLATE = """\
Você recebeu os dados de uma análise prévia de vídeo do YouTube.

Dados da análise anterior:
- Resumo: {summary}
- Resumo visual: {visual_summary}
- Resumo do áudio: {audio_summary}
- Palavras-chave: {keywords}
- Título atual: {current_title}
- Descrição atual: {current_description}

Gere novos metadados para os campos solicitados.

{field_instructions}

Regras:
- não invente informações que não estejam nos dados anteriores;
- mantenha o tom e o idioma originais;
- gere todo o conteúdo em {language}.

Campos a gerar: {fields}
"""


@dataclass
class AnalysisProgress:
    stage: str
    message: str


ProgressCallback = Callable[[str, str], None]


def compute_fingerprint(video_path: Path) -> str:
    import hashlib

    stat = video_path.stat()
    raw = f"{video_path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def is_analysis_current(
    video_path: Path,
    stored_fingerprint: str,
) -> bool:
    if not stored_fingerprint:
        return False
    return compute_fingerprint(video_path) == stored_fingerprint


def _build_prompt(context: MetadataGenerationContext) -> str:
    return ANALYSIS_PROMPT_TEMPLATE.format(
        channel_name=context.channel_name or "não informado",
        channel_description=context.channel_description or "não informado",
        target_audience=context.target_audience or "geral",
        content_type=context.content_type or "não especificado",
        language=context.language,
        tone=context.tone,
        title_count=context.title_count,
        additional_instructions=context.additional_instructions or "nenhuma",
    )


def _build_regenerate_prompt(
    existing: GeneratedVideoMetadata,
    context: MetadataGenerationContext,
    fields: set[str],
) -> str:
    field_instructions = []
    if "titles" in fields:
        field_instructions.append(
            "- Gere novos títulos diferentes dos anteriores."
        )
    if "description" in fields:
        field_instructions.append(
            "- Gere uma nova descrição para o vídeo."
        )
    if "tags" in fields or "hashtags" in fields:
        field_instructions.append(
            "- Gere novas tags e hashtags relevantes."
        )

    return REGENERATE_PROMPT_TEMPLATE.format(
        summary=existing.summary,
        visual_summary=existing.visual_summary,
        audio_summary=existing.audio_summary,
        keywords=", ".join(existing.keywords),
        current_title=existing.titles[0] if existing.titles else "nenhum",
        current_description=existing.description or "nenhuma",
        field_instructions="\n".join(field_instructions) if field_instructions else "Nenhum campo específico solicitado.",
        language=context.language,
        fields=", ".join(sorted(fields)),
    )


def analyze_video_metadata(
    video_path: Path,
    context: MetadataGenerationContext,
    progress_callback: ProgressCallback | None = None,
    force: bool = False,
    existing_fingerprint: str = "",
) -> tuple[GeneratedVideoMetadata | None, str]:
    def _report(stage: str, message: str) -> None:
        logger.info("[%s] %s", stage, message)
        if progress_callback:
            progress_callback(stage, message)

    video_path = Path(video_path).expanduser().resolve()

    _report("validando_arquivo", "Validando arquivo de vídeo...")
    if not video_path.exists():
        return None, f"Arquivo não encontrado: {video_path}"
    if not video_path.is_file():
        return None, f"Caminho não é um arquivo: {video_path}"

    fingerprint = compute_fingerprint(video_path)
    if (
        not force
        and existing_fingerprint
        and is_analysis_current(video_path, existing_fingerprint)
    ):
        _report(
            "concluido",
            "Vídeo já foi analisado e não sofreu alterações.",
        )
        return None, "__skip__"

    _report(
        "enviando_arquivo",
        "Enviando vídeo ao Gemini...",
    )

    try:
        client = GeminiClient()
    except GeminiConfigurationError as e:
        return None, str(e)

    start_time = time.monotonic()

    try:
        _report(
            "processando_arquivo",
            "O Gemini está processando o vídeo...",
        )

        prompt = _build_prompt(context)

        _report(
            "analisando_conteudo",
            "Analisando conteúdo do vídeo...",
        )

        raw_response = client.analyze_video(
            video_path, prompt, dict
        )

        _report("validando_resposta", "Validando resposta...")

        if isinstance(raw_response, str):
            parsed = json.loads(raw_response)
        elif isinstance(raw_response, dict):
            parsed = raw_response
        else:
            parsed = json.loads(str(raw_response))

        metadata = GeneratedVideoMetadata.from_dict(parsed)
        validation_errors = metadata.validate()

        elapsed = time.monotonic() - start_time
        _report(
            "concluido",
            f"Análise concluída em {elapsed:.1f}s. "
            f"Modelo: {client.model_name}. "
            f"Gerados: {len(metadata.titles)} títulos, "
            f"{len(metadata.tags)} tags.",
        )

        if validation_errors:
            for err in validation_errors:
                logger.warning("Validação: %s", err)

        return metadata, ""

    except GeminiConfigurationError as e:
        return None, f"Erro de configuração: {e}"
    except GeminiUploadError as e:
        return None, f"Erro no upload: {e}"
    except GeminiProcessingError as e:
        return None, f"Erro no processamento: {e}"
    except GeminiResponseError as e:
        return None, f"Erro na resposta: {e}"
    except VideoAnalysisTimeoutError as e:
        return None, f"Timeout: {e}"
    except json.JSONDecodeError as e:
        return None, f"Resposta do Gemini não é JSON válido: {e}"
    except Exception as e:
        logger.exception("Erro inesperado na análise")
        return None, f"Erro inesperado: {e}"


def regenerate_metadata_from_analysis(
    existing_analysis: GeneratedVideoMetadata,
    context: MetadataGenerationContext,
    fields: set[str],
    progress_callback: ProgressCallback | None = None,
) -> tuple[PartialGeneratedMetadata | None, str]:
    def _report(stage: str, message: str) -> None:
        logger.info("[%s] %s", stage, message)
        if progress_callback:
            progress_callback(stage, message)

    _report(
        "analisando_conteudo",
        f"Gerando novos dados para: {', '.join(sorted(fields))}...",
    )

    try:
        client = GeminiClient()
    except GeminiConfigurationError as e:
        return None, str(e)

    try:
        prompt = _build_regenerate_prompt(existing_analysis, context, fields)
        raw_response = client.generate_text_content(prompt)

        parsed = json.loads(raw_response)

        result = PartialGeneratedMetadata()
        if "titles" in fields:
            raw_titles = parsed.get("titles", [])
            if isinstance(raw_titles, str):
                raw_titles = [t.strip() for t in raw_titles.split("\n") if t.strip()]
            result.titles = raw_titles
        if "description" in fields:
            result.description = parsed.get("description", "")
        if "tags" in fields:
            result.tags = parsed.get("tags", [])
        if "hashtags" in fields:
            result.hashtags = parsed.get("hashtags", [])

        _report("concluido", "Regeneração concluída.")
        return result, ""

    except json.JSONDecodeError as e:
        return None, f"Resposta do Gemini não é JSON válido: {e}"
    except GeminiResponseError as e:
        return None, str(e)
    except Exception as e:
        logger.exception("Erro inesperado na regeneração")
        return None, f"Erro inesperado: {e}"
