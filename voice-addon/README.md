# Voice Replies Addon (`voice-addon/`)

Lightweight zero-CUDA voice reply layer on top of stock **`DeskDive` `v0.4.2`**:

- **Neural voice replies (`edge-tts`)**: reads every short reply from `deskdive run` aloud with natural speech (default `ru-RU-SvetlanaNeural`; switchable to `ru-RU-DmitryNeural`, `en-US-JennyNeural`, etc.).
- **Automatic mic echo-muting (`micmute.cs`)**: mutes the default Windows capture endpoint via Core Audio COM while speaking (+`0.40s` tail) so DeskDive never hears itself.
- **Pinned always-on-top console (`start-deskdive-pinned.ps1`)**: keeps the clean UTF-8 console visible in the bottom-right corner clear of the top-right HUD pill, with one-click Desktop shortcut support (`-CreateShortcut`).
- **Optional self-hosted Whisper STT (`asr_openai_server.py`)**: drop-in OpenAI-compatible `/v1/audio/transcriptions` server built on `faster-whisper` with silence guard and Russian hallucination filtering.

## Quick Start (Windows)

1. Install DeskDive `v0.4.2` to `%LOCALAPPDATA%\DeskDive\bin\deskdive.exe` and configure `~/.config/deskdive/deskdive.toml` (see [`deskdive.voice.example.toml`](deskdive.voice.example.toml)).
2. Copy `deskdive_voice.py`, `micmute.cs`, and `start-deskdive-pinned.ps1` to `%LOCALAPPDATA%\DeskDive\`.
3. Create an isolated Python venv with `edge-tts`:
   ```powershell
   uv venv "$env:LOCALAPPDATA\DeskDive\tts-venv"
   uv pip install --python "$env:LOCALAPPDATA\DeskDive\tts-venv\Scripts\python.exe" edge-tts
   ```
4. Launch (compiles `micmute.exe` automatically via built-in `csc.exe` on first run):
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\DeskDive\start-deskdive-pinned.ps1"
   ```
5. Optional Desktop shortcut:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\DeskDive\start-deskdive-pinned.ps1" -CreateShortcut
   ```

## Environment Variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `DESKDIVE_TTS_VOICE` | `ru-RU-SvetlanaNeural` | Any `edge-tts` voice (e.g. `ru-RU-DmitryNeural`, `en-US-JennyNeural`) |
| `DESKDIVE_TTS_RATE` | `+6%` | Speech rate offset |
| `DESKDIVE_TTS_MAX_CHARS` | `450` | Cap spoken text length cleanly at sentence boundary |
| `DESKDIVE_TTS_GREETING` | `Голос подключён.` | Optional startup phrase (set empty to disable) |
| `DESKDIVE_EXE` | `%LOCALAPPDATA%\DeskDive\bin\deskdive.exe` | Override path to `deskdive.exe` |

## Optional Self-Hosted Whisper STT

```sh
pip install faster-whisper numpy
python voice-addon/asr_openai_server.py --host 127.0.0.1 --port 8793 --device cuda --model large-v3-turbo --language ru
```

Then point `[providers.whisper]` in `deskdive.toml` to `http://127.0.0.1:8793/v1` with `kind = "openai-transcribe"` and `model = "whisper-1"`.

---

## Быстрый старт (RU)

Надстройка поверх стокового **DeskDive `v0.4.2`**: добавляет **живые нейросетевые голосовые ответы** (`edge-tts`), автоматически **мьютит микрофон** на время озвучки (`micmute.cs`, защита от эха) и закрепляет чистую UTF-8 консоль поверх всех окон в правом нижнем углу (`start-deskdive-pinned.ps1`). Для локального распознавания речи в комплекте идёт опциональный OpenAI-совместимый сервер `asr_openai_server.py` (`faster-whisper`).

Шаги: скопировать `deskdive_voice.py`, `micmute.cs` и `start-deskdive-pinned.ps1` в `%LOCALAPPDATA%\DeskDive\`, поставить `edge-tts` в `%LOCALAPPDATA%\DeskDive\tts-venv`, запустить `start-deskdive-pinned.ps1` (ярлык на рабочий стол создаётся флагом `-CreateShortcut`).
