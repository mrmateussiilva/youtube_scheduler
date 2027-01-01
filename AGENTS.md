# YouTube Scheduler 2.0.0

Microserviço HTTP consumido pelo OpenBot. Python 3.13, uv, FastAPI, um processo Uvicorn e SQLite nativo.

- Mantenha dois módulos de produção. `main.py` contém API, validação explícita, SQLite e worker sequencial. `google_api.py` contém OAuth, CLI, Drive e YouTube.
- Preserve as credenciais existentes. Nunca versione ou registre tokens, arquivos de ambiente, dados locais e vídeos.
- Mantenha o ID do canal associado ao job e confira a identidade antes do envio. Não aceite URLs externas nem altere as permissões do Drive.
- Persista antes de retornar 202. Preserve idempotência e reconcilie resultados incertos antes de qualquer reenvio. Verifique o horário devolvido pelo YouTube.
- Não faça uploads reais ou publicações sem autorização. Use mocks e diretórios temporários nos testes.
- Evite dependências e abstrações desnecessárias. Não utilize modelos Pydantic na aplicação.

Execute `uv sync --locked` e `uv run --locked pytest -q`. Consulte README.md para configuração e operação.
