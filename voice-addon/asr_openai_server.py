"""Optional self-hosted OpenAI-compatible Whisper STT server for DeskDive.

Exposes:
  GET  / , /v1 , /health          -> {"ok": true}
  GET  /v1/models                 -> {"object": "list", "data": [{"id": "whisper-1", ...}]}
  POST /v1/audio/transcriptions   -> {"text": "..."}  (multipart/form-data WAV)

Example:
  python asr_openai_server.py --host 127.0.0.1 --port 8793 --device cuda --model large-v3-turbo
"""

from __future__ import annotations

import argparse
import io
import json
import threading
import time
import wave
from email.parser import BytesParser
from email.policy import default as email_policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import numpy as np
from faster_whisper import WhisperModel

RU_HALLUCINATION_MARKERS = (
    "субтитры",
    "dimatorzok",
    "продолжение следует",
    "спасибо за просмотр",
    "редактор субтитров",
    "корректор",
    "динамичная музыка",
    "веселая музыка",
    "весёлая музыка",
    "подписывайтесь на канал",
    "ставьте лайки",
)


class AppState:
    model: Any = None
    beam: int = 1
    default_lang: str = "ru"
    filter_ru_hallucinations: bool = True
    lock: threading.Lock = threading.Lock()


STATE = AppState()


def _is_hallucination(text: str, lang: str) -> bool:
    low = text.strip().lower()
    if not low:
        return True
    if STATE.filter_ru_hallucinations and lang == "ru":
        return any(marker in low for marker in RU_HALLUCINATION_MARKERS)
    return False


def _decode_wav_pcm16(wav_bytes: bytes) -> np.ndarray:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        sampwidth = wf.getsampwidth()
        if sampwidth != 2:
            raise ValueError(f"unsupported sample width: {sampwidth} bytes (expected 2)")
        channels = wf.getnchannels()
        sample_rate = wf.getframerate()
        frames = wf.readframes(wf.getnframes())
    if not frames:
        return np.zeros(0, dtype=np.float32)
    audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    if sample_rate != 16000 and len(audio) > 0:
        target_len = max(1, round(len(audio) * 16000.0 / sample_rate))
        audio = np.interp(
            np.linspace(0, len(audio) - 1, target_len),
            np.arange(len(audio)),
            audio,
        ).astype(np.float32)
    return audio


def _parse_multipart(content_type: str, raw: bytes) -> tuple[bytes | None, str]:
    msg = BytesParser(policy=email_policy).parsebytes(
        b"Content-Type: " + content_type.encode("latin-1") + b"\r\n\r\n" + raw
    )
    if not msg.is_multipart():
        raise ValueError("request body is not multipart/form-data")
    file_bytes: bytes | None = None
    language = STATE.default_lang
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        raw_payload = part.get_payload(decode=True)
        payload = raw_payload if isinstance(raw_payload, bytes) else b""
        if name == "file":
            file_bytes = payload
        elif name == "language":
            val = payload.decode("utf-8", "replace").strip()
            if val:
                language = val.split("-")[0].lower()
    return file_bytes, language


def _normalize_audio(audio: np.ndarray) -> np.ndarray:
    if len(audio):
        peak = float(np.max(np.abs(audio)))
        if 0.01 < peak < 0.40:
            audio = np.clip(audio * min(0.65 / peak, 8.0), -1.0, 1.0).astype(np.float32)
    return audio


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = self.path.split("?")[0]
        if path in ("/", "/v1", "/health"):
            self._send_json(200, {"ok": True})
            return
        if path == "/v1/models":
            self._send_json(
                200,
                {"object": "list", "data": [{"id": "whisper-1", "object": "model"}]},
            )
            return
        self.send_error(404)

    def do_POST(self) -> None:
        path = self.path.split("?")[0]
        if path not in ("/v1/audio/transcriptions", "/audio/transcriptions"):
            self.send_error(404)
            return
        try:
            content_type = self.headers.get("Content-Type") or ""
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                self._send_json(400, {"error": {"message": "empty request body"}})
                return
            raw = self.rfile.read(n)
            wav_bytes, lang = _parse_multipart(content_type, raw)
            if not wav_bytes:
                self._send_json(400, {"error": {"message": "missing 'file' field"}})
                return
            audio = _decode_wav_pcm16(wav_bytes)
        except (ValueError, wave.Error, OSError) as exc:
            self._send_json(400, {"error": {"message": str(exc)}})
            return

        audio_s = round(len(audio) / 16000, 2)
        peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
        if len(audio) == 0 or peak < 0.005:
            print(f"stt: silence audio_s={audio_s} peak={peak:.4f}", flush=True)
            self._send_json(200, {"text": ""})
            return

        t0 = time.perf_counter()
        audio = _normalize_audio(audio)
        with STATE.lock:
            segs, _ = STATE.model.transcribe(
                audio,
                language=lang,
                beam_size=STATE.beam,
                vad_filter=False,
                no_speech_threshold=0.6,
                condition_on_previous_text=False,
                initial_prompt=None,
            )
            raw_text = " ".join(s.text for s in segs).strip()
        filtered = _is_hallucination(raw_text, lang)
        text = "" if filtered else raw_text
        took_s = time.perf_counter() - t0
        print(
            f"stt: lang={lang} audio_s={audio_s} peak={peak:.3f} took_s={took_s:.2f} text={text!r}",
            flush=True,
        )
        self._send_json(200, {"text": text})


def main() -> int:
    ap = argparse.ArgumentParser(description="OpenAI-compatible faster-whisper server")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8793)
    ap.add_argument("--device", default="cpu", choices=("cpu", "cuda"))
    ap.add_argument("--compute", default="int8")
    ap.add_argument("--model", default="large-v3-turbo")
    ap.add_argument("--language", default="ru")
    ap.add_argument("--beam", type=int, default=0)
    ap.add_argument("--threads", type=int, default=0)
    args = ap.parse_args()

    STATE.default_lang = args.language
    STATE.beam = args.beam or (2 if args.device == "cuda" else 1)
    kw: dict[str, Any] = {"device": args.device, "compute_type": args.compute}
    if args.threads:
        kw["cpu_threads"] = args.threads
    elif args.device == "cpu":
        kw["cpu_threads"] = 8

    t0 = time.perf_counter()
    STATE.model = WhisperModel(args.model, **kw)
    warmup = np.zeros(16000, dtype=np.float32)
    list(STATE.model.transcribe(warmup, language=args.language, beam_size=1)[0])
    print(
        f"asr-openai-server: model={args.model} device={args.device} compute={args.compute} "
        f"beam={STATE.beam} load={time.perf_counter() - t0:.1f}s http://{args.host}:{args.port}",
        flush=True,
    )
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
