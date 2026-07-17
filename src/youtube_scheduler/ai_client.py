from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from google import genai
from google.genai import types

logger = logging.getLogger(__name__)

SUPPORTED_VIDEO_MIME_TYPES = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".flv": "video/x-flv",
    ".wmv": "video/x-ms-wmv",
    ".3gp": "video/3gpp",
}


class GeminiConfigurationError(Exception):
    pass


class GeminiUploadError(Exception):
    pass


class GeminiProcessingError(Exception):
    pass


class GeminiResponseError(Exception):
    pass


class VideoAnalysisTimeoutError(Exception):
    pass


def _get_model_name() -> str:
    return os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")


class GeminiClient:
    def __init__(self) -> None:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise GeminiConfigurationError(
                "Variável de ambiente GEMINI_API_KEY não configurada.\n"
                "Defina a chave da API do Gemini em .env ou no ambiente."
            )
        self._client = genai.Client(api_key=api_key)
        self._model = _get_model_name()
        logger.info("GeminiClient inicializado com modelo: %s", self._model)

    @property
    def model_name(self) -> str:
        return self._model

    def _resolve_mime_type(self, video_path: Path) -> str:
        suffix = video_path.suffix.lower()
        mime = SUPPORTED_VIDEO_MIME_TYPES.get(suffix)
        if not mime:
            raise GeminiUploadError(
                f"Formato de vídeo não suportado: {suffix}\n"
                f"Formatos aceitos: {', '.join(sorted(SUPPORTED_VIDEO_MIME_TYPES))}"
            )
        return mime

    def upload_video(self, video_path: Path) -> types.File:
        if not video_path.exists():
            raise GeminiUploadError(f"Arquivo não encontrado: {video_path}")
        if not video_path.is_file():
            raise GeminiUploadError(f"Caminho não é um arquivo: {video_path}")

        try:
            os.access(video_path, os.R_OK)
        except OSError:
            raise GeminiUploadError(f"Sem permissão de leitura: {video_path}")

        mime_type = self._resolve_mime_type(video_path)
        logger.info(
            "Enviando vídeo ao Gemini: %s (%s)", video_path.name, mime_type
        )

        try:
            uploaded_file = self._client.files.upload(
                file=str(video_path),
                config=types.UploadFileConfig(
                    mime_type=mime_type,
                    display_name=video_path.name,
                ),
            )
            logger.info(
                "Upload concluído. File name: %s", uploaded_file.name
            )
            return uploaded_file
        except Exception as e:
            raise GeminiUploadError(f"Falha no upload: {e}") from e

    def wait_until_ready(
        self,
        uploaded_file: types.File,
        timeout_seconds: int = 600,
        poll_interval: float = 5.0,
    ) -> types.File:
        logger.info(
            "Aguardando processamento de %s (timeout: %ds)",
            uploaded_file.name,
            timeout_seconds,
        )

        start = time.monotonic()
        last_state = None

        while True:
            elapsed = time.monotonic() - start
            if elapsed > timeout_seconds:
                raise VideoAnalysisTimeoutError(
                    f"Timeout aguardando processamento do arquivo "
                    f"{uploaded_file.name} após {timeout_seconds}s."
                )

            try:
                file_info = self._client.files.get(name=uploaded_file.name)
            except Exception as e:
                raise GeminiProcessingError(
                    f"Erro ao verificar status do arquivo: {e}"
                ) from e

            state = file_info.state.name if hasattr(file_info.state, "name") else str(file_info.state)

            if state != last_state:
                logger.info("Estado do arquivo %s: %s", uploaded_file.name, state)
                last_state = state

            if state == "ACTIVE":
                logger.info("Arquivo %s pronto para uso.", uploaded_file.name)
                return file_info

            if state == "FAILED":
                error_msg = ""
                if hasattr(file_info, "error") and file_info.error:
                    error_msg = str(file_info.error)
                raise GeminiProcessingError(
                    f"Gemini falhou ao processar o arquivo {uploaded_file.name}."
                    + (f" Erro: {error_msg}" if error_msg else "")
                )

            time.sleep(poll_interval)

    def generate_structured_content(
        self,
        uploaded_file: types.File,
        prompt: str,
        response_schema: type,
    ) -> object:
        logger.info(
            "Gerando conteúdo estruturado com modelo %s", self._model
        )

        try:
            response = self._client.models.generate_content(
                model=self._model,
                contents=[
                    types.Part.from_uri(
                        file_uri=uploaded_file.uri,
                        mime_type=uploaded_file.mime_type,
                    ),
                    prompt,
                ],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=response_schema,
                    temperature=0.7,
                ),
            )
        except Exception as e:
            error_str = str(e).lower()
            if "api key" in error_str or "invalid" in error_str:
                raise GeminiConfigurationError(
                    "Chave da API do Gemini inválida ou expirada."
                ) from e
            if "quota" in error_str or "rate" in error_str:
                raise GeminiResponseError(
                    "Cota da API do Gemini excedida ou limite de taxa atingido."
                ) from e
            if "not found" in error_str or "does not exist" in error_str:
                raise GeminiConfigurationError(
                    f"Modelo '{self._model}' não encontrado ou indisponível."
                ) from e
            raise GeminiResponseError(
                f"Erro na chamada da API do Gemini: {e}"
            ) from e

        if not response or not response.candidates:
            raise GeminiResponseError(
                "Resposta vazia do Gemini (sem candidatos)."
            )

        candidate = response.candidates[0]
        if hasattr(candidate, "finish_reason"):
            finish = candidate.finish_reason
            if finish and finish.name in ("SAFETY", "RECITATION"):
                raise GeminiResponseError(
                    f"Resposta bloqueada pelo Gemini: {finish.name}"
                )

        if not response.text:
            raise GeminiResponseError(
                "Resposta do Gemini sem conteúdo de texto."
            )

        logger.info("Conteúdo gerado com sucesso.")
        return response.text

    def generate_text_content(
        self,
        prompt: str,
        system_instruction: str | None = None,
    ) -> str:
        logger.info(
            "Gerando texto com modelo %s (sem vídeo)", self._model
        )

        config = types.GenerateContentConfig(
            temperature=0.7,
        )
        if system_instruction:
            config.system_instruction = system_instruction

        try:
            response = self._client.models.generate_content(
                model=self._model,
                contents=prompt,
                config=config,
            )
        except Exception as e:
            error_str = str(e).lower()
            if "quota" in error_str or "rate" in error_str:
                raise GeminiResponseError(
                    "Cota da API do Gemini excedida ou limite de taxa atingido."
                ) from e
            raise GeminiResponseError(
                f"Erro na chamada da API do Gemini: {e}"
            ) from e

        if not response or not response.text:
            raise GeminiResponseError("Resposta vazia do Gemini.")

        return response.text

    def delete_file(self, uploaded_file: types.File) -> None:
        try:
            self._client.files.delete(name=uploaded_file.name)
            logger.info("Arquivo remoto %s excluído.", uploaded_file.name)
        except Exception as e:
            logger.warning(
                "Falha ao excluir arquivo remoto %s: %s",
                uploaded_file.name,
                e,
            )

    def analyze_video(
        self,
        video_path: Path,
        prompt: str,
        response_schema: type,
    ) -> object:
        uploaded = None
        try:
            uploaded = self.upload_video(video_path)
            uploaded = self.wait_until_ready(uploaded)
            return self.generate_structured_content(
                uploaded, prompt, response_schema
            )
        finally:
            if uploaded:
                self.delete_file(uploaded)
