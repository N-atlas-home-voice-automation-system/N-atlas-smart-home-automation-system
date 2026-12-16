N-ATLAS Voice-Controlled Home Automation: device layer
Updated README & Setup Documentation (Yoruba, Hausa, Igbo & English)
Software-only home automation for Yoruba, Hausa and Igbo (plus English) commands. This repo holds the end of the pipeline (validator, dispatcher, actuator interface, simulated home, action log, API and live dashboard) plus a mock parser so everything runs even when ASR or N-ATLAS is offline.
audio -> NCAIR ASR -> text -> N-ATLAS parser -> Command -> Validator -> Dispatcher
      -> Actuator (simulated now, GPIO later) -> Home state + SQLite action log -> Dashboard

Run it
# No installs needed for the core and CLI
python -m unittest discover -s tests -v
python -m home_automation.cli

# Dashboard and API
pip install -r requirements.txt
uvicorn home_automation.api:app --reload      # open http://127.0.0.1:8000

Try: Pa ina ninu yara mi, Sanya fan naa si 2, Kashe fitila a ɗakin kwana, Gbanye ọkụ n'ụlọ nri.
Devices, rooms, intents
Devices: light, fan, tv, gas_cooker. Rooms: bedroom, living_room, kitchen (plus whole-house scope where supported). Intents: turn_on, turn_off, set_level, query_status, unknown. Level ranges are in docs/ACTUATOR_SPEC.md.
Contracts between groups
•	ASR is asr.transcribe(audio, language) -> str. The API exposes it as POST /api/voice (WAV + language), and can also delegate to a remote ASR service when ASR_BASE_URL is configured.
•	Parser is parse(text, language=None) -> Command, or a dict with these keys (strings are lower-cased, spaces become underscores):
{"intent": "set_level", "device": "fan", "location": "bedroom", "value": 2, "language": "yo"}

location, value and device may be null. Plug it in with build_dispatcher(parser=natlas_parse) in api.py. Malformed output (not an object, wrong types) is rejected and logged, so the parser's retry-on-bad-JSON logic belongs on their side. Unknown devices, rooms and out-of-range values are caught by the Validator.
•	Evaluation (Alheri) can call home_automation.mock_parser.parse or the real parser on the test set, compare fields, and read results from GET /api/log.
Speech recognition and N-ATLaS (real models)
The speaker picks a language (Yoruba, Hausa, Igbo or English) on the dashboard. That choice is sent with every command. It selects the ASR model (NCAIR publishes one Whisper model per language), tells the parser which language to expect, and is stored in the action log.
•	Speech (ASR). home_automation/asr.py, transcribe(audio, language) -> str. 1. On Hugging Face, accept the terms on each model page: NCAIR1/Yoruba-ASR, NCAIR1/Hausa-ASR, NCAIR1/Igbo-ASR, NCAIR1/NigerianAccentedEnglish. Create a read token. 2. pip install -r requirements-ml.txt. 3. Set the token: PowerShell $env:HF_TOKEN="hf_...", then start the server. 4. If serving ASR on Colab/GPU behind a tunnel, set $env:ASR_BASE_URL="https://<your-asr-tunnel-url>" before starting uvicorn. 5. Use Record or Upload audio on the dashboard. The browser converts audio to 16 kHz WAV itself, so ffmpeg is not needed. The first request downloads the model and is slow.
•	Parser (N-ATLaS). home_automation/natlas_parser.py. N-ATLaS (NCAIR1/N-ATLaS, Llama-3 8B, gated) is too large for most laptops. Serve it behind an OpenAI-compatible endpoint (e.g. on a Colab GPU) and expose it via a tunnel (cloudflared or ngrok), then set before starting the server:
$env:NATLAS_BASE_URL="https://<your-natlas-tunnel-url>/v1"
$env:NATLAS_MODEL="NCAIR1/N-ATLaS"      # whatever name your server uses

Without NATLAS_BASE_URL the keyword parser is used. With it set, the model is asked for strict JSON, malformed output is retried, and if the model is unreachable or keeps failing the keyword parser takes over. The dashboard shows which parser handled each command ("parsed by ..."). For the evaluation report, only count results where the parser was n-atlas.
Licence: N-ATLaS and the NCAIR speech models require attribution in public use. Check the model pages.
Behaviour worth knowing
Situation	Result
Room missing	Uses implicit room rules (such as gas_cooker -> kitchen), last room that worked, else asks "Which room?" (clarify)
Whole-house light command	Applies across rooms (all) when explicitly requested
Device missing	Asks "Which device?"
Unknown device or room, bad intent, level out of range	rejected, state unchanged
Hardware fault	failed, logged
query_status	Reports matching devices; device and room both optional

Every command, executed or not, is written to the log with raw text, parsed fields, language, status and message.
API
POST /api/command (text + language) | POST /api/voice (audio + language) | POST /api/command/structured (parsed JSON) | GET /api/state | GET /api/log?limit=30 | POST /api/reset | GET / (dashboard)
Layout
home_automation/  schemas, actuator, actionlog, validator, dispatcher, mock_parser, natlas_parser, asr, api, cli, static/index.html
tests/            test_core.py, test_ml.py (stdlib only), test_api.py (needs fastapi + httpx)
docs/             ACTUATOR_SPEC.md

Known limits
•	Tunnel URLs (trycloudflare.com / ngrok) are temporary for live Colab sessions—never commit live tunnel URLs or API tokens to the repo.
•	mock_parser.py vocabulary is a starter list with no native review. It exists to test the pipeline, not to measure accuracy. Do not report its scores as N-ATLAS results.
•	Not yet handled: multi-turn follow-ups (answering "Which room?" with "bedroom"), spoken number words beyond five, confirmation for risky devices.
