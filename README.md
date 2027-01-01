# YouTube Scheduler 2.0.0

O YouTube Scheduler recebe metadados e IDs privados do Google Drive pelo painel ou pela API HTTP. O worker baixa e envia um vídeo por vez. Com `publish_at`, o envio começa assim que o job chega à frente da fila e o YouTube assume a publicação no horário confirmado.

**Estado `done` significa processamento concluído.** Um vídeo privado ou agendado pode estar nesse estado. O painel só indica publicação depois de consultar o YouTube.

[Deploy](#deploy-com-docker-compose) · [Painel e OAuth](#acesso-administrativo-e-google) · [API](#api-de-integração) · [Recuperação](#falhas-e-recuperação) · [Testes](#testes-automatizados)

## Deploy com Docker Compose

Com Docker Compose disponível e `.env.v2` já configurado (inclusive as [variáveis de acesso](#variáveis-de-ambiente)), execute na raiz do repositório para iniciar ou atualizar o serviço.

```sh
docker compose up -d --build
```

Abra o endereço definido em `PUBLIC_URL` e confira o estado com `docker compose ps`. O indicador `healthy` confirma que a API autenticou a verificação, acessou a fila e encontrou o worker ativo. A autorização do Google é verificada separadamente.

### Primeira instalação em outro servidor

Em um checkout novo, prepare os diretórios antes de subir o container para evitar que o Docker os crie como root. Execute como o usuário que será dono dos dados. O exemplo gera um Bearer aleatório sem exibi-lo e preserva qualquer `.env.v2` existente. Preencha as variáveis do Google antes do último comando.

```bash
umask 077
mkdir -p credentials/v2/channels data/v2
if [ ! -e .env.v2 ]; then
  token=$(openssl rand -hex 32) &&
    { printf 'API_TOKEN=%s\n' "$token"; grep -v '^API_TOKEN=' .env.example; } > .env.v2
  unset token
fi
chmod 600 .env.v2
"${EDITOR:-nano}" .env.v2
docker compose up -d --build
```

Para migrar uma instalação existente, pare o processo antigo antes de iniciar o Compose e restaure `.env.v2`, `credentials/` e `data/v2/` com suas permissões originais. O banco guarda a fila, as preferências e as chaves de idempotência.

### Operação e persistência

O único serviço, `youtube-scheduler`, executa Python 3.13 e um worker Uvicorn. O processo escuta em `0.0.0.0:8082` dentro do container. A porta publicada no servidor é `127.0.0.1:8082`. O conector externo precisa alcançar essa porta no host. A política de reinício é `unless-stopped`.

- `./credentials` e `./data/v2` são volumes vinculados aos mesmos diretórios do host. Inclua ambos e `.env.v2` no backup. O banco e os arquivos privados permanecem no servidor ao recriar o container.
- O processo usa UID/GID 1000:1000, correspondentes ao proprietário neste servidor. Em outro host, preserve esse proprietário ou ajuste o usuário do Compose. Use 0700 nos diretórios e 0600 para chaves, banco e tokens. O sistema de arquivos da imagem é somente leitura.
- O Compose lê `.env.v2` ao criar o container. Além de `API_TOKEN` obrigatório e das [variáveis de acesso](#variáveis-de-ambiente), aceita `MAX_VIDEO_BYTES` (4294967296), `MIN_FREE_BYTES` (1073741824) e `PROCESSING_TIMEOUT_SECONDS` (7200). Os caminhos dos volumes são definidos no Compose.
- A rotação do Bearer pelo painel grava `data/v2/api-token.env` de forma atômica. Quando existe, esse arquivo tem prioridade sobre o token inicial de `.env.v2`, inclusive após recriar o container. Atualize os cofres de OpenBot e n8n por meio seguro. Não compartilhe saídas de inspeção que contenham variáveis de ambiente.

| Operação | Comando |
|---|---|
| Consultar o estado | `docker compose ps` |
| Acompanhar os logs | `docker compose logs --tail=50 -f` |
| Reiniciar sem reconstruir | `docker compose restart` |
| Aplicar alterações da imagem ou do ambiente | `docker compose up -d --build` |
| Parar e remover o container, mantendo os dados no host | `docker compose down` |

Prefira fazer manutenção com a fila ociosa. O Compose aguarda até 30 minutos pelo encerramento. Se uma transferência for interrompida antes da confirmação do ID, consulte [Falhas e recuperação](#falhas-e-recuperação).

## Acesso administrativo e Google

O painel usa **Continuar com Google** (OAuth 2.0 e OpenID Connect). São três autorizações independentes:

| Autorização | Quem autoriza | Escopos | Acesso offline | Onde fica |
|---|---|---|---|---|
| Login do painel | Administrador em `ADMIN_EMAILS` | `openid`, `userinfo.email`, `userinfo.profile` | Não | Sessão em memória |
| Google Drive | Conta com acesso aos vídeos | `drive.readonly` | Sim | `credentials/v2/drive.json` |
| Canal do YouTube | Conta dona de cada canal | `youtube.upload`, `youtube.readonly` e, se marcado, `youtube.force-ssl` | Sim | `credentials/v2/channels/<alias>.json` |

Drive e canais podem usar contas diferentes entre si e diferentes do administrador. Essas contas não precisam estar em `ADMIN_EMAILS`. Cada tela pede apenas os escopos daquela etapa, sem `include_granted_scopes`, para que um token não acumule permissões de outro.

### Variáveis de ambiente

Defina em `.env.v2` (modelo em [.env.example](.env.example)), sem aspas e sem espaços:

| Variável | Conteúdo |
|---|---|
| `GOOGLE_CLIENT_ID` | ID do cliente OAuth do tipo Aplicativo da Web |
| `GOOGLE_CLIENT_SECRET` | Chave secreta desse cliente |
| `PUBLIC_URL` | Origem do painel, sem caminho, por exemplo `https://youtube.corrigeja.com.br` |
| `ADMIN_EMAILS` | E-mails autorizados a administrar, separados por vírgula |

Se faltar alguma, a API Bearer e o worker continuam funcionando, mas o login fica desativado e o painel avisa. Depois de alterar, execute `docker compose up -d --build`.

### Google Cloud Console

1. Ative **Google Drive API** e **YouTube Data API v3** no projeto.
2. Em **Google Auth Platform**, configure a tela de consentimento e os escopos da tabela acima. Para contas externas, publique o app em produção. Em modo de teste, cadastre todas as contas como usuários de teste e espere que os tokens de Drive e YouTube expirem em sete dias. Escopos sensíveis ou restritos podem exibir o aviso de app não verificado.
3. Em **Clientes**, crie um cliente do tipo **Aplicativo da Web**.
4. Em **URIs de redirecionamento autorizados**, cadastre exatamente estas duas, sem barra final:

```text
https://youtube.corrigeja.com.br/auth/google/callback
https://youtube.corrigeja.com.br/oauth/google/callback
```

A primeira é o login e a segunda é a conexão do Drive e dos canais. Não é preciso cadastrar origens JavaScript. Com outro `PUBLIC_URL`, troque a origem e mantenha os caminhos. Para desenvolvimento, use `PUBLIC_URL=http://127.0.0.1:8082` e cadastre `http://127.0.0.1:8082/auth/google/callback` e `http://127.0.0.1:8082/oauth/google/callback`. HTTP é aceito somente em `127.0.0.1` ou `localhost`.

### Proxy e sessões

O painel responde em uma única origem, a de `PUBLIC_URL`. Com o domínio HTTPS, o túnel existente precisa preservar o cabeçalho `Host` e enviar `X-Forwarded-Proto: https`, e o painel deixa de responder em `127.0.0.1:8082`. Os quatro endpoints da API continuam disponíveis ali.

As sessões duram oito horas, usam cookie Secure, HttpOnly e SameSite=Lax e são encerradas ao reiniciar o serviço. Alterações exigem token CSRF e a origem correta. O login usa `state`, `nonce` e PKCE, e o ID Token tem assinatura, emissor, audiência, expiração e `email_verified` conferidos.

O primeiro login de cada e-mail grava o identificador Google `sub` no banco. Depois disso, outra conta com o mesmo e-mail é recusada. Para liberar um novo vínculo de forma intencional:

```sh
docker compose exec youtube-scheduler python -c "import main; main.database().execute('DELETE FROM admins WHERE email=?', ('voce@exemplo.com',))"
```

Use o e-mail em letras minúsculas. Para remover um administrador, retire-o de `ADMIN_EMAILS` e recrie o container.

### Conectar Drive e canais

Em Configurações, autorize o Drive. Em Canais, informe o alias e o ID real de cada canal e autorize com a conta dona dele. Marque a edição de agendamentos somente se for necessária. O calendário usa o fuso de São Paulo. A interface consulta o servidor a cada cinco segundos. O worker reconcilia vídeos em lotes de até 50 por minuto. O painel só mostra publicação efetiva após confirmar visibilidade pública e processamento no YouTube.

A CLI `python google_api.py` continua disponível para autorizações com cliente Desktop (`credentials/client_secret.json`) em máquina confiável com navegador.

### Migrar da chave administrativa

1. Acrescente as quatro variáveis ao `.env.v2`.
2. Cadastre as duas URIs no Google Cloud Console.
3. Execute `docker compose up -d --build` e entre com o Google.

Os tokens em `credentials/v2/` são preservados e não precisam ser refeitos. Cada um guarda o cliente que o emitiu, portanto **não exclua o cliente OAuth antigo** no console enquanto houver token dele. Os arquivos `data/v2/admin.key`, `credentials/v2/client.json` e `credentials/v2/web-client.json` deixam de ser usados. O envio do JSON do cliente pelo painel foi substituído pelas variáveis de ambiente.

## API de integração

OpenBot e n8n usam autenticação Bearer nos quatro endpoints, independente do login do painel. Sessões não dão acesso à API e o Bearer não dá acesso ao painel. Para executar os exemplos locais, carregue o token em Bash. A função passa o cabeçalho pela entrada padrão do curl para evitar que o segredo apareça nos argumentos do processo.

```bash
source .env.v2
if [[ -f data/v2/api-token.env ]]; then source data/v2/api-token.env; fi
BASE=http://127.0.0.1:8082
scheduler_api() {
  printf 'Authorization: Bearer %s\n' "$API_TOKEN" | curl -sS -H @- "$@"
}
```

### GET /health

```sh
scheduler_api "$BASE/health"
```

Retorna `{"status":"ok"}` ao conseguir ler a fila com o worker ativo. Não testa conectividade com o Google. Worker parado retorna 503.

### GET /channels

```sh
scheduler_api "$BASE/channels"
```

Lista os vínculos locais, por exemplo `{"principal":"UC..."}`. A verificação remota ocorre na autorização e no processamento.

### POST /upload

**Com IDs válidos, este exemplo envia um vídeo privado real.** Execute apenas com autorização. Para agendar uma publicação pública futura, mantenha `private` e inclua o campo `"publish_at": "2030-05-10T12:00:00-03:00"` com uma data futura.

```bash
scheduler_api -H 'Content-Type: application/json' "$BASE/upload" -d '{
  "channel": "principal",
  "drive_file_id": "ID_DO_VIDEO",
  "thumbnail_file_id": "ID_DA_IMAGEM",
  "title": "Episódio 42",
  "description": "Descrição do episódio.",
  "tags": ["série", "episódio"],
  "category_id": "22",
  "made_for_kids": false,
  "contains_synthetic_media": false,
  "privacy": "private",
  "idempotency_key": "principal-episodio-42"
}'
```

- JSON de até 64 KiB. Somente `thumbnail_file_id`, `privacy` e `publish_at` são opcionais. IDs do Drive aceitam letras ASCII, dígitos, hífen e sublinhado, até 256 caracteres. Use um vídeo com MIME video/* e, opcionalmente, JPEG ou PNG de até 2 MiB.
- O alias aceita os mesmos caracteres até 64. A chave aceita também ponto e dois-pontos, até 128 caracteres. Use uma chave estável por publicação em todo o serviço.
- Título de até 100 caracteres, descrição de até 5000 bytes UTF-8, tags como lista de strings com até 500 caracteres no total, contando separadores e aspas para espaços. A categoria é uma string numérica. Os dois indicadores são booleanos.
- Privacidade padrão `private`. Para envio imediato também há `public` e `unlisted`. Agendamento exige `private` e data futura com segundos e fuso explícito (Z ou ±HH:MM). O serviço converte para UTC. Reserve tempo para fila e transferência.
- HTTP 202 com `{"id":"..."}` após commit. Mesma chave com dados equivalentes devolve o mesmo ID, inclusive após reinício ou conclusão. Dados diferentes retornam 409. Autenticação inválida retorna 401, corpo grande 413 e dados inválidos 422.

### GET /jobs/{id}

```sh
JOB_ID=SUBSTITUA_PELO_ID_RECEBIDO
scheduler_api "$BASE/jobs/$JOB_ID"
```

Exemplo de resposta. ID desconhecido retorna 404.

```json
{
  "id": "f3bdf641107a41049b882b6f80bd609a",
  "channel_id": "UC...",
  "state": "done",
  "video_id": "abc123",
  "error": null,
  "created_at": "2030-05-09T15:00:00+00:00",
  "updated_at": "2030-05-09T15:03:21+00:00"
}
```

## Falhas e recuperação

| Estado | Ação |
|---|---|
| queued, downloading | Aguardar. Reinício recoloca downloads incompletos na fila |
| uploading | Upload em blocos de 8 MiB. A retomada usa a mesma sessão enquanto o processo está ativo |
| processing | ID persistido. A fila continua enquanto o YouTube processa o vídeo. O serviço retoma a consulta após reinício |
| done | YouTube retornou processed e succeeded. Privacidade, agenda e eventual thumbnail foram confirmadas |
| failed | Consulte error para identificar a etapa. Se houver video_id, confira o vídeo existente, inclusive quando falhar a thumbnail |
| failed com upload_refused | O YouTube recusou abrir o envio, nada foi transferido. O motivo aparece na linha do tempo e em `docker compose logs`. Corrija e use Tentar novamente no painel |
| cancelled | Cancelado antes do upload. A chave de idempotência permanece reservada |
| uncertain | Upload interrompido ou sem confirmação segura. Não há novo envio automático |

A primeira consulta ocorre logo após gravar o ID. Se o processamento estiver pendente, os intervalos são 30, 60, 120, 240 e depois 300 segundos, limitados pelo prazo. Um upload em andamento pode atrasar a próxima consulta. O prazo é verificado ao retomar o job. O erro processing_timeout preserva o ID e exige consulta ao Studio. Erros upload_rejected, upload_failed, upload_deleted, processing_failed e processing_terminated também encerram o job sem reenvio. A confirmação da imagem exige uma URL na resposta de thumbnails.set.

O download usa blocos de 1 MiB e verifica tamanho e espaço livre. Os temporários são descartados ao final da tentativa e sobras de interrupções são limpas na inicialização. Erros transitórios de rede e HTTP 408, 429, 500, 502, 503 e 504 têm até três tentativas por operação ou bloco, com esperas de 1 e 2 segundos.

Em caso de `uncertain`, confira o YouTube Studio do canal pelo título, horário e ID se disponível. Se existir, registre o ID no OpenBot e corrija a agenda ou imagem no Studio. Só solicite novo job com outra chave após confirmar ausência do vídeo. A reconciliação é manual. A chave original continua reservada. Preserve o banco e monitore o disco, pois o histórico não expira automaticamente. A fila JSON antiga não é importada.

## Testes automatizados

O deploy usa apenas Docker Compose. Para desenvolvimento com Python 3.13 e uv, execute a suíte na raiz do projeto.

```sh
uv run --locked pytest -q
```

Os testes de [fila e processamento](tests/test_service.py), [painel](tests/test_panel.py) e [login](tests/test_auth.py) usam SQLite temporário e respostas simuladas do Google. Eles cobrem, entre outros casos, reinicialização, prevenção de reenvios, sessões, CSRF e OAuth Web.

## Validação do agendamento

A suíte usa respostas simuladas. A conclusão exige [uploadStatus e processingStatus](https://developers.google.com/youtube/v3/docs/videos#processingDetails.processingStatus) finais. Em produção o serviço define [status.publishAt](https://developers.google.com/youtube/v3/docs/videos#status.publishAt) no envio e consulta [videos.list](https://developers.google.com/youtube/v3/docs/videos/list) pelo ID. Só confirma o agendamento quando a privacidade é privada e o instante retornado coincide com o solicitado. Ausência ou divergência resulta em `failed` com `error=verification`.

Para validar ao vivo, obtenha autorização explícita para upload e agendamento, use um canal de teste e uma data com ampla margem. Confira o ID, o estado final e a data no Studio. Remova a agenda antes do horário se a publicação pública não estiver autorizada. Consulte também as [restrições de projetos sem auditoria](https://developers.google.com/youtube/v3/docs/videos/insert).

O [teste privado](ops/test-private.sh) exige autorização explícita, um canal `principal` configurado e os IDs em `CHANNEL_ID` e `DRIVE_FILE_ID`. Ele usa o container em execução e realiza upload real apenas com o argumento `--autorizar-upload-privado`.
