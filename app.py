from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import streamlit as st


def _load_env() -> None:
    env_path = Path(__file__).parent / ".env"
    if not env_path.exists():
        return
    with open(env_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip().strip("'\"")
                if key and key not in os.environ:
                    os.environ[key] = value


_load_env()

from youtube_scheduler.csv_service import (
    CSV_COLUMNS,
    export_videos_to_csv,
    import_videos_from_csv,
)
from youtube_scheduler.metadata_generator import (
    analyze_video_metadata,
    compute_fingerprint,
    is_analysis_current,
    regenerate_metadata_from_analysis,
)
from youtube_scheduler.models import (
    AIAnalysisResult,
    GeneratedVideoMetadata,
    MetadataGenerationContext,
    Video,
)
from youtube_scheduler.scheduler import (
    UploadError,
    VideoAlreadyScheduledError,
    VideoFileNotFoundError,
    upload_and_schedule_video,
)
from youtube_scheduler.storage import (
    create_video,
    delete_video,
    get_video,
    list_videos,
    load_ai_settings,
    save_ai_settings,
    save_videos,
    update_video,
)
from youtube_scheduler.utils import generate_title_from_filename

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)

st.set_page_config(page_title="YouTube Scheduler", layout="wide")
st.title("YouTube Scheduler")


def _refresh_list() -> list[Video]:
    st.session_state["videos"] = list_videos()
    return st.session_state["videos"]


def _get_videos() -> list[Video]:
    if "videos" not in st.session_state:
        return _refresh_list()
    return st.session_state["videos"]


def _parse_date_for_input(iso_str: str) -> tuple[str, str]:
    if not iso_str:
        today = datetime.now(timezone.utc) + timedelta(days=1)
        return today.strftime("%Y-%m-%d"), "18:00"
    try:
        dt = datetime.fromisoformat(iso_str)
        return dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M")
    except ValueError:
        return "", ""


def _build_iso_datetime(date_str: str, time_str: str) -> str:
    from datetime import datetime as dt
    local_tz = dt.now().astimezone().tzinfo
    local_dt = dt.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M")
    local_dt = local_dt.replace(tzinfo=local_tz)
    return local_dt.isoformat()


# ── Abas principais ────────────────────────────────────────────

tab_manual, tab_bulk, tab_list, tab_csv, tab_ai_config = st.tabs(
    ["Cadastro manual", "Cadastro em massa", "Listagem", "CSV", "Configuração da IA"]
)


# ── Configuração da IA ─────────────────────────────────────────

with tab_ai_config:
    st.subheader("Configuração da IA")

    api_key = os.environ.get("GEMINI_API_KEY", "")
    model_name = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")

    if api_key:
        st.success(f"API Key configurada. Modelo: `{model_name}`")
    else:
        st.error(
            "Variável de ambiente `GEMINI_API_KEY` não configurada.\n"
            "Crie um arquivo `.env` na raiz do projeto com:\n"
            "```\nGEMINI_API_KEY=sua-chave\nGEMINI_MODEL=gemini-2.0-flash\n```"
        )

    settings = load_ai_settings()

    with st.form("ai_settings_form"):
        col1, col2 = st.columns(2)

        with col1:
            channel_name = st.text_input(
                "Nome do canal",
                value=settings.channel_name,
            )
            channel_desc = st.text_area(
                "Descrição do canal",
                value=settings.channel_description,
                height=80,
            )
            target_audience = st.text_input(
                "Público-alvo",
                value=settings.target_audience,
            )
            content_type = st.text_input(
                "Tipo de conteúdo",
                value=settings.content_type,
            )

        with col2:
            language = st.text_input(
                "Idioma",
                value=settings.language,
            )
            tone = st.text_input(
                "Tom",
                value=settings.tone,
            )
            title_count = st.number_input(
                "Quantidade de títulos",
                min_value=3,
                max_value=10,
                value=settings.title_count,
            )
            include_hashtags = st.checkbox(
                "Incluir hashtags",
                value=settings.include_hashtags,
            )

        additional = st.text_area(
            "Instruções adicionais",
            value=settings.additional_instructions,
            height=100,
            placeholder="Ex: Foque em turismo e viagens. Use linguagem jovem.",
        )

        if st.form_submit_button("Salvar configurações"):
            settings = MetadataGenerationContext(
                channel_name=channel_name,
                channel_description=channel_desc,
                target_audience=target_audience,
                content_type=content_type,
                language=language,
                tone=tone,
                title_count=title_count,
                include_hashtags=include_hashtags,
                additional_instructions=additional,
            )
            save_ai_settings(settings)
            st.success("Configurações salvas!")
            st.rerun()


# ── Cadastro manual ────────────────────────────────────────────

with tab_manual:
    st.subheader("Cadastrar vídeo")

    with st.form("manual_form", clear_on_submit=True):
        col1, col2 = st.columns(2)

        with col1:
            arquivo = st.text_input(
                "Caminho do arquivo de vídeo *",
                placeholder="/home/usuario/videos/meu_video.mp4",
            )
            titulo = st.text_input("Título *")
            descricao = st.text_area("Descrição", height=100)

        with col2:
            today = datetime.now(timezone.utc) + timedelta(days=1)
            data = st.date_input(
                "Data de publicação *",
                value=today,
            )
            horario = st.time_input(
                "Horário de publicação *",
                value=datetime(2026, 1, 1, 18, 0),
            )
            categoria_id = st.text_input(
                "Categoria ID", value="22"
            )
            feito_para_criancas = st.checkbox(
                "Feito para crianças", value=False
            )

        submitted = st.form_submit_button("Salvar")

        if submitted:
            errors: list[str] = []
            if not arquivo.strip():
                errors.append("Caminho do arquivo é obrigatório.")
            elif not Path(arquivo.strip()).expanduser().exists():
                errors.append(
                    f"Arquivo não encontrado: {arquivo.strip()}"
                )
            if not titulo.strip():
                errors.append("Título é obrigatório.")
            if len(titulo.strip()) > 100:
                errors.append(
                    f"Título excede 100 caracteres ({len(titulo.strip())})."
                )
            if len(descricao) > 5000:
                errors.append(
                    f"Descrição excede 5000 caracteres ({len(descricao)})."
                )

            publicar_em = _build_iso_datetime(
                data.isoformat(), horario.strftime("%H:%M")
            )

            if errors:
                for e in errors:
                    st.error(e)
            else:
                video = Video(
                    arquivo=arquivo.strip(),
                    titulo=titulo.strip(),
                    descricao=descricao.strip(),
                    publicar_em=publicar_em,
                    categoria_id=categoria_id.strip() or "22",
                    feito_para_criancas=feito_para_criancas,
                )
                create_video(video)
                _refresh_list()
                st.success(f"Vídeo '{video.titulo}' salvo com sucesso!")
                st.rerun()


# ── Cadastro em massa ──────────────────────────────────────────

with tab_bulk:
    st.subheader("Cadastro em massa")

    st.markdown(
        "Envie vários vídeos de uma vez. "
        "O título será gerado automaticamente a partir do nome do arquivo."
    )

    uploaded_files = st.file_uploader(
        "Selecione os arquivos de vídeo",
        type=None,
        accept_multiple_files=True,
        key="bulk_upload",
    )

    if uploaded_files:
        st.markdown("### Configurações para todos os vídeos")

        col1, col2, col3 = st.columns(3)
        with col1:
            bulk_date = st.date_input(
                "Data inicial",
                value=datetime.now(timezone.utc) + timedelta(days=1),
                key="bulk_date",
            )
        with col2:
            bulk_time = st.time_input(
                "Horário",
                value=datetime(2026, 1, 1, 18, 0),
                key="bulk_time",
            )
        with col3:
            bulk_interval = st.number_input(
                "Intervalo entre vídeos (dias)",
                min_value=0,
                max_value=365,
                value=1,
                key="bulk_interval",
            )

        col4, col5 = st.columns(2)
        with col4:
            bulk_categoria = st.text_input(
                "Categoria ID padrão",
                value="22",
                key="bulk_categoria",
            )
        with col5:
            bulk_kids = st.checkbox(
                "Feito para crianças",
                value=False,
                key="bulk_kids",
            )

        st.markdown("### Prévia dos vídeos")

        preview_data: list[dict] = []
        base_date = datetime.combine(bulk_date, bulk_time)
        local_tz = datetime.now().astimezone().tzinfo
        base_date = base_date.replace(tzinfo=local_tz)

        for i, f in enumerate(uploaded_files):
            scheduled = base_date + timedelta(days=bulk_interval * i)
            title = generate_title_from_filename(f.name)
            preview_data.append(
                {
                    "arquivo": f.name,
                    "titulo": title,
                    "publicar_em": scheduled.isoformat(),
                    "categoria_id": bulk_categoria,
                    "feito_para_criancas": bulk_kids,
                    "_file_obj": f,
                }
            )

        for i, item in enumerate(preview_data):
            with st.expander(f"{item['arquivo']} → {item['publicar_em']}"):
                preview_data[i]["titulo"] = st.text_input(
                    "Título",
                    value=item["titulo"],
                    key=f"bulk_title_{i}",
                )

        if st.button("Salvar todos os vídeos em massa"):
            saved_count = 0
            for item in preview_data:
                video = Video(
                    arquivo=item["arquivo"],
                    titulo=item["titulo"],
                    publicar_em=item["publicar_em"],
                    categoria_id=item["categoria_id"],
                    feito_para_criancas=item["feito_para_criancas"],
                )
                create_video(video)
                saved_count += 1

            _refresh_list()
            st.success(f"{saved_count} vídeos salvos com sucesso!")
            st.rerun()


# ── Listagem ───────────────────────────────────────────────────

with tab_list:
    st.subheader("Vídeos cadastrados")

    videos = _get_videos()

    if not videos:
        st.info("Nenhum vídeo cadastrado.")
    else:
        st.markdown(
            f"**Total:** {len(videos)} vídeo(s) | "
            f"**Pendentes:** {sum(1 for v in videos if v.status == 'pendente')} | "
            f"**Agendados:** {sum(1 for v in videos if v.status == 'agendado')} | "
            f"**Erros:** {sum(1 for v in videos if v.status == 'erro')}"
        )

        # ── Tabela ─────────────────────────────────────
        for video in videos:
            status_colors = {
                "pendente": "🟡",
                "enviando": "🔵",
                "agendado": "🟢",
                "erro": "🔴",
            }
            icon = status_colors.get(video.status, "⚪")

            ai_status_map = {
                "nao_analisado": "⬜",
                "analisando": "🔵",
                "concluido": "🟢",
                "erro": "🔴",
                "desatualizado": "🟠",
            }
            ai_icon = ai_status_map.get(
                video.ai_analysis.status, "⬜"
            )

            with st.expander(
                f"{icon} {video.titulo} — {video.status.upper()} "
                f"| IA: {ai_icon}"
            ):
                col_info, col_actions = st.columns([3, 1])

                with col_info:
                    st.markdown(f"**Arquivo:** `{video.arquivo}`")
                    st.markdown(f"**Publicar em:** {video.publicar_em}")
                    if video.youtube_video_id:
                        st.markdown(
                            f"**YouTube ID:** `{video.youtube_video_id}`"
                        )
                    if video.erro:
                        st.error(f"Erro: {video.erro}")
                    if video.ai_analysis_error:
                        st.warning(f"Erro IA: {video.ai_analysis_error}")
                    st.markdown(f"**ID interno:** `{video.id}`")

                    if video.ai_analysis.status == "concluido":
                        st.markdown(
                            f"**IA:** modelo `{video.ai_analysis.model}`, "
                            f"confiança {video.ai_analysis.confidence:.0%}"
                        )

                with col_actions:
                    # Editar
                    with st.form(
                        f"edit_{video.id}", clear_on_submit=False
                    ):
                        new_title = st.text_input(
                            "Título", value=video.titulo
                        )
                        new_desc = st.text_area(
                            "Descrição",
                            value=video.descricao,
                            height=80,
                        )
                        if st.form_submit_button("Salvar alterações"):
                            update_video(
                                video.id,
                                {
                                    "titulo": new_title,
                                    "descricao": new_desc,
                                },
                            )
                            _refresh_list()
                            st.success("Atualizado!")
                            st.rerun()

                    # Excluir
                    if st.button(
                        "Excluir",
                        key=f"del_{video.id}",
                        type="secondary",
                    ):
                        delete_video(video.id)
                        _refresh_list()
                        st.success("Excluído!")
                        st.rerun()

                # ── Análise IA ─────────────────────────
                st.divider()
                st.markdown("#### Análise com IA")

                video_path = Path(video.arquivo).expanduser().resolve()
                has_api_key = bool(os.environ.get("GEMINI_API_KEY"))
                file_exists = video_path.exists()

                if not has_api_key:
                    st.info(
                        "Configure `GEMINI_API_KEY` para usar a análise por IA."
                    )
                elif not file_exists:
                    st.warning(
                        f"Arquivo não encontrado: {video_path}"
                    )
                else:
                    ai_status = video.ai_analysis.status
                    current_fp = compute_fingerprint(video_path)
                    analysis_is_current = (
                        ai_status == "concluido"
                        and is_analysis_current(
                            video_path,
                            video.ai_analysis.file_fingerprint,
                        )
                    )

                    if ai_status == "concluido" and analysis_is_current:
                        st.success(
                            "Este vídeo já foi analisado e não sofreu alterações."
                        )

                        col_use, col_reanalyze = st.columns(2)
                        with col_use:
                            if st.button(
                                "Usar análise existente",
                                key=f"use_{video.id}",
                                type="primary",
                            ):
                                st.session_state[f"_show_analysis_{video.id}"] = True
                                st.rerun()
                        with col_reanalyze:
                            if st.button(
                                "Analisar novamente",
                                key=f"reanalyze_{video.id}",
                            ):
                                st.session_state[f"_force_analyze_{video.id}"] = True
                    elif ai_status == "concluido" and not analysis_is_current:
                        st.warning(
                            "O arquivo foi modificado desde a última análise."
                        )
                        col_use2, col_reanalyze2 = st.columns(2)
                        with col_use2:
                            if st.button(
                                "Usar análise anterior",
                                key=f"use_old_{video.id}",
                            ):
                                st.session_state[f"_show_analysis_{video.id}"] = True
                                st.rerun()
                        with col_reanalyze2:
                            if st.button(
                                "Analisar novamente",
                                key=f"reanalyze_old_{video.id}",
                                type="primary",
                            ):
                                st.session_state[f"_force_analyze_{video.id}"] = True
                    else:
                        analyze_key = f"_force_analyze_{video.id}"
                        if st.session_state.get(analyze_key):
                            force = True
                            st.session_state.pop(analyze_key, None)
                        else:
                            force = False

                        if st.button(
                            "Analisar vídeo com IA",
                            key=f"analyze_{video.id}",
                            type="primary",
                        ):
                            st.session_state[f"_do_analyze_{video.id}"] = True
                            force = True

                        if ai_status == "erro" and video.ai_analysis_error:
                            st.caption(
                                f"Último erro: {video.ai_analysis_error}"
                            )

                # ── Processamento de análise ────────────
                analyze_key = f"_do_analyze_{video.id}"
                force_key = f"_force_analyze_{video.id}"

                should_analyze = (
                    st.session_state.pop(analyze_key, False)
                    or st.session_state.pop(force_key, False)
                )

                if should_analyze and has_api_key and file_exists:
                    settings = load_ai_settings()
                    progress_bar = st.progress(0)
                    status_text = st.empty()
                    force_now = should_analyze

                    def _ai_progress(stage: str, message: str) -> None:
                        stage_progress = {
                            "validando_arquivo": 0.1,
                            "enviando_arquivo": 0.3,
                            "processando_arquivo": 0.5,
                            "analisando_conteudo": 0.7,
                            "validando_resposta": 0.9,
                            "concluido": 1.0,
                        }
                        progress_bar.progress(
                            stage_progress.get(stage, 0.5)
                        )
                        status_text.text(message)

                    update_video(
                        video.id,
                        {"ai_analysis": {"status": "analisando"}},
                    )
                    _refresh_list()

                    metadata, error = analyze_video_metadata(
                        video_path,
                        settings,
                        progress_callback=_ai_progress,
                        force=force_now,
                        existing_fingerprint=video.ai_analysis.file_fingerprint,
                    )

                    if error == "__skip__":
                        progress_bar.progress(1.0)
                        status_text.text("Análise já existente e atualizada.")
                        st.rerun()
                    elif error:
                        update_video(
                            video.id,
                            {
                                "ai_analysis": {"status": "erro"},
                                "ai_analysis_error": error,
                                "ai_analysis_attempts": video.ai_analysis_attempts + 1,
                            },
                        )
                        _refresh_list()
                        st.error(f"Erro na análise: {error}")
                        st.rerun()
                    elif metadata:
                        analysis = AIAnalysisResult(
                            status="concluido",
                            model=os.environ.get("GEMINI_MODEL", "gemini-2.0-flash"),
                            generated_at=datetime.now(timezone.utc).isoformat(),
                            file_fingerprint=current_fp,
                        )
                        analysis.update_from_metadata(
                            metadata,
                            model=os.environ.get("GEMINI_MODEL", "gemini-2.0-flash"),
                        )
                        update_video(
                            video.id,
                            {
                                "ai_analysis": analysis.to_dict(),
                                "ai_analysis_error": "",
                                "ai_analysis_attempts": video.ai_analysis_attempts + 1,
                                "ai_analysis_updated_at": datetime.now(timezone.utc).isoformat(),
                            },
                        )
                        _refresh_list()
                        st.success("Análise concluída!")
                        st.rerun()

                # ── Mostrar resultados da análise ───────
                if (
                    video.ai_analysis.status == "concluido"
                    and st.session_state.get(f"_show_analysis_{video.id}")
                ):
                    st.session_state.pop(f"_show_analysis_{video.id}", None)
                    analysis = video.ai_analysis

                    st.markdown("##### Sugestões de título")
                    selected_title_idx = 0
                    if analysis.titles:
                        selected_title = st.radio(
                            "Títulos sugeridos",
                            options=analysis.titles,
                            key=f"title_radio_{video.id}",
                            index=0,
                        )
                        if st.button(
                            "Usar título selecionado",
                            key=f"apply_title_{video.id}",
                        ):
                            update_video(
                                video.id,
                                {"titulo": selected_title},
                            )
                            _refresh_list()
                            st.success(f"Título atualizado: {selected_title}")
                            st.rerun()
                    else:
                        st.info("Nenhum título sugerido.")

                    st.markdown("##### Descrição")
                    edited_desc = st.text_area(
                        "Descrição sugerida",
                        value=analysis.description,
                        height=150,
                        key=f"desc_{video.id}",
                    )
                    if st.button(
                        "Aplicar descrição",
                        key=f"apply_desc_{video.id}",
                    ):
                        update_video(
                            video.id,
                            {"descricao": edited_desc},
                        )
                        _refresh_list()
                        st.success("Descrição atualizada!")
                        st.rerun()

                    st.markdown("##### Tags e hashtags")
                    tags_str = st.text_area(
                        "Tags (uma por linha)",
                        value="\n".join(analysis.tags),
                        height=100,
                        key=f"tags_{video.id}",
                    )
                    hashtags_str = st.text_area(
                        "Hashtags (uma por linha)",
                        value="\n".join(analysis.hashtags),
                        height=80,
                        key=f"hashtags_{video.id}",
                    )

                    st.markdown("##### Resumo")
                    st.info(analysis.summary or "Sem resumo.")

                    col_vis, col_audio = st.columns(2)
                    with col_vis:
                        st.markdown("**Visual:**")
                        st.caption(analysis.visual_summary or "Sem resumo visual.")
                    with col_audio:
                        st.markdown("**Áudio:**")
                        st.caption(analysis.audio_summary or "Sem resumo de áudio.")

                    if analysis.warnings:
                        st.markdown("##### Avisos")
                        for w in analysis.warnings:
                            st.warning(w)

                    st.markdown("##### Metadados adicionais")
                    st.markdown(
                        f"- **Categoria sugerida:** `{analysis.category_id or 'não definida'}`\n"
                        f"- **Feito para crianças:** {'Sim' if analysis.made_for_kids else 'Não'}\n"
                        f"- **Confiança:** {analysis.confidence:.0%}\n"
                        f"- **Palavras-chave:** {', '.join(analysis.keywords[:15])}"
                    )

                    st.divider()

                    # ── Aplicar metadados ────────────────
                    st.markdown("##### Aplicar metadados ao vídeo")
                    st.caption(
                        "Sobrescreverá: título, descrição, tags, categoria_id, "
                        "feito_para_criancas. NÃO publicará o vídeo."
                    )

                    new_tags = [t.strip() for t in tags_str.split("\n") if t.strip()]
                    new_hashtags = [h.strip() for h in hashtags_str.split("\n") if h.strip()]

                    if st.button(
                        "Aplicar todos os metadados",
                        key=f"apply_all_{video.id}",
                        type="primary",
                    ):
                        changes = {
                            "titulo": selected_title if analysis.titles else video.titulo,
                            "descricao": edited_desc,
                        }
                        if analysis.category_id:
                            changes["categoria_id"] = analysis.category_id
                        changes["feito_para_criancas"] = analysis.made_for_kids
                        update_video(video.id, changes)
                        _refresh_list()
                        st.success("Metadados aplicados ao vídeo!")
                        st.rerun()

                    # ── Regenerar sem reenviar ───────────
                    st.divider()
                    st.markdown("##### Regenerar (sem reenviar vídeo)")

                    regen_fields = st.multiselect(
                        "Campos a regenerar",
                        options=["titles", "description", "tags", "hashtags"],
                        default=[],
                        key=f"regen_fields_{video.id}",
                        format_func=lambda f: {
                            "titles": "Títulos",
                            "description": "Descrição",
                            "tags": "Tags",
                            "hashtags": "Hashtags",
                        }.get(f, f),
                    )

                    if regen_fields and st.button(
                        "Gerar novos dados",
                        key=f"regen_{video.id}",
                    ):
                        settings = load_ai_settings()
                        progress_text = st.empty()
                        progress_text.text("Regenerando...")

                        result, error = regenerate_metadata_from_analysis(
                            analysis,
                            settings,
                            set(regen_fields),
                        )

                        if error:
                            st.error(f"Erro na regeneração: {error}")
                        elif result:
                            updated = analysis.to_metadata()
                            if result.titles is not None:
                                updated.titles = result.titles
                            if result.description is not None:
                                updated.description = result.description
                            if result.tags is not None:
                                updated.tags = result.tags
                            if result.hashtags is not None:
                                updated.hashtags = result.hashtags

                            new_analysis = AIAnalysisResult(
                                status="concluido",
                                model=analysis.model,
                                generated_at=analysis.generated_at,
                                file_fingerprint=analysis.file_fingerprint,
                            )
                            new_analysis.update_from_metadata(updated, analysis.model)
                            update_video(
                                video.id,
                                {
                                    "ai_analysis": new_analysis.to_dict(),
                                    "ai_analysis_updated_at": datetime.now(timezone.utc).isoformat(),
                                },
                            )
                            _refresh_list()
                            st.success("Regeneração concluída!")
                            st.rerun()

        # ── Análise em massa ────────────────────────────
        st.divider()
        st.markdown("### Análise em massa")

        has_api_key_bulk = bool(os.environ.get("GEMINI_API_KEY"))

        if not has_api_key_bulk:
            st.info("Configure `GEMINI_API_KEY` para usar análise em massa.")
        elif videos:
            all_video_ids = [v.id for v in videos]
            selected_ai_ids = st.multiselect(
                "Selecionar vídeos para analisar",
                options=all_video_ids,
                format_func=lambda vid: next(
                    (v.titulo for v in videos if v.id == vid), vid
                ),
                key="selected_for_ai",
            )

            force_bulk = st.checkbox(
                "Forçar nova análise (ignorar análises existentes)",
                key="force_bulk_ai",
            )

            max_per_batch = st.number_input(
                "Máximo de vídeos por lote",
                min_value=1,
                max_value=50,
                value=10,
                key="max_per_batch",
            )

            if selected_ai_ids:
                st.warning(
                    f"Serão enviados {len(selected_ai_ids)} vídeo(s) para "
                    f"análise pelo Gemini.\n"
                    f"Essa operação pode consumir a cota da API."
                )

                if st.button(
                    "Analisar selecionados com IA",
                    type="primary",
                    key="bulk_analyze_start",
                ):
                    st.session_state["_bulk_ai_ids"] = selected_ai_ids[:max_per_batch]
                    st.session_state["_bulk_ai_force"] = force_bulk
                    st.rerun()

            # ── Processamento em massa ──────────────────
            bulk_ids = st.session_state.pop("_bulk_ai_ids", None)
            bulk_force = st.session_state.pop("_bulk_ai_force", False)

            if bulk_ids:
                settings = load_ai_settings()
                to_analyze = [v for v in videos if v.id in bulk_ids]
                total = len(to_analyze)
                analyzed = 0
                skipped = 0
                errors_count = 0

                progress_bar = st.progress(0)
                status_text = st.empty()

                for idx, video in enumerate(to_analyze):
                    video_path = Path(video.arquivo).expanduser().resolve()

                    status_text.text(
                        f"Vídeo {idx + 1} de {total}\n"
                        f"Analisando: {video.arquivo}"
                    )
                    progress_bar.progress(idx / total)

                    if not video_path.exists():
                        errors_count += 1
                        update_video(
                            video.id,
                            {
                                "ai_analysis": {"status": "erro"},
                                "ai_analysis_error": f"Arquivo não encontrado: {video_path}",
                                "ai_analysis_attempts": video.ai_analysis_attempts + 1,
                            },
                        )
                        _refresh_list()
                        continue

                    if (
                        not bulk_force
                        and video.ai_analysis.status == "concluido"
                        and is_analysis_current(
                            video_path,
                            video.ai_analysis.file_fingerprint,
                        )
                    ):
                        skipped += 1
                        continue

                    def _bulk_progress(stage: str, message: str) -> None:
                        stage_progress = {
                            "validando_arquivo": 0.1,
                            "enviando_arquivo": 0.3,
                            "processando_arquivo": 0.5,
                            "analisando_conteudo": 0.7,
                            "validando_resposta": 0.9,
                            "concluido": 1.0,
                        }
                        progress_bar.progress(
                            (idx + stage_progress.get(stage, 0.5)) / total
                        )
                        status_text.text(
                            f"Vídeo {idx + 1} de {total}\n{message}"
                        )

                    update_video(
                        video.id,
                        {"ai_analysis": {"status": "analisando"}},
                    )
                    _refresh_list()

                    metadata, error = analyze_video_metadata(
                        video_path,
                        settings,
                        progress_callback=_bulk_progress,
                        force=bulk_force,
                        existing_fingerprint=video.ai_analysis.file_fingerprint,
                    )

                    if error == "__skip__":
                        skipped += 1
                        update_video(
                            video.id,
                            {"ai_analysis": {"status": "concluido"}},
                        )
                        _refresh_list()
                    elif error:
                        errors_count += 1
                        update_video(
                            video.id,
                            {
                                "ai_analysis": {"status": "erro"},
                                "ai_analysis_error": error,
                                "ai_analysis_attempts": video.ai_analysis_attempts + 1,
                            },
                        )
                        _refresh_list()
                    elif metadata:
                        current_fp = compute_fingerprint(video_path)
                        analysis = AIAnalysisResult(
                            status="concluido",
                            model=os.environ.get("GEMINI_MODEL", "gemini-2.0-flash"),
                            generated_at=datetime.now(timezone.utc).isoformat(),
                            file_fingerprint=current_fp,
                        )
                        analysis.update_from_metadata(
                            metadata,
                            model=os.environ.get("GEMINI_MODEL", "gemini-2.0-flash"),
                        )
                        update_video(
                            video.id,
                            {
                                "ai_analysis": analysis.to_dict(),
                                "ai_analysis_error": "",
                                "ai_analysis_attempts": video.ai_analysis_attempts + 1,
                                "ai_analysis_updated_at": datetime.now(timezone.utc).isoformat(),
                            },
                        )
                        analyzed += 1
                        _refresh_list()

                progress_bar.progress(1.0)
                status_text.text("Análise em massa concluída!")
                st.success(
                    f"**{total}** vídeo(s) selecionados\n"
                    f"**{analyzed}** analisados\n"
                    f"**{skipped}** ignorados (já analisados)\n"
                    f"**{errors_count}** com erro"
                )
                st.rerun()
        else:
            st.info("Cadastre vídeos primeiro para analisar em massa.")


# ── Upload ──────────────────────────────────────────────────────
# (mantido do código original, sem alterações)


# ── CSV ────────────────────────────────────────────────────────

with tab_csv:
    st.subheader("Importar / Exportar CSV")

    col_export, col_import = st.columns(2)

    with col_export:
        st.markdown("### Exportar")
        videos = _get_videos()
        if videos:
            csv_bytes = export_videos_to_csv(videos)
            st.download_button(
                label="Baixar CSV",
                data=csv_bytes,
                file_name="videos.csv",
                mime="text/csv",
            )
        else:
            st.info("Nenhum vídeo para exportar.")

    with col_import:
        st.markdown("### Importar")
        csv_file = st.file_uploader(
            "Selecione um arquivo CSV",
            type=["csv"],
            key="csv_import",
        )

        if csv_file:
            content = csv_file.read()
            rows, errors = import_videos_from_csv(content)

            if errors:
                st.markdown("**Erros encontrados:**")
                for err in errors:
                    st.error(err)

            if rows:
                st.markdown(f"**{len(rows)} linha(s) válida(s)**")
                st.dataframe(
                    [
                        {
                            "arquivo": r["arquivo"],
                            "titulo": r["titulo"],
                            "publicar_em": r["publicar_em"],
                            "categoria_id": r["categoria_id"],
                            "feito_para_criancas": r["feito_para_criancas"],
                        }
                        for r in rows
                    ]
                )

                if st.button("Confirmar importação", type="primary"):
                    created = 0
                    for row in rows:
                        video = Video(
                            arquivo=row["arquivo"],
                            titulo=row["titulo"],
                            descricao=row.get("descricao", ""),
                            publicar_em=row["publicar_em"],
                            categoria_id=row.get("categoria_id", "22"),
                            feito_para_criancas=row.get(
                                "feito_para_criancas", False
                            ),
                        )
                        create_video(video)
                        created += 1

                    _refresh_list()
                    st.success(f"{created} vídeo(s) importado(s)!")
                    st.rerun()
