from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import streamlit as st

from youtube_scheduler.csv_service import (
    CSV_COLUMNS,
    export_videos_to_csv,
    import_videos_from_csv,
)
from youtube_scheduler.models import Video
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
    save_videos,
    update_video,
)
from youtube_scheduler.utils import generate_title_from_filename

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

tab_manual, tab_bulk, tab_list, tab_csv = st.tabs(
    ["Cadastro manual", "Cadastro em massa", "Listagem", "CSV"]
)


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

            with st.expander(
                f"{icon} {video.titulo} — {video.status.upper()}"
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
                    st.markdown(f"**ID interno:** `{video.id}`")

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

        # ── Ações em lote ──────────────────────────────
        st.divider()
        st.markdown("### Ações")

        pending = [v for v in videos if v.status == "pendente"]
        errored = [v for v in videos if v.status == "erro"]

        col_send, col_retry = st.columns(2)

        with col_send:
            if pending:
                st.markdown(f"**{len(pending)} vídeo(s) pendente(s)**")
                if st.button("Enviar todos os pendentes", type="primary"):
                    st.session_state["_bulk_upload"] = True

            if videos:
                selected_ids = st.multiselect(
                    "Selecionar vídeos para enviar",
                    options=[v.id for v in videos if v.status in ("pendente", "erro")],
                    format_func=lambda vid: next(
                        (v.titulo for v in videos if v.id == vid), vid
                    ),
                    key="selected_for_upload",
                )

                if selected_ids and st.button("Enviar selecionados"):
                    st.session_state["_selected_upload"] = selected_ids

        with col_retry:
            if errored:
                st.markdown(f"**{len(errored)} vídeo(s) com erro**")
                if st.button("Tentar novamente os com erro"):
                    st.session_state["_retry_upload"] = True

        # ── Processamento de upload ─────────────────────
        upload_list: list[Video] = []

        if st.session_state.get("_bulk_upload"):
            upload_list = pending
            st.session_state["_bulk_upload"] = False
        elif st.session_state.get("_retry_upload"):
            upload_list = errored
            st.session_state["_retry_upload"] = False
        elif st.session_state.get("_selected_upload"):
            ids = st.session_state.pop("_selected_upload")
            upload_list = [v for v in videos if v.id in ids]

        if upload_list:
            st.divider()
            st.markdown(f"### Enviando {len(upload_list)} vídeo(s)...")

            youtube = None
            try:
                from youtube_scheduler.youtube_client import (
                    get_youtube_client,
                )

                youtube = get_youtube_client()
            except FileNotFoundError as e:
                st.error(str(e))
            except Exception as e:
                st.error(f"Erro ao autenticar: {e}")

            if youtube:
                progress_bar = st.progress(0)
                status_text = st.empty()
                total = len(upload_list)

                for idx, video in enumerate(upload_list):
                    status_text.text(
                        f"[{idx + 1}/{total}] Enviando: {video.titulo}"
                    )
                    progress_bar.progress(idx / total)

                    update_video(video.id, {"status": "enviando"})
                    _refresh_list()

                    try:
                        video_id = upload_and_schedule_video(
                            youtube,
                            video,
                            progress_callback=lambda pct: progress_bar.progress(
                                (idx + pct / 100) / total
                            ),
                        )
                        update_video(
                            video.id,
                            {
                                "status": "agendado",
                                "youtube_video_id": video_id,
                                "erro": "",
                            },
                        )
                        _refresh_list()
                        st.success(
                            f"✓ {video.titulo} → ID: {video_id}"
                        )

                    except (
                        VideoFileNotFoundError,
                        VideoAlreadyScheduledError,
                        UploadError,
                    ) as e:
                        update_video(
                            video.id,
                            {"status": "erro", "erro": str(e)},
                        )
                        _refresh_list()
                        st.warning(
                            f"✗ {video.titulo}: {e}"
                        )

                    except Exception as e:
                        update_video(
                            video.id,
                            {"status": "erro", "erro": str(e)},
                        )
                        _refresh_list()
                        st.warning(
                            f"✗ {video.titulo}: {e}"
                        )

                progress_bar.progress(1.0)
                status_text.text("Envio concluído!")
                st.rerun()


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
