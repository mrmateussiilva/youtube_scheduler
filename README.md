# YouTube Scheduler

Agendador de vídeos para o YouTube com interface Streamlit e análise por IA (Gemini).

Cadastre vídeos, defina datas de publicação, analise conteúdo com IA para gerar metadados e envie para o YouTube com agendamento automático via OAuth 2.0.

## Estrutura

```
youtube_scheduler/
├── app.py                          # Interface Streamlit
├── pyproject.toml                  # Dependências e configuração
├── README.md
├── .gitignore
├── .env.example                    # Exemplo de variáveis de ambiente
├── data/
│   ├── videos.json                 # Banco de dados principal (JSON)
│   ├── ai_settings.json            # Configurações da IA
│   └── videos.example.json         # Exemplo
├── credentials/
│   ├── client_secret.json          # OAuth Client ID (não versionar)
│   ├── client_secret.example.json  # Exemplo
│   └── token.json                  # Token OAuth (não versionar)
├── tests/
│   └── test_ai_integration.py      # Testes unitários
└── src/
    └── youtube_scheduler/
        ├── __init__.py
        ├── models.py               # Modelos de dados (Video, AI, etc)
        ├── storage.py              # Persistência em JSON
        ├── csv_service.py          # Importação/exportação CSV
        ├── youtube_client.py       # Autenticação OAuth 2.0
        ├── scheduler.py            # Upload e agendamento
        ├── ai_client.py            # Comunicação com Gemini API
        ├── metadata_generator.py   # Geração de metadados via IA
        └── utils.py                # Utilitários gerais
```

## Instalação

```bash
uv sync
```

## Configuração

### Gemini API (análise por IA)

1. Acesse o [Google AI Studio](https://aistudio.google.com/apikey)
2. Crie uma API Key
3. Crie um arquivo `.env` na raiz do projeto:

```env
GEMINI_API_KEY=sua-chave-aqui
GEMINI_MODEL=gemini-2.0-flash
```

O modelo é opcional. O padrão é `gemini-2.0-flash`.

### YouTube API (upload e agendamento)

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

Na primeira autenticação com o YouTube, o navegador abrirá para solicitar permissões ao Google.

## Análise por IA

### Configuração

Na aba "Configuração da IA", configure:

- Nome e descrição do canal
- Público-alvo e tipo de conteúdo
- Idioma e tom desejado
- Quantidade de títulos a gerar (3-10)
- Instruções adicionais

### Análise individual

Na listagem de vídeos, expanda um vídeo e clique em "Analisar vídeo com IA". O sistema:

1. Valida o arquivo
2. Envia o vídeo ao Gemini
3. Aguarda o processamento
4. Recebe metadados estruturados
5. Valida a resposta
6. Salva no registro do vídeo

Após a análise, você pode:

- **Selecionar título** entre as sugestões
- **Editar e aplicar descrição**
- **Aplicar tags e hashtags**
- **Aplicar todos os metadados** de uma vez
- **Regenerar campos específicos** sem reenviar o vídeo

### Análise em massa

Na listagem, selecione vários vídeos e clique em "Analisar selecionados com IA". O processamento é sequencial.

### Evitar reanálise

O sistema calcula um fingerprint do arquivo (caminho + tamanho + data de modificação). Se o arquivo não mudou, a análise existente é preservada.

### Regeneração sem reenviar

Após a primeira análise multimodal, é possível gerar novos títulos, descrições ou tags usando apenas o resumo já gerado, sem enviar o vídeo novamente.

## Formato do CSV

Colunas aceitas:

```csv
arquivo,titulo,descricao,publicar_em,categoria_id,feito_para_criancas
```

Exemplo:

```csv
arquivo,titulo,descricao,publicar_em,categoria_id,feito_para_criancas
/home/user/videos/video1.mp4,Titulo do Video,Descricao,2026-07-20T18:00:00-03:00,22,false
```

Colunas obrigatórias: `arquivo`, `titulo`, `publicar_em`.

## Limitações da API do YouTube

- Limite de 100 uploads por dia (podendo ser diferente por projeto)
- Título máximo de 100 caracteres
- Descrição máxima de 5000 caracteres
- A data de publicação deve ser no futuro
- O vídeo é enviado como privado e publicado na data agendada

## Limitações da API do Gemini

- A cota da API é limitada (verifique seu plano)
- Videos grandes podem demorar para processar
- A análise pode conter erros — revise sempre antes de publicar
- Formatos suportados: MP4, MOV, AVI, MKV, WebM, FLV, WMV, 3GP

## Tratamento de arquivos remotos

Todo vídeo enviado ao Gemini é automaticamente excluído da Files API após a análise, mesmo em caso de erro.

## Consumo de cota

A análise de cada vídeo consome tokens da API do Gemini. Videos maiores consomem mais tokens. Configure o "Máximo de vídeos por lote" para controlar o consumo.

## Testes

```bash
uv run pytest tests/ -v
```

Os testes não chamam a API real do Gemini. Eles validam:

- Validação de modelos
- Construção de prompts
- Geração de fingerprints
- Detecção de análise desatualizada
- Persistência de configurações
- Comportamento quando a API key está ausente

## Aviso de segurança

Nunca versione os seguintes arquivos:

- `credentials/client_secret.json`
- `credentials/token.json`
- `data/videos.json`
- `data/ai_settings.json`
- `.env`

O `.gitignore` já está configurado para ignorar esses arquivos.

## Aviso importante

A IA pode cometer erros. revise todos os metadados gerados antes de publicar. O sistema é uma ferramenta de auxílio, não substitui o julgamento humano.
