"""Wrap `deskdive.exe run` with neural TTS replies (edge-tts) and mic echo-muting."""

from __future__ import annotations

import asyncio
import atexit
import codecs
import contextlib
import ctypes
import os
import queue
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import edge_tts

APP_DIR = Path(os.environ.get("LOCALAPPDATA", ".")) / "DeskDive"
DESKDIVE_EXE = Path(os.environ.get("DESKDIVE_EXE", str(APP_DIR / "bin" / "deskdive.exe")))
MICMUTE_EXE = Path(os.environ.get("DESKDIVE_MICMUTE_EXE", str(APP_DIR / "micmute.exe")))

TTS_VOICE = os.environ.get("DESKDIVE_TTS_VOICE", "ru-RU-SvetlanaNeural")
TTS_RATE = os.environ.get("DESKDIVE_TTS_RATE", "+6%")
TTS_MAX_CHARS = int(os.environ.get("DESKDIVE_TTS_MAX_CHARS", "450"))
GREETING = os.environ.get("DESKDIVE_TTS_GREETING", "Голос подключён.")
ECHO_TAIL_S = 0.40
IDLE_FLUSH_S = 1.2

STATE_FLUSH_RE = re.compile(
    r"^(Готово|Слушаю|Ready|Listening|Пауза|Paused|Остановлено|Stopped|Проверка|Reviewing)"
)
STOP_RE = re.compile(r"^(Остановлено|Stopped)")
LISTEN_RE = re.compile(r"^(Слушаю|Listening)$")
URL_RE = re.compile(r"https?://\S+")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")


def set_mic_mute(muted: bool) -> None:
    """Mute or unmute default Windows capture endpoint via micmute.exe."""
    if not MICMUTE_EXE.is_file():
        return
    cmd = "mute" if muted else "unmute"
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(
            [str(MICMUTE_EXE), cmd],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
            check=False,
        )


def clean_for_speech(text: str) -> str:
    """Strip markdown and URLs, collapse whitespace, and cap reply length."""
    cleaned = MD_LINK_RE.sub(r"\1", text)
    cleaned = URL_RE.sub("", cleaned)
    cleaned = re.sub(r"[`*_~#>]+", " ", cleaned)
    cleaned = re.sub(r"^\s*[-•*+]\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) <= TTS_MAX_CHARS:
        return cleaned
    cut = cleaned[:TTS_MAX_CHARS]
    for sep in (". ", "! ", "? ", "; ", ", ", " "):
        idx = cut.rfind(sep)
        if idx > TTS_MAX_CHARS // 2:
            return cut[: idx + (1 if sep[0] in ".!?" else 0)].strip()
    return cut.strip()


def _mci(cmd: str) -> int:
    return int(ctypes.windll.winmm.mciSendStringW(cmd, None, 0, 0))


def play_mp3(path: str) -> None:
    """Play an MP3 synchronously using built-in Windows MCI (winmm)."""
    alias = "ddtts"
    _mci(f"close {alias}")
    rc = _mci(f'open "{path}" type mpegvideo alias {alias}')
    if rc != 0:
        raise RuntimeError(f"mci open failed rc={rc}")
    try:
        rc = _mci(f"play {alias} wait")
        if rc != 0:
            raise RuntimeError(f"mci play failed rc={rc}")
    finally:
        _mci(f"close {alias}")


class TtsWorker:
    """Background queue synthesizing with edge-tts and playing with mic echo-mute."""

    def __init__(self) -> None:
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="deskdive-tts", daemon=True)
        self._thread.start()

    def say(self, text: str) -> None:
        cleaned = clean_for_speech(text)
        if cleaned:
            self._queue.put(cleaned)

    def stop(self) -> None:
        self._queue.put(None)
        self._thread.join(timeout=2.0)
        set_mic_mute(False)

    def _speak_one(self, text: str) -> None:
        fd, mp3_str = tempfile.mkstemp(prefix="ddtts_", suffix=".mp3")
        os.close(fd)
        mp3_path = Path(mp3_str)
        muted = False
        try:
            asyncio.run(
                edge_tts.Communicate(text, voice=TTS_VOICE, rate=TTS_RATE).save(mp3_str)
            )
            set_mic_mute(True)
            muted = True
            play_mp3(mp3_str)
            time.sleep(ECHO_TAIL_S)
        except Exception as exc:  # noqa: BLE001 - keep DeskDive alive on TTS errors
            sys.stderr.write(f"[tts] {exc}\n")
            sys.stderr.flush()
        finally:
            if muted:
                set_mic_mute(False)
            with contextlib.suppress(OSError):
                mp3_path.unlink()

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            self._speak_one(item)


class SessionRunner:
    """Supervise a single `deskdive.exe run` process and bridge its stdio."""

    def __init__(self, tts: TtsWorker) -> None:
        self.tts = tts
        self.greeted = False
        self.user_quit = False
        self._stopped_by_desk = False
        self._buf_lock = threading.Lock()
        self._reply_buf: list[str] = []
        self._last_out_ts = 0.0

    def _append_reply(self, text: str) -> None:
        sys.stdout.write(text)
        sys.stdout.flush()
        with self._buf_lock:
            self._reply_buf.append(text)
            self._last_out_ts = time.monotonic()

    def _flush_reply(self) -> None:
        with self._buf_lock:
            if not self._reply_buf:
                return
            text = "".join(self._reply_buf)
            self._reply_buf.clear()
        self.tts.say(text)

    def _pump_stdout(self, proc: subprocess.Popen[bytes]) -> None:
        if proc.stdout is None:
            return
        fd = proc.stdout.fileno()
        dec = codecs.getincrementaldecoder("utf-8")("replace")
        while True:
            chunk = os.read(fd, 256)
            if not chunk:
                tail = dec.decode(b"", final=True)
                if tail:
                    self._append_reply(tail)
                return
            text = dec.decode(chunk)
            if text:
                self._append_reply(text)

    def _pump_stderr(self, proc: subprocess.Popen[bytes]) -> None:
        if proc.stderr is None:
            return
        for raw_line in iter(proc.stderr.readline, b""):
            line = raw_line.decode("utf-8", "replace")
            sys.stderr.write(line)
            sys.stderr.flush()
            stripped = line.strip()
            if STATE_FLUSH_RE.match(stripped):
                self._flush_reply()
            if STOP_RE.match(stripped):
                self._stopped_by_desk = True
            if not self.greeted and LISTEN_RE.match(stripped):
                self.greeted = True
                if GREETING:
                    self.tts.say(GREETING)

    def _pump_stdin(self, proc: subprocess.Popen[bytes]) -> None:
        if proc.stdin is None:
            return
        with contextlib.suppress(OSError, ValueError):
            for line in sys.stdin:
                if line.strip().lower() in ("quit", "/quit", "/stop"):
                    self.user_quit = True
                if proc.poll() is not None:
                    break
                proc.stdin.write(line.encode("utf-8"))
                proc.stdin.flush()
                if self.user_quit:
                    break

    def _idle_watcher(self, proc: subprocess.Popen[bytes]) -> None:
        while proc.poll() is None:
            time.sleep(0.25)
            with self._buf_lock:
                due = (
                    bool(self._reply_buf)
                    and (time.monotonic() - self._last_out_ts) >= IDLE_FLUSH_S
                )
            if due:
                self._flush_reply()

    def run_once(self) -> int:
        self._stopped_by_desk = False
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        proc = subprocess.Popen(
            [str(DESKDIVE_EXE), "run"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        threads = [
            threading.Thread(target=self._pump_stdout, args=(proc,), daemon=True),
            threading.Thread(target=self._pump_stderr, args=(proc,), daemon=True),
            threading.Thread(target=self._pump_stdin, args=(proc,), daemon=True),
            threading.Thread(target=self._idle_watcher, args=(proc,), daemon=True),
        ]
        for th in threads:
            th.start()
        rc = proc.wait()
        for th in threads[:2]:
            th.join(timeout=1.5)
        self._flush_reply()
        return 0 if self._stopped_by_desk else rc


def main() -> int:
    atexit.register(set_mic_mute, False)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda _s, _f: (set_mic_mute(False), sys.exit(0)))

    tts = TtsWorker()
    runner = SessionRunner(tts)
    try:
        while True:
            rc = runner.run_once()
            if runner.user_quit or rc == 0:
                return rc
            sys.stderr.write(f"[wrapper] deskdive exited ({rc}), restarting...\n")
            sys.stderr.flush()
            time.sleep(1.0)
    finally:
        tts.stop()


if __name__ == "__main__":
    raise SystemExit(main())
