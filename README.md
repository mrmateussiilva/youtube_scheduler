# YouTube Scheduler 2.0.0

O YouTube Scheduler recebe metadados e IDs privados do Google Drive pelo painel ou pela API HTTP. O worker baixa e envia um vídeo por vez. Com `publish_at`, o envio começa assim que o job chega à frente da fila e o YouTube assume a publicação no horário confirmado.

**Estado `done` significa processamento concluído.** Um vídeo privado ou agendado pode estar nesse estado. O painel só indica publicação depois de consultar o YouTube.

[Deploy](#deploy-com-docker-compose) · [Painel e OAuth](#acesso-administrativo-e-google) · [API](#api-de-integração) · [Recuperação](#falhas-e-recuperação) · [Testes](#testes-automatizados)

## Deploy com Docker Compose

Com Docker Compose disponível e `.env.v2` já configurado, execute na raiz do repositório para iniciar ou atualizar o serviço.

```sh
docker compose up -d --build
```

Abra [http://127.0.0.1:8082/](http://127.0.0.1:8082/) e confira o estado com `docker compose ps`. O indicador `healthy` confirma que a API autenticou a verificação, acessou a fila e encontrou o worker ativo. A autorização do Google é verificada separadamente.

### Primeira instalação em outro servidor

Em um checkout novo, prepare os diretórios antes de subir o container para evitar que o Docker os crie como root. Execute como o usuário que será dono dos dados. O exemplo gera um Bearer aleatório sem exibi-lo e preserva qualquer `.env.v2` existente.

```bash
umask 077
mkdir -p credentials/v2/channels data/v2
if [ ! -e .env.v2 ]; then
  token=$(openssl rand -hex 32) && printf 'API_TOKEN=%s\n' "$token" > .env.v2
  unset token
fi
chmod 600 .env.v2
docker compose up -d --build
```

Para migrar uma instalação existente, pare o processo antigo antes de iniciar o Compose e restaure `.env.v2`, `credentials/` e `data/v2/` com suas permissões originais. O banco guarda a fila, as preferências e as chaves de idempotência.

### Operação e persistência

O único serviço, `youtube-scheduler`, executa Python 3.13 e um worker Uvicorn. O processo escuta em `0.0.0.0:8082` dentro do container. A porta publicada no servidor é `127.0.0.1:8082`. O conector externo precisa alcançar essa porta no host. A política de reinício é `unless-stopped`.

- `./credentials` e `./data/v2` são volumes vinculados aos mesmos diretórios do host. Inclua ambos e `.env.v2` no backup. O banco e os arquivos privados permanecem no servidor ao recriar o container.
- O processo usa UID/GID 1000:1000, correspondentes ao proprietário neste servidor. Em outro host, preserve esse proprietário ou ajuste o usuário do Compose. Use 0700 nos diretórios e 0600 para chaves, banco e tokens. O sistema de arquivos da imagem é somente leitura.
- O Compose lê `.env.v2` ao criar o container. Além de `API_TOKEN` obrigatório, aceita `MAX_VIDEO_BYTES` (4294967296), `MIN_FREE_BYTES` (1073741824) e `PROCESSING_TIMEOUT_SECONDS` (7200). Os caminhos dos volumes são definidos no Compose.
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

Abra [o painel local](http://127.0.0.1:8082/) no servidor. Quando o domínio estiver encaminhado para a porta local, use [o painel HTTPS](https://youtube.corrigeja.com.br/). O host externo deve ser preservado com `X-Forwarded-Proto: https`. Cada origem usa sessão própria de oito horas com cookie Secure, HttpOnly e SameSite=Lax. Reiniciar encerra as sessões. A chave administrativa fica em `data/v2/admin.key`. É independente do Bearer. Para copiar na sessão gráfica local sem imprimi-la, use `xclip -selection clipboard < data/v2/admin.key`.

1. Ative Google Drive API e YouTube Data API v3 no projeto Google. Para evitar a expiração semanal de tokens em aplicativos externos, verifique se o consentimento está em produção.
2. Em `127.0.0.1`, o cliente Desktop atual aceita o retorno `http://127.0.0.1:8082/`. Em HTTPS use um cliente OAuth do tipo **Aplicativo da Web** com URI de redirecionamento exata `https://youtube.corrigeja.com.br/`, incluindo a barra final. Importe o JSON em Configurações na própria origem HTTPS. Ele fica em `credentials/v2/web-client.json`, separado dos clientes locais. A CLI original continua disponível para autorizações Desktop realizadas em máquina confiável com navegador.
3. Em Configurações, autorize o Drive com uma conta dedicada que possa ler os arquivos. Em Canais, confirme o alias e ID real de cada canal. A aplicação usa PKCE, estado vinculado à sessão e verificação do canal. Os tokens são comuns ao serviço. O fluxo padrão usa `drive.readonly`, `youtube.upload` e `youtube.readonly`. Habilite `youtube.force-ssl` somente se precisar editar horários no YouTube.
4. O calendário usa o fuso de São Paulo. A interface consulta o servidor a cada cinco segundos. O worker reconcilia vídeos em lotes de até 50 por minuto. O painel só mostra publicação efetiva após confirmar visibilidade pública e processamento no YouTube.

## API de integração

OpenBot e n8n usam autenticação Bearer nos quatro endpoints. Para executar os exemplos locais, carregue o token em Bash. A função passa o cabeçalho pela entrada padrão do curl para evitar que o segredo apareça nos argumentos do processo.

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

Os testes de [fila e processamento](tests/test_service.py) e [painel e autenticação](tests/test_panel.py) usam SQLite temporário e respostas simuladas do Google. Eles cobrem, entre outros casos, reinicialização, prevenção de reenvios, sessões, CSRF e OAuth Web.

## Validação do agendamento

A suíte usa respostas simuladas. A conclusão exige [uploadStatus e processingStatus](https://developers.google.com/youtube/v3/docs/videos#processingDetails.processingStatus) finais. Em produção o serviço define [status.publishAt](https://developers.google.com/youtube/v3/docs/videos#status.publishAt) no envio e consulta [videos.list](https://developers.google.com/youtube/v3/docs/videos/list) pelo ID. Só confirma o agendamento quando a privacidade é privada e o instante retornado coincide com o solicitado. Ausência ou divergência resulta em `failed` com `error=verification`.

Para validar ao vivo, obtenha autorização explícita para upload e agendamento, use um canal de teste e uma data com ampla margem. Confira o ID, o estado final e a data no Studio. Remova a agenda antes do horário se a publicação pública não estiver autorizada. Consulte também as [restrições de projetos sem auditoria](https://developers.google.com/youtube/v3/docs/videos/insert).

O [teste privado](ops/test-private.sh) exige autorização explícita, um canal `principal` configurado e os IDs em `CHANNEL_ID` e `DRIVE_FILE_ID`. Ele usa o container em execução e realiza upload real apenas com o argumento `--autorizar-upload-privado`.
