# Voice / Text-to-Speech (Pocket TTS only)

QuizForge uses **Pocket TTS** for every read-aloud feature: AI Tutor “Read
reply”, Mock Oral prompts, flashcard/exam read-aloud, Visual Tutor narration,
OTranslator playback, and podcast episodes. There is **no browser
`speechSynthesis` fallback** — if Pocket TTS is stopped, voice buttons show an
unavailable message instead of speaking with device voices.

## How it runs

- Pocket TTS (https://github.com/kyutai-labs/pocket-tts) runs on CPU beside
  QuizForge on the port right after it:
  - QuizForge `:8000` → Pocket TTS `:8001` (default)
  - dev package QuizForge `:3001` → Pocket TTS `:3002`
- `./run.sh` starts it automatically on that paired port when a `pocket-tts`
  command, Python module (`python -m pocket_tts`), project/user local binary,
  `uvx`/`uv` (pinned to the CPU index), or `POCKET_TTS_BIN` is available, and
  stops it with the app. Log: `data/logs/pocket-tts.log`.
- `POCKET_TTS_URL=off` disables server voices (read-aloud becomes unavailable).
  An explicit `POCKET_TTS_URL` uses an external Pocket TTS server instead.
- `GET /api/v1/tts/voices` only lists Pocket voices while its `/health` endpoint
  answers (short cached probe), so dead voices never appear.
- `POST /api/v1/tts/speak` rate-limits requests, validates the voice against
  `POCKET_TTS_VOICES`, proxies to Pocket TTS `/tts`, and returns WAV audio.
- The Settings → Appearance → Voice dropdown is populated exclusively from the
  Pocket TTS voice catalogue. The default voice is the server's default
  (English, usually `alba`).

## Install Pocket TTS (CPU)

On Linux, plain `pip install pocket-tts` pulls the multi-GB CUDA wheels. Use
the CPU index (~200 MB instead of roughly 3 GB). Also pin `tokenizers<1`:
tokenizers 1.x removed `Tokenizer.get_vocab_size()`, which pocket-tts 4.x
still calls when loading its model.

```bash
python3 -m pip install pocket-tts "tokenizers<1" --extra-index-url https://download.pytorch.org/whl/cpu
```

To run without installing (requires `uv`), pass the same index to `uvx`:

```bash
uvx --with "tokenizers<1" --index https://download.pytorch.org/whl/cpu pocket-tts serve
```

On Android/Termux, standard PyTorch wheels are not available; install a
supported build if one exists, or point `POCKET_TTS_URL` / `POCKET_TTS_BIN` at
a Pocket TTS server running on another machine.

## Configuration

See `.env.example` for `POCKET_TTS_URL`, `POCKET_TTS_VOICES`, and
`POCKET_TTS_TIMEOUT`.
