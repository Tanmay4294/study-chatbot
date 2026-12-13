import io
import wave
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.audio import podcast, Script, audio_key, directory
from app.providers.speech import Espeak, FakeSpeech, PocketSphinx, SpeechError, wav
from app.routers import voice
from app.settings import settings
from worker import audio
from test_library import account, upload, ready


def test_script_and_cache_identity():
    args = ["owner", "a passage", "host", "v1"]
    key = audio_key(*args)
    assert key == audio_key(*args)
    for i in range(4):
        changed = args.copy()
        changed[i] += "different"
        assert audio_key(*changed) != key
    invalid = {"speaker": "host", "text": "Which paper?", "chunk_ids": []}
    with pytest.raises(ValidationError):
        Script(turns=[invalid] * 4)


def test_generated_podcast_evidence(monkeypatch):
    row = SimpleNamespace(id=uuid4(), text="The lecture covers energy.")
    monkeypatch.setattr(settings, "llm_provider", "openai")

    def generated(system, payload, schema):
        return schema(
            turns=[
                {"speaker": speaker, "text": row.text, "chunk_ids": [source]}
                for speaker in ("host", "analyst", "host", "analyst")
            ]
        )

    source = row.id
    monkeypatch.setattr("app.audio.structured", generated)
    assert len(podcast("Lecture", [row])) == 4
    source = uuid4()
    with pytest.raises(ValueError, match="evidence"):
        podcast("Lecture", [row])


def test_real_local_providers():
    speech = Espeak()
    data = speech.synthesize("What time is it now?", "host")
    assert data != speech.synthesize("What time is it now?", "analyst")
    assert PocketSphinx().transcribe(data).strip()
    with pytest.raises(SpeechError):
        PocketSphinx().transcribe(b"invalid audio")


def test_audio_job_lifecycle(monkeypatch):
    client, owner = account()
    other, _ = account()
    doc = upload(
        client, "lecture.txt", b"The lecture describes energy storage."
    ).json()["document_id"]
    ready(client, doc)
    monkeypatch.setattr(voice, "enqueue", lambda job: None)

    class CountingSpeech(FakeSpeech):
        def __init__(self):
            self.calls = []
            self.hook = None

        def synthesize(self, text, voice):
            self.calls.append(text)
            if self.hook:
                self.hook()
            n = len(self.calls)
            return wav(bytes([n, 0]) * n * 1000)

    provider = CountingSpeech()
    monkeypatch.setattr(audio, "synthesizer", lambda: provider)
    body = {"kind": "podcast", "source_id": doc}
    assert other.post("/voice/jobs", json=body).status_code == 404
    monkeypatch.setattr(settings, "daily_tts_chars", 1)
    assert client.post("/voice/jobs", json=body).status_code == 429
    assert not directory(owner).exists()
    monkeypatch.setattr(settings, "daily_tts_chars", 50000)
    job = client.post("/voice/jobs", json=body).json()
    endpoint = "/voice/jobs/" + job["id"]
    assert len(job["script"]) == 4 and all(t["chunk_ids"] for t in job["script"])

    def fail_third():
        if len(provider.calls) == 3:
            raise RuntimeError("simulated failure")

    provider.hook = fail_third
    audio.render(job["id"])
    assert client.get(endpoint).json()["segments_done"] == 2
    assert client.get(endpoint).json()["status"] == "failed"
    provider.hook = None
    assert client.post(endpoint + "/retry").status_code == 200
    audio.render(job["id"])
    assert provider.calls == [job["script"][i]["text"] for i in (0, 1, 2, 2, 3)]
    with wave.open(
        io.BytesIO(client.get(endpoint + "/audio.wav").content), "rb"
    ) as stream:
        assert stream.readframes(stream.getnframes()) == b"".join(
            bytes([n, 0]) * n * 1000 for n in (1, 2, 4, 5)
        )
    assert client.get(endpoint).json()["ends"][-1] == 0.5
    for path in ("", "/audio.wav"):
        assert other.get(endpoint + path).status_code == 404
    assert other.post(endpoint + "/retry").status_code == 404
    assert other.get("/voice/jobs").json() == []
    # A fresh model version forces new segments. Cancel while the first is in flight.
    provider.model = "fake-v2"
    next_job = client.post("/voice/jobs", json=body).json()["id"]
    provider.hook = lambda: client.post("/voice/jobs/" + next_job + "/cancel")
    audio.render(next_job)
    assert (
        len(provider.calls) == 6
        and client.get("/voice/jobs/" + next_job).json()["status"] == "cancelled"
    )
    provider.hook = None
    monkeypatch.setattr(settings, "audio_max_seconds", 1)
    provider.synthesize = lambda text, voice: wav(bytes(48002))
    assert client.post("/voice/jobs/" + next_job + "/retry").is_success
    audio.render(next_job)
    failed = client.get("/voice/jobs/" + next_job).json()
    assert failed["status"] == "failed" and "duration" in failed["error"]
