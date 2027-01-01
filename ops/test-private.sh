#!/usr/bin/env bash
set -euo pipefail
if [[ ${1:-} != --autorizar-upload-privado ]]; then
  echo 'Upload bloqueado. Requer autorização explícita.' >&2
  exit 2
fi
: "${CHANNEL_ID:?Defina CHANNEL_ID}" "${DRIVE_FILE_ID:?Defina DRIVE_FILE_ID}"
export CHANNEL_ID DRIVE_FILE_ID
docker compose exec -T -e CHANNEL_ID -e DRIVE_FILE_ID youtube-scheduler python - <<'PY'
import os, time, logging
import requests
import google_api
from main import integration_token

logging.disable(logging.CRITICAL)
channel = os.environ["CHANNEL_ID"]
file_id = os.environ["DRIVE_FILE_ID"]
base = "http://127.0.0.1:8082"
session = requests.Session()
session.trust_env = False
session.headers["Authorization"] = "Bearer " + integration_token()
def call(path, payload=None):
    r = session.request("GET" if payload is None else "POST", base+path,
                        json=payload, timeout=15, allow_redirects=False)
    if r.status_code != (200 if payload is None else 202):
        raise SystemExit(f"{path} HTTP {r.status_code}")
    return r.json()

if call("/channels").get("principal") != channel:
    raise SystemExit("Canal divergente")
try:
    youtube = google_api.youtube("principal",channel)
except Exception:
    raise SystemExit("Identidade Google não confirmada") from None
payload = dict(channel="principal",drive_file_id=file_id, title="Homologação privada",
               description="Teste operacional",tags=[],category_id="22",
               made_for_kids=False,contains_synthetic_media=False,privacy="private",
               idempotency_key="homologacao-privada-v1")
job = call("/upload",payload)["id"]
print("Job",job,flush=True)
deadline = time.monotonic()+1800
while time.monotonic() < deadline:
    result=call("/jobs/"+job)
    if result["state"] in ("uncertain","failed"):
        raise SystemExit(str(result))
    if result["state"] == "done":
        video = result["video_id"]
        try:
            items=youtube.videos().list(part="status,processingDetails,snippet",id=video).execute()["items"]
        except Exception:
            raise SystemExit("Falha na consulta ao YouTube") from None
        if items:
            item=items[0]
            status=item["status"]
            if (item["snippet"]["channelId"] != channel or status["privacyStatus"] != "private"
                or status.get("publishAt")):
                raise SystemExit("Verifique imediatamente a visibilidade no Studio")
            state=item.get("processingDetails",{}).get("processingStatus")
            if state in ("failed","terminated") or status["uploadStatus"] in ("failed","rejected","deleted"):
                raise SystemExit("Processamento falhou")
            if state=="succeeded" and status["uploadStatus"]=="processed":
                print(video,"private processed succeeded")
                break
    time.sleep(10)
else:
    raise SystemExit("Tempo esgotado. Confira o job e o Studio antes de qualquer reenvio.")
PY
