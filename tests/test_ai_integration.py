from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from youtube_scheduler.ai_client import (
    GeminiClient,
    GeminiConfigurationError,
    GeminiUploadError,
    SUPPORTED_VIDEO_MIME_TYPES,
)
from youtube_scheduler.metadata_generator import (
    _build_prompt,
    _build_regenerate_prompt,
    analyze_video_metadata,
    compute_fingerprint,
    is_analysis_current,
    regenerate_metadata_from_analysis,
)
from youtube_scheduler.models import (
    AIAnalysisResult,
    GeneratedVideoMetadata,
    MetadataGenerationContext,
    PartialGeneratedMetadata,
    Video,
    YOUTUBE_TITLE_MAX,
    YOUTUBE_DESCRIPTION_MAX,
)


# ── Models ──────────────────────────────────────────────────────


class TestGeneratedVideoMetadata:
    def test_validate_removes_empty_titles(self):
        m = GeneratedVideoMetadata(titles=["A", "", "B", "  ", "C"])
        errors = m.validate()
        assert m.titles == ["A", "B", "C"]

    def test_validate_deduplicates_titles(self):
        m = GeneratedVideoMetadata(titles=["A", "B", "A", "C"])
        errors = m.validate()
        assert m.titles == ["A", "B", "C"]

    def test_validate_limits_titles_to_10(self):
        titles = [f"Title {i}" for i in range(15)]
        m = GeneratedVideoMetadata(titles=titles)
        errors = m.validate()
        assert len(m.titles) == 10

    def test_validate_flags_too_few_titles(self):
        m = GeneratedVideoMetadata(titles=["A"])
        errors = m.validate()
        assert any("Poucos títulos" in e for e in errors)

    def test_validate_flags_long_titles(self):
        m = GeneratedVideoMetadata(
            titles=["A" * (YOUTUBE_TITLE_MAX + 1), "B", "C"]
        )
        errors = m.validate()
        assert any("excede" in e for e in errors)

    def test_validate_clamps_confidence(self):
        m = GeneratedVideoMetadata(
            titles=["A", "B", "C"], confidence=1.5
        )
        errors = m.validate()
        assert m.confidence == 1.0

    def test_validate_empty_description(self):
        m = GeneratedVideoMetadata(
            titles=["A", "B", "C"], description=""
        )
        errors = m.validate()
        assert any("Descrição vazia" in e for e in errors)

    def test_validate_long_description(self):
        m = GeneratedVideoMetadata(
            titles=["A", "B", "C"],
            description="x" * (YOUTUBE_DESCRIPTION_MAX + 1),
        )
        errors = m.validate()
        assert any("excede" in e for e in errors)

    def test_validate_removes_empty_tags(self):
        m = GeneratedVideoMetadata(
            titles=["A", "B", "C"],
            tags=["python", "", "  ", "streamlit"],
        )
        errors = m.validate()
        assert m.tags == ["python", "streamlit"]

    def test_validate_category_id_string(self):
        m = GeneratedVideoMetadata(
            titles=["A", "B", "C"], category_id=27
        )
        errors = m.validate()
        assert m.category_id == "27"


class TestVideoModel:
    def test_to_dict_includes_ai_analysis(self):
        v = Video(arquivo="test.mp4", titulo="Teste")
        d = v.to_dict()
        assert "ai_analysis" in d
        assert isinstance(d["ai_analysis"], dict)
        assert d["ai_analysis"]["status"] == "nao_analisado"

    def test_from_dict_with_ai_analysis(self):
        data = {
            "arquivo": "test.mp4",
            "titulo": "Teste",
            "ai_analysis": {
                "status": "concluido",
                "titles": ["T1", "T2", "T3"],
                "description": "Desc",
            },
        }
        v = Video.from_dict(data)
        assert v.ai_analysis.status == "concluido"
        assert v.ai_analysis.titles == ["T1", "T2", "T3"]

    def test_from_dict_with_invalid_ai_analysis(self):
        data = {
            "arquivo": "test.mp4",
            "titulo": "Teste",
            "ai_analysis": "invalid",
        }
        v = Video.from_dict(data)
        assert v.ai_analysis.status == "nao_analisado"


class TestAIAnalysisResult:
    def test_to_metadata(self):
        result = AIAnalysisResult(
            titles=["T1", "T2", "T3"],
            description="Desc",
            tags=["python"],
            hashtags=["#python"],
            summary="Resumo",
            visual_summary="Visual",
            audio_summary="Audio",
            keywords=["kw1"],
            category_id="22",
            made_for_kids=False,
            confidence=0.9,
            warnings=[],
        )
        metadata = result.to_metadata()
        assert metadata.titles == ["T1", "T2", "T3"]
        assert metadata.description == "Desc"

    def test_update_from_metadata(self):
        result = AIAnalysisResult()
        metadata = GeneratedVideoMetadata(
            titles=["T1", "T2", "T3"],
            description="New desc",
            tags=["tag1"],
            hashtags=["#tag1"],
            summary="Summary",
            visual_summary="Visual",
            audio_summary="Audio",
            keywords=["kw1"],
            category_id="27",
            made_for_kids=True,
            confidence=0.85,
            warnings=["warn1"],
        )
        result.update_from_metadata(metadata, model="test-model")
        assert result.status == "concluido"
        assert result.titles == ["T1", "T2", "T3"]
        assert result.model == "test-model"
        assert result.generated_at != ""


# ── Metadata Generator ─────────────────────────────────────────


class TestPromptBuilding:
    def test_build_prompt_includes_context(self):
        ctx = MetadataGenerationContext(
            channel_name="Meu Canal",
            language="pt-BR",
            title_count=7,
        )
        prompt = _build_prompt(ctx)
        assert "Meu Canal" in prompt
        assert "pt-BR" in prompt
        assert "7 títulos" in prompt

    def test_build_prompt_uses_defaults(self):
        ctx = MetadataGenerationContext()
        prompt = _build_prompt(ctx)
        assert "não informado" in prompt
        assert "5 títulos" in prompt

    def test_build_regenerate_prompt_titles(self):
        existing = GeneratedVideoMetadata(
            titles=["Old Title"],
            summary="Summary",
            visual_summary="Visual",
            audio_summary="Audio",
            keywords=["kw1"],
            description="Old desc",
        )
        ctx = MetadataGenerationContext(language="pt-BR")
        prompt = _build_regenerate_prompt(
            existing, ctx, {"titles"}
        )
        assert "títulos" in prompt.lower()
        assert "Old Title" in prompt


class TestFingerprint:
    def test_compute_fingerprint_deterministic(self, tmp_path):
        video = tmp_path / "test.mp4"
        video.write_bytes(b"test content")
        fp1 = compute_fingerprint(video)
        fp2 = compute_fingerprint(video)
        assert fp1 == fp2

    def test_compute_fingerprint_different_for_different_files(self, tmp_path):
        v1 = tmp_path / "a.mp4"
        v2 = tmp_path / "b.mp4"
        v1.write_bytes(b"content a")
        v2.write_bytes(b"content b")
        assert compute_fingerprint(v1) != compute_fingerprint(v2)

    def test_is_analysis_current_true(self, tmp_path):
        video = tmp_path / "test.mp4"
        video.write_bytes(b"test")
        fp = compute_fingerprint(video)
        assert is_analysis_current(video, fp) is True

    def test_is_analysis_current_false_on_empty(self, tmp_path):
        video = tmp_path / "test.mp4"
        video.write_bytes(b"test")
        assert is_analysis_current(video, "") is False


class TestAnalyzeVideoMetadata:
    def test_returns_error_when_file_not_found(self, tmp_path):
        ctx = MetadataGenerationContext()
        result, error = analyze_video_metadata(
            tmp_path / "nonexistent.mp4", ctx
        )
        assert result is None
        assert "não encontrado" in error

    def test_returns_skip_when_fingerprint_matches(self, tmp_path):
        video = tmp_path / "test.mp4"
        video.write_bytes(b"test content")
        ctx = MetadataGenerationContext()
        fp = compute_fingerprint(video)
        result, error = analyze_video_metadata(
            video, ctx, existing_fingerprint=fp
        )
        assert result is None
        assert error == "__skip__"

    @patch("youtube_scheduler.metadata_generator.GeminiClient")
    def test_calls_gemini_and_returns_metadata(self, mock_cls, tmp_path):
        video = tmp_path / "test.mp4"
        video.write_bytes(b"test content")

        mock_client = MagicMock()
        mock_client.model_name = "test-model"
        mock_response = {
            "titles": ["Title 1", "Title 2", "Title 3"],
            "description": "Test description",
            "tags": ["python", "test"],
            "hashtags": ["#python"],
            "summary": "Summary",
            "visual_summary": "Visual",
            "audio_summary": "Audio",
            "keywords": ["kw1", "kw2"],
            "category_id": "22",
            "made_for_kids": False,
            "confidence": 0.9,
            "warnings": [],
        }
        mock_client.analyze_video.return_value = mock_response
        mock_cls.return_value = mock_client

        ctx = MetadataGenerationContext()
        result, error = analyze_video_metadata(video, ctx, force=True)

        assert result is not None
        assert error == ""
        assert len(result.titles) == 3
        assert result.description == "Test description"
        mock_client.analyze_video.assert_called_once()

    @patch("youtube_scheduler.metadata_generator.GeminiClient")
    def test_handles_api_error(self, mock_cls, tmp_path):
        video = tmp_path / "test.mp4"
        video.write_bytes(b"test content")

        mock_client = MagicMock()
        mock_client.analyze_video.side_effect = Exception("API error")
        mock_cls.return_value = mock_client

        ctx = MetadataGenerationContext()
        result, error = analyze_video_metadata(video, ctx, force=True)

        assert result is None
        assert "API error" in error


class TestRegenerateMetadata:
    @patch("youtube_scheduler.metadata_generator.GeminiClient")
    def test_regenerates_titles(self, mock_cls):
        mock_client = MagicMock()
        mock_client.generate_text_content.return_value = json.dumps(
            {"titles": ["New 1", "New 2", "New 3"]}
        )
        mock_cls.return_value = mock_client

        existing = GeneratedVideoMetadata(
            titles=["Old"],
            summary="Summary",
            visual_summary="Visual",
            audio_summary="Audio",
            keywords=["kw"],
            description="Old desc",
        )
        ctx = MetadataGenerationContext()

        result, error = regenerate_metadata_from_analysis(
            existing, ctx, {"titles"}
        )

        assert result is not None
        assert error == ""
        assert result.titles == ["New 1", "New 2", "New 3"]
        mock_client.generate_text_content.assert_called_once()

    @patch("youtube_scheduler.metadata_generator.GeminiClient")
    def test_regenerates_description(self, mock_cls):
        mock_client = MagicMock()
        mock_client.generate_text_content.return_value = json.dumps(
            {"description": "Nova descrição detalhada."}
        )
        mock_cls.return_value = mock_client

        existing = GeneratedVideoMetadata(
            titles=["T1", "T2", "T3"],
            summary="S",
            visual_summary="V",
            audio_summary="A",
            keywords=["k"],
            description="Old",
        )
        ctx = MetadataGenerationContext()

        result, error = regenerate_metadata_from_analysis(
            existing, ctx, {"description"}
        )

        assert result is not None
        assert result.description == "Nova descrição detalhada."


# ── AI Client ──────────────────────────────────────────────────


class TestGeminiClientConfig:
    @patch.dict("os.environ", {}, clear=True)
    def test_raises_when_no_api_key(self):
        with pytest.raises(GeminiConfigurationError):
            GeminiClient()

    def test_supported_mime_types(self):
        assert ".mp4" in SUPPORTED_VIDEO_MIME_TYPES
        assert ".mov" in SUPPORTED_VIDEO_MIME_TYPES
        assert ".mkv" in SUPPORTED_VIDEO_MIME_TYPES

    @patch("youtube_scheduler.ai_client.genai.Client")
    def test_client_initializes(self, mock_genai):
        with patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}):
            client = GeminiClient()
            assert client.model_name is not None


# ── Storage (AI Settings) ──────────────────────────────────────


class TestAISettings:
    def test_save_and_load(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            "youtube_scheduler.storage.DATA_DIR", tmp_path
        )
        monkeypatch.setattr(
            "youtube_scheduler.storage.AI_SETTINGS_FILE",
            tmp_path / "ai_settings.json",
        )
        from youtube_scheduler.storage import (
            load_ai_settings,
            save_ai_settings,
        )

        settings = MetadataGenerationContext(
            channel_name="Test Channel",
            language="en-US",
            title_count=7,
        )
        save_ai_settings(settings)

        loaded = load_ai_settings()
        assert loaded.channel_name == "Test Channel"
        assert loaded.language == "en-US"
        assert loaded.title_count == 7

    def test_load_defaults_when_no_file(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            "youtube_scheduler.storage.DATA_DIR", tmp_path
        )
        monkeypatch.setattr(
            "youtube_scheduler.storage.AI_SETTINGS_FILE",
            tmp_path / "nonexistent.json",
        )
        from youtube_scheduler.storage import load_ai_settings

        settings = load_ai_settings()
        assert settings.channel_name == ""
        assert settings.language == "pt-BR"
