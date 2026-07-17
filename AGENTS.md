# AGENTS.md — YouTube Scheduler

Guia para agentes de IA que trabalham neste projeto. Leia antes de fazer qualquer alteração.

---

## O que é o projeto

Aplicação desktop com Streamlit para agendar e gerenciar uploads de vídeos para o YouTube, com integração ao Google Gemini para análise de conteúdo e geração automática de metadados (títulos, descrições, tags).

## Stack

- **Python 3.13** com `uv` como gerenciador de dependências
- **Streamlit** para interface web
- **google-genai** (SDK oficial) para integração com Gemini
- **google-api-python-client** para upload no YouTube via OAuth 2.0
- **Persistência** em JSON local (nenhum banco SQL)
- **pytest** para testes

## Comandos essenciais

```bash
# Instalar dependências
uv sync

# Executar aplicação
uv run streamlit run app.py

# Rodar testes
uv run pytest tests/ -v
```

## Estrutura de diretórios

```
youtube_scheduler/
├── app.py                          # Interface Streamlit (TUDO aqui)
├── pyproject.toml                  # Dependências, hatch build
├── .env                            # GEMINI_API_KEY, GEMINI_MODEL (não versionar)
├── .env.example                    # Exemplo sem chaves
├── data/
│   ├── videos.json                 # Banco de dados principal
│   └── ai_settings.json            # Configurações da IA
├── credentials/
│   ├── client_secret.json          # OAuth YouTube (tipo Desktop)
│   └── token.json                  # Token OAuth (auto-gerado)
├── tests/
│   └── test_ai_integration.py      # 33 testes unitários
└── src/youtube_scheduler/
    ├── __init__.py
    ├── models.py                   # Video, AIAnalysisResult, GeneratedVideoMetadata, etc
    ├── storage.py                  # CRUD JSON + ai_settings
    ├── csv_service.py              # Import/export CSV
    ├── youtube_client.py           # OAuth YouTube
    ├── scheduler.py                # Upload e agendamento
    ├── ai_client.py                # Gemini API (upload, cleanup, structured output)
    ├── metadata_generator.py       # Prompts, fingerprints, regeneração
    └── utils.py                    # Título de filename, parser boolean
```

## Arquivos que NÃO devem ser versionados

- `.env` — API keys
- `credentials/client_secret.json` — credenciais OAuth
- `credentials/token.json` — token OAuth
- `data/videos.json` — dados do usuário
- `data/ai_settings.json` — configurações da IA
- `video_teste.mp4` — arquivo de teste

## Arquitetura e responsabilidades

### `app.py` — Interface
- Contém toda a UI Streamlit (5 abas)
- Coordena ações do usuário
- NÃO contém lógica de negócio pura
- Abas: Cadastro manual, Cadastro em massa, Listagem, CSV, Configuração da IA

### `models.py` — Modelos de dados
- Usa `dataclasses` (NÃO Pydantic)
- `Video` — registro principal com campos `ai_analysis`, `ai_analysis_error`, `ai_analysis_attempts`, `ai_analysis_updated_at`
- `AIAnalysisResult` — resultado da análise do Gemini
- `GeneratedVideoMetadata` — metadados gerados (com `validate()`)
- `MetadataGenerationContext` — configuração do canal/audiência
- `PartialGeneratedMetadata` — para regeneração seletiva
- Sempre implementar `to_dict()` e `from_dict()` nos dataclasses

### `storage.py` — Persistência
- CRUD genérico para `videos.json` com atomic write (tempfile + rename)
- `load_ai_settings()` / `save_ai_settings()` para `ai_settings.json`
- Funções: `list_videos`, `get_video`, `create_video`, `update_video`, `delete_video`, `save_videos`

### `ai_client.py` — Gemini API
- `GeminiClient` — classe principal
- `upload_video()` → Files API
- `wait_until_ready()` → poll até ACTIVE
- `generate_structured_content()` → response com schema JSON
- `delete_file()` → cleanup automático
- `analyze_video()` → operaçao de alto nível com finally para cleanup
- Exceções: `GeminiConfigurationError`, `GeminiUploadError`, `GeminiProcessingError`, `GeminiResponseError`, `VideoAnalysisTimeoutError`

### `metadata_generator.py` — Geração
- `analyze_video_metadata()` → analise multimodal completa
- `regenerate_metadata_from_analysis()` → regenera por texto sem reenviar vídeo
- `compute_fingerprint()` → SHA256 de path+size+mtime
- `is_analysis_current()` → compara fingerprint
- `ProgressCallback` = `Callable[[str, str], None]` (stage, message)

### `scheduler.py` — Upload YouTube
- `upload_and_schedule_video()` → upload resumível + agendamento
- Não acessa JSON nem CSV diretamente

### `csv_service.py` — CSV
- `export_videos_to_csv()` → bytes para download
- `import_videos_from_csv()` → (rows, errors)
- CSV é formato de troco, NÃO fonte primária

## Variáveis de ambiente

```env
GEMINI_API_KEY=          # Obrigatória para análise IA
GEMINI_MODEL=            # Opcional, padrão: gemini-2.0-flash
```

O `.env` é carregado automaticamente no início do `app.py` com um parser simples.

## Modelo Gemini

- SDK: `google-genai` (NÃO `google-generativeai`)
- Import: `from google import genai`
- Modelo padrão: `gemini-2.0-flash` (configurável via env)
- Structured output com `response_mime_type="application/json"` e `response_schema=dict`

## Fingerprint de vídeos

```python
hashlib.sha256(f"{path}|{size}|{mtime_ns}".encode()).hexdigest()[:32]
```

Usado para evitar reanálise de vídeos que não mudaram.

## Estados de análise IA

```
nao_analisado → analisando → concluido
                         ↘ erro
concluido → desatualizado (se arquivo mudou)
```

## Regras importantes

1. **NÃO reescrever** código funcional sem motivo claro
2. **NÃO usar Pydantic** — o projeto usa dataclasses
3. **NÃO acoplar** Gemini ao upload do YouTube
4. **NÃO aplicar** sugestões da IA automaticamente
5. **NÃO publicar** vídeos automaticamente após análise
6. **NÃO paralelizar** uploads ou análises (versão atual é sequencial)
7. **NÃO adicionar** dependências sem necessidade clara
8. **Manter** código explícito e fácil de depurar
9. **Validar** sempre a resposta do Gemini com o modelo local antes de confiar
10. **Limpar** arquivos remotos do Gemini em `finally`

## Testes

- Localização: `tests/test_ai_integration.py`
- 33 testes cobrindo: validação de modelos, prompts, fingerprints, persistência, mocks do GeminiClient
- NÃO fazem chamadas reais à API
- Rodar com: `uv run pytest tests/ -v`

## Histórico de commits

1. `20673ae` — feat: implementação inicial do youtube scheduler com Streamlit
2. `0408f88` — feat: adicionar integração com Gemini para análise de vídeos

## Pontos pendentes / melhorias futuras

- Modelos de teste de upload YouTube (mock da API)
- Testes de integração com Streamlit
- Suporte a mais formatos de vídeo no Gemini
- Interface para excluir análises
- Exportar dados de análise em CSV
- Rate limiting para análises em massa
