import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import google_api as google
import main

PAYLOAD = {
    "channel": "music",
    "drive_file_id": "file_123",
    "title": "Teste",
    "description": "",
    "tags": ["um", "dois"],
    "category_id": "22",
    "made_for_kids": False,
    "contains_synthetic_media": True,
    "idempotency_key": "job-1",
}
WHEN = "2099-05-10T12:00:00-03:00"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("API_TOKEN", "test")
    monkeypatch.setattr(main, "DATA", tmp_path / "data")
    monkeypatch.setattr(google, "TOKENS", tmp_path / "credentials")
    monkeypatch.setattr(google.time, "sleep", lambda _: None)
    channels = google.TOKENS / "channels"
    channels.mkdir(parents=True)
    (channels / "music.json").write_text('{"channel_id":"UC1"}')
    monkeypatch.setattr(main, "worker", lambda stop: stop.wait())
    with TestClient(main.app, headers={"Authorization": "Bearer test"}) as api:
        yield api


def submit(client, **changes):
    response = client.post("/upload", json=PAYLOAD | changes)
    assert response.status_code == 202, response.text
    return response.json()["id"]


def read(job_id):
    with closing(main.database()) as db:
        return db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()


def test_api(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/channels").json() == {"music": "UC1"}
    assert client.get("/jobs/missing").status_code == 404
    client.headers.clear()
    for url in ["/health", "/channels", "/jobs/1"]:
        assert client.get(url).status_code == 401
    assert client.post("/upload", json=PAYLOAD).status_code == 401


@pytest.mark.parametrize(
    "changes",
    [
        {"publish_at": "2000-01-01T00:00:00Z"},
        {"publish_at": "2099-01-01T00:00:00"},
        {"publish_at": WHEN, "privacy": "unlisted"},
        {"publish_at": WHEN, "privacy": "public"},
        {"drive_file_id": "https://example.org"},
        {"thumbnail_file_id": "../x"},
        {"channel": "missing"},
        {"tags": ["a" * 501]},
        {"title": " "},
        {"description": "á" * 2501},
        {"made_for_kids": 1},
        {"contains_synthetic_media": "true"},
        {"category_id": 22},
        {"privacy": "other"},
        {"idempotency_key": ""},
        {"extra": 1},
        {"drive_file_id": None},
    ],
)
def test_reject(client, changes):
    assert client.post("/upload", json=PAYLOAD | changes).status_code == 422


def test_duplicate(client):
    with ThreadPoolExecutor(4) as pool:
        ids = list(pool.map(lambda _: submit(client, publish_at=WHEN), range(8)))
    assert len(set(ids)) == 1
    assert (
        json.loads(read(ids[0])["payload"])["publish_at"] == "2099-05-10T15:00:00+00:00"
    )
    assert (
        submit(client, publish_at="2099-05-10T15:00:00Z", privacy="private") == ids[0]
    )
    assert client.post("/upload", json=PAYLOAD).status_code == 409


def remote(upload="processed", processing="succeeded", **status):
    return {
        "items": [
            {
                "status": {
                    "privacyStatus": "private",
                    "uploadStatus": upload,
                    **status,
                },
                "processingDetails": {"processingStatus": processing},
            }
        ]
    }


@pytest.fixture
def youtube(monkeypatch):
    api = Mock()
    monkeypatch.setattr(google, "youtube", lambda channel, expected: api)

    def fake_download(file_id, path, thumbnail=False):
        path.write_bytes(b"x")
        return "image/png" if thumbnail else "video/mp4"

    monkeypatch.setattr(google, "download", fake_download)
    api.videos().insert.return_value.next_chunk.side_effect = [
        TimeoutError(),
        (None, {"id": "abc"}),
    ]
    api.thumbnails().set.return_value.execute.return_value = {
        "items": [{"default": {"url": "https://example.invalid/t.jpg"}}]
    }
    api.videos().list.return_value.execute.return_value = remote()
    return api


@pytest.mark.parametrize(
    "privacy,when",
    [("private", WHEN), ("public", None), ("unlisted", None), ("private", None)],
)
def test_process(client, youtube, privacy, when):
    job_id = submit(client, privacy=privacy, publish_at=when, thumbnail_file_id="thumb")
    status = {"privacyStatus": privacy}
    if when:
        status["publishAt"] = "2099-05-10T15:00:00Z"
    youtube.videos().list.return_value.execute.return_value = remote(**status)
    main.process(read(job_id))
    job = client.get(f"/jobs/{job_id}").json()
    assert job["state"] == "done" and job["video_id"] == "abc"
    youtube.videos().insert.assert_called_once()
    sent = youtube.videos().insert.call_args.kwargs
    assert sent["media_body"].resumable()
    assert sent["body"]["status"] == dict(
        privacyStatus=privacy,
        selfDeclaredMadeForKids=False,
        containsSyntheticMedia=True,
        **({"publishAt": "2099-05-10T15:00:00+00:00"} if when else {}),
    )
    youtube.videos().list.assert_called_once_with(
        part="status,processingDetails", id="abc"
    )
    youtube.thumbnails().set.assert_called_once()
    assert not list(main.DATA.glob("job-*"))


@pytest.mark.parametrize("when", [None, "2099-05-10T15:00:01Z"])
def test_schedule_not_confirmed(client, youtube, when):
    job_id = submit(client, publish_at=WHEN)
    youtube.videos().list.return_value.execute.return_value = remote(publishAt=when)
    main.process(read(job_id))
    job = read(job_id)
    assert (job["state"], job["error"], job["video_id"]) == (
        "failed",
        "verification",
        "abc",
    )


def test_uncertain(client, youtube):
    job_id = submit(client)
    request = youtube.videos().insert.return_value
    request.next_chunk.side_effect = TimeoutError("secret")
    main.process(read(job_id))
    assert request.next_chunk.call_count == 3
    youtube.videos().insert.assert_called_once()
    main.initialize()
    assert read(job_id)["state"] == "uncertain"
    assert submit(client) == job_id
    assert "secret" not in client.get(f"/jobs/{job_id}").text


def test_restart(client, youtube):
    first, second, third = [submit(client, idempotency_key=str(i)) for i in range(3)]
    main.update(first, "downloading")
    main.update(second, "uploading")
    main.update(third, "verifying", video_id="abc")
    main.initialize()
    assert read(first)["state"] == "queued"
    assert read(second)["state"] == "uncertain"
    youtube.videos().list.return_value.execute.return_value = remote()
    main.process(read(third))
    assert read(third)["state"] == "done"
    youtube.videos().insert.assert_not_called()


def test_identity(client, monkeypatch):
    api = Mock()
    monkeypatch.setattr(google.Credentials, "from_authorized_user_info", Mock())
    monkeypatch.setattr(google, "build", lambda *a, **kw: api)
    api.channels().list.return_value.execute.return_value = {"items": [{"id": "UC2"}]}
    with pytest.raises(ValueError):
        google.youtube("music", "UC1")


@pytest.mark.parametrize(
    "size,free,success",
    [(3, 100, True), (4, 100, False), (3, 2, False), (2, 100, False)],
)
def test_stream(client, monkeypatch, size, free, success):
    session = Mock()
    session.get.return_value.json.return_value = {
        "size": str(size),
        "mimeType": "video/mp4",
    }
    stream = session.get.return_value.__enter__ = Mock(return_value=Mock())
    session.get.return_value.__exit__ = Mock(return_value=False)
    stream.return_value.iter_content.return_value = iter([b"a", b"bc"])
    from contextlib import nullcontext

    monkeypatch.setattr(google, "AuthorizedSession", lambda _: nullcontext(session))
    monkeypatch.setattr(google.Credentials, "from_authorized_user_file", Mock())
    monkeypatch.setattr(google, "MAX_VIDEO", 3)
    monkeypatch.setattr(google, "RESERVE", 1)
    monkeypatch.setattr(google.shutil, "disk_usage", lambda _: Mock(free=free))
    path = main.DATA / "video"
    if success:
        google.download("file", path)
        assert path.read_bytes() == b"abc"
        assert session.get.call_args.kwargs["stream"]
    else:
        with pytest.raises(ValueError):
            google.download("file", path)


def test_real_worker(tmp_path, monkeypatch, youtube):
    import time

    monkeypatch.setenv("API_TOKEN", "test")
    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(google, "channels", lambda: {"music": "UC1"})
    youtube.videos().insert.return_value.next_chunk.side_effect = [
        (None, {"id": "abc"}),
        (None, {"id": "def"}),
    ]
    youtube.videos().list.return_value.execute.side_effect = [
        remote("uploaded", "processing"),
        remote(),
    ]
    with TestClient(main.app, headers={"Authorization": "Bearer test"}) as api:
        ids = [submit(api, idempotency_key=str(i)) for i in range(2)]
        for _ in range(100):
            if read(ids[1])["state"] == "done":
                break
            time.sleep(0.02)
        assert [read(i)["video_id"] for i in ids] == ["abc", "def"]
        assert read(ids[0])["state"] == "processing"
        assert read(ids[1])["state"] == "done"


def test_resumable_protocol(client, tmp_path):
    from httplib2 import Response

    http = Mock(spec=["request"])
    http.request.side_effect = [
        (
            Response({"status": "200", "location": "https://example.invalid/session"}),
            b"",
        ),
        TimeoutError(),
        (Response({"status": "308", "range": "bytes=0-1"}), b""),
        (Response({"status": "201"}), b'{"id":"abc"}'),
    ]
    api = google.build("youtube", "v3", http=http, static_discovery=True)
    video = tmp_path / "sample"
    video.write_bytes(b"abcd")
    assert (
        google.upload(
            api,
            PAYLOAD | {"privacy": "private", "publish_at": None},
            video,
            "video/mp4",
        )
        == "abc"
    )
    calls = http.request.call_args_list
    assert len(calls) == 4
    assert calls[2].kwargs["headers"]["Content-Range"] == "bytes */4"
    assert calls[3].kwargs["headers"]["Content-Range"] == "bytes 2-3/4"


def test_refuse_existing_credential(client, monkeypatch):
    import sys

    target = google.TOKENS / "channels/music.json"
    original = target.read_bytes()
    monkeypatch.setattr(sys, "argv", ["google_api.py", "channel", "music", "UC2"])
    with pytest.raises(SystemExit):
        google.authorize()
    assert target.read_bytes() == original


@pytest.mark.parametrize(
    "upload,processing",
    [
        ("uploaded", "processing"),
        ("uploaded", "succeeded"),
        ("processed", "processing"),
        ("processed", None),
    ],
)
def test_processing_resume(client, youtube, upload, processing):
    job_id = submit(client, thumbnail_file_id="thumb")
    original = read(job_id)
    check = youtube.videos().list.return_value.execute

    def pending():
        assert read(job_id)["video_id"] == "abc"
        return remote(upload, processing)

    check.side_effect = pending
    main.process(original)
    pending_job = read(job_id)
    assert pending_job["state"] == "processing"
    assert pending_job["delay"] == 30
    youtube.thumbnails().set.assert_not_called()
    main.initialize()
    assert read(job_id)["deadline"] == pending_job["deadline"]
    assert read(job_id)["next_check"] == pending_job["next_check"]
    main.process(original)
    assert read(job_id)["delay"] == 60
    check.side_effect = None
    check.return_value = remote()
    main.process(original)
    assert read(job_id)["state"] == "done"
    youtube.videos().insert.assert_called_once()
    youtube.thumbnails().set.assert_called_once()


@pytest.mark.parametrize(
    "upload,processing,error",
    [
        ("rejected", "terminated", "upload_rejected"),
        ("failed", "failed", "upload_failed"),
        ("deleted", "terminated", "upload_deleted"),
        ("uploaded", "failed", "processing_failed"),
        ("uploaded", "terminated", "processing_terminated"),
    ],
)
def test_failed_processing(client, youtube, upload, processing, error):
    job_id = submit(client)
    youtube.videos().list.return_value.execute.return_value = remote(upload, processing)
    main.process(read(job_id))
    job = read(job_id)
    assert (job["state"], job["error"], job["video_id"]) == ("failed", error, "abc")


def test_timeout(client, youtube, monkeypatch):
    monkeypatch.setattr(main, "PROCESSING_TIMEOUT", 2)
    job_id = submit(client)
    youtube.videos().list.return_value.execute.return_value = {"items": []}
    main.process(read(job_id))
    job = read(job_id)
    assert job["next_check"] == job["deadline"]
    monkeypatch.setattr(main.time, "time", lambda: job["deadline"] + 1)
    main.initialize()
    main.process(job)
    assert read(job_id)["error"] == "processing_timeout"
    assert read(job_id)["video_id"] == "abc"
    assert submit(client) == job_id
    youtube.videos().insert.assert_called_once()


@pytest.mark.parametrize("response", [{}, {"items": []}, RuntimeError("token")])
def test_bad_thumbnail(client, youtube, response):
    job_id = submit(client, thumbnail_file_id="thumb")
    original = read(job_id)
    youtube.thumbnails().set.return_value.execute.side_effect = [response]
    main.process(original)
    main.initialize()
    main.process(original)
    job = read(job_id)
    assert (job["state"], job["error"], job["video_id"]) == (
        "failed",
        "thumbnail",
        "abc",
    )
    youtube.videos().insert.assert_called_once()


def test_persisted_id_never_reuploaded(client, youtube):
    job_id = submit(client)
    main.update(job_id, "uploading", video_id="existing")
    main.initialize()
    assert read(job_id)["state"] == "processing"
    main.process(read(job_id))
    youtube.videos().insert.assert_not_called()
    assert read(job_id)["state"] == "done"


def test_private_mismatch(client, youtube):
    job_id = submit(client)
    youtube.videos().list.return_value.execute.return_value = remote(
        privacyStatus="public"
    )
    main.process(read(job_id))
    assert read(job_id)["error"] == "verification"


def test_migrate_old_database(tmp_path, monkeypatch, youtube):
    monkeypatch.setattr(main, "DATA", tmp_path)
    with closing(main.database()) as db:
        db.execute("""CREATE TABLE jobs (
            id TEXT PRIMARY KEY, key TEXT UNIQUE NOT NULL, payload TEXT NOT NULL,
            channel_id TEXT NOT NULL, state TEXT NOT NULL, video_id TEXT,
            error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )""")
        db.execute(
            """INSERT INTO jobs VALUES
                      ('old','old',?,'UC1','verifying','existing',NULL,'t','t')""",
            (
                json.dumps(
                    PAYLOAD
                    | {
                        "privacy": "private",
                        "publish_at": None,
                        "thumbnail_file_id": None,
                    }
                ),
            ),
        )
    main.initialize()
    main.initialize()
    old = read("old")
    assert old["state"] == "processing" and old["deadline"] > 0
    main.process(old)
    assert read("old")["state"] == "done"
    youtube.videos().insert.assert_not_called()


@pytest.mark.parametrize(
    "responses,state,error",
    [
        # Recusa ao abrir a sessão: nada foi enviado.
        ([400], "failed", "upload_refused"),
        # Falha depois da sessão aberta: o resultado continua incerto.
        ([200, 400], "uncertain", "reconcile_upload"),
    ],
)
def test_upload_reason(client, monkeypatch, youtube, responses, state, error):
    from httplib2 import Response

    body = json.dumps(
        {"error": {"message": "secret", "errors": [{"reason": "uploadLimitExceeded"}]}}
    ).encode()
    http = Mock(spec=["request"])
    http.request.side_effect = [
        (Response({"status": str(code), "location": "https://example.invalid/s"}), body)
        for code in responses
    ]
    api = google.build("youtube", "v3", http=http, static_discovery=True)
    monkeypatch.setattr(google, "youtube", lambda *_: api)
    job_id = submit(client)
    main.process(read(job_id))
    job = read(job_id)
    assert (job["state"], job["error"], job["video_id"]) == (state, error, None)
    with closing(main.database()) as db:
        messages = [r["message"] for r in db.execute("SELECT message FROM events")]
    assert "youtube 400 uploadLimitExceeded" in messages
    assert not any("secret" in m or "example.invalid" in m for m in messages)
