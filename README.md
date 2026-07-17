# YouTube Scheduler

Agendador simples de vídeos para o YouTube com interface Streamlit.

Cadastre vídeos, defina datas de publicação e envie para o YouTube com agendamento automático via OAuth 2.0.

## Estrutura

```
youtube_scheduler/
├── app.py                          # Interface Streamlit
├── pyproject.toml                  # Dependências e configuração
├── README.md
├── .gitignore
├── data/
│   ├── videos.json                 # Banco de dados principal (JSON)
│   └── videos.example.json         # Exemplo
├── credentials/
│   ├── client_secret.json          # OAuth Client ID (não versionar)
│   ├── client_secret.example.json  # Exemplo
│   └── token.json                  # Token OAuth (não versionar)
└── src/
    └── youtube_scheduler/
        ├── __init__.py
        ├── models.py               # Modelo de dados (Video)
        ├── storage.py              # Persistência em JSON
        ├── csv_service.py          # Importação/exportação CSV
        ├── youtube_client.py       # Autenticação OAuth 2.0
        ├── scheduler.py            # Upload e agendamento
        └── utils.py                # Utilitários gerais
```

## Instalação

```bash
uv sync
```

## Configuração no Google Cloud

1. Acesse o [Google Cloud Console](https://console.cloud.google.com/)
2. Crie um projeto ou selecione um existente
3. Ative a **YouTube Data API v3** em "APIs & Services" > "Library"
4. Vá em "APIs & Services" > "Credentials"
5. Clique em "Create Credentials" > "OAuth client ID"
6. Escolha o tipo **Desktop app**
7. Baixe o arquivo JSON gerado
8. Salve como `credentials/client_secret.json`

**IMPORTANTE:** O Client ID deve ser do tipo **Desktop app**, não Web Application.

## Execução

```bash
uv run streamlit run app.py
```

A aplicação abrirá no navegador em `http://localhost:8501`.

Na primeira autenticação, o navegador abrirá para solicitar permissões ao Google.

## Formato do CSV

Colunas aceitas no CSV:

```csv
arquivo,titulo,descricao,publicar_em,categoria_id,feito_para_criancas
```

Exemplo:

```csv
arquivo,titulo,descricao,publicar_em,categoria_id,feito_para_criancas
/home/user/videos/video1.mp4,Titulo do Video,Descricao,2026-07-20T18:00:00-03:00,22,false
```

Colunas obrigatórias: `arquivo`, `titulo`, `publicar_em`.

O campo `publicar_em` deve usar formato ISO 8601 com timezone (ex: `2026-07-20T18:00:00-03:00`).

## Limitações da API do YouTube

- Limite de 100 uploads por dia (podendo ser diferente por projeto)
- Título máximo de 100 caracteres
- Descrição máxima de 5000 caracteres
- A data de publicação deve ser no futuro
- O vídeo é enviado como privado e publicado na data agendada
- Uploads grandes podem demorar dependendo da conexão

## Aviso de segurança

Nunca versione os seguintes arquivos:

- `credentials/client_secret.json`
- `credentials/token.json`
- `data/videos.json`

O `.gitignore` já está configurado para ignorar esses arquivos.
