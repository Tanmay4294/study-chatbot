import io
import subprocess
import wave
from typing import Protocol
from functools import lru_cache

from app.settings import settings

RATE = 24000


class SpeechError(ValueError):
    pass


class Transcriber(Protocol):
    def transcribe(self, recording: bytes) -> str: ...


class Synthesizer(Protocol):
    model: str

    def synthesize(self, text: str, voice: str) -> bytes: ...


def wav(pcm: bytes) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as stream:
        stream.setparams((1, 2, RATE, 0, "NONE", ""))
        stream.writeframes(pcm)
    return out.getvalue()


def decode(data, rate, seconds):
    try:
        run = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-protocol_whitelist",
                "pipe",
                "-i",
                "pipe:0",
                "-t",
                str(seconds + 1),
                "-ac",
                "1",
                "-ar",
                str(rate),
                "-f",
                "s16le",
                "pipe:1",
            ],
            input=data,
            capture_output=True,
            timeout=45,
        )
    except subprocess.TimeoutExpired as exc:
        raise SpeechError("Audio decoding timed out") from exc
    if run.returncode or not run.stdout:
        raise SpeechError("Unable to decode the audio recording")
    if len(run.stdout) > seconds * rate * 2:
        raise SpeechError("Audio duration limit exceeded")
    return run.stdout


class PocketSphinx:
    def transcribe(self, recording):
        from pocketsphinx import Decoder

        pcm = decode(recording, 16000, 120)
        decoder = Decoder()
        decoder.start_utt()
        decoder.process_raw(pcm, False, True)
        decoder.end_utt()
        hypothesis = decoder.hyp()
        if not hypothesis or not hypothesis.hypstr.strip():
            raise SpeechError("No speech recognized. Try again or type your question.")
        return hypothesis.hypstr


class Espeak:
    def __init__(self):
        self.model = (
            subprocess.check_output(["espeak-ng", "--version"], text=True).strip()
            + "/pcm24-v1"
        )

    def synthesize(self, text, voice):
        voice_id = {"host": "en-us+f3", "analyst": "en-us+m3"}[voice]
        data = subprocess.run(
            ["espeak-ng", "--stdout", "--stdin", "-v", voice_id],
            input=text.encode(),
            capture_output=True,
            check=True,
            timeout=60,
        ).stdout
        return wav(decode(data, RATE, settings.audio_max_seconds))


class FakeSpeech:
    model = "fake-silence-v1"

    def transcribe(self, recording):
        return "What about the lecture?"

    def synthesize(self, text, voice):
        return wav(bytes(RATE // 2))


def transcriber() -> Transcriber:
    return {"fake": FakeSpeech, "pocketsphinx": PocketSphinx}[settings.stt_provider]()


@lru_cache
def synthesizer() -> Synthesizer:
    return {"fake": FakeSpeech, "espeak": Espeak}[settings.tts_provider]()
