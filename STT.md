# Speech-to-text (whisper.cpp)

QuizForge records microphone audio in the browser as **16 kHz mono 16-bit WAV**
and transcribes it on the server with [whisper.cpp](https://github.com/ggml-org/whisper.cpp).
It powers:

- **Lecture** live transcription (12-second chunks while listening)
- **OTranslator** oral exam scoring
- **Mock Oral** “Speak answer” dictation

There is no browser `SpeechRecognition` fallback. If whisper.cpp is not
configured, those buttons show a clear unavailable message.

## Setup

1. Build whisper.cpp and download a ggml model:

   ```bash
   git clone https://github.com/ggml-org/whisper.cpp.git
   cd whisper.cpp
   cmake -B build && cmake --build build -j --config Release
   sh ./models/download-ggml-model.sh base.en
   ```

2. Add the binary and model paths to `.env`:

   ```dotenv
   WHISPER_CPP_BIN=/path/to/whisper.cpp/build/bin/whisper-cli
   WHISPER_CPP_MODEL=/path/to/whisper.cpp/models/ggml-base.en.bin
   WHISPER_CPP_THREADS=4
   WHISPER_CPP_TIMEOUT=120
   ```

   If `WHISPER_CPP_BIN` is blank, QuizForge looks for `whisper-cli` or
   `whisper-cpp` on `PATH`.

3. Restart `./run.sh`. Check configuration:

   ```bash
   curl http://127.0.0.1:8000/api/v1/stt/status
   ```

   It should return `"available": true`.

## API

- `GET /api/v1/stt/status` — `{provider, available, configured, reason}`
- `POST /api/v1/stt/transcribe` — multipart form fields:
  - `file`: 16 kHz mono 16-bit WAV, max 8 MB / 300 seconds
  - `language`: optional ISO code (for example `en`, `es`, `fr`); default auto
  - `prompt`: optional short vocabulary hint

Audio is written to a temporary directory, passed to the whisper.cpp CLI
without a shell, and deleted after transcription. Requests are rate-limited.

## Notes

- Microphone capture requires **HTTPS or localhost**; plain HTTP on the LAN is
  blocked by the browser.
- Larger models (`small`, `medium`, `large`) improve accuracy but need more RAM
  and time. `base.en` is a good CPU default for English.
