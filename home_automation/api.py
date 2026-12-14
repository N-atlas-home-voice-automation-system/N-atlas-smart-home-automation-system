"""FastAPI service + dashboard.  Run: uvicorn home_automation.api:app --reload"""
import os
import time
from pathlib import Path
from typing import Optional, Union

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .asr import ASRError, transcribe
from .dispatcher import build_dispatcher
from .natlas_parser import NatlasParser
from .schemas import Command

# With NATLAS_BASE_URL set, N-ATLaS parses commands (falling back to keywords if it is down).
# Without it, the keyword parser is used.
_use_natlas = bool(os.getenv("NATLAS_BASE_URL"))
_natlas_parser = NatlasParser() if _use_natlas else None

dispatcher = build_dispatcher(
    parser=_natlas_parser,
    log_path=os.getenv("ACTION_LOG_DB", "actions.db"),
)
app = FastAPI(title="N-ATLAS Home Automation")


def _model_meta() -> dict:
    if _natlas_parser is not None:
        return {
            "configured_model": _natlas_parser.model,
            "base_url": _natlas_parser.base,
            "last_source": _natlas_parser.last_source,
            "last_parse_ms": _natlas_parser.last_latency_ms,
            "mode": "n-atlas-with-fallback",
        }
    return {
        "configured_model": None,
        "base_url": None,
        "last_source": "keyword (NATLAS_BASE_URL not set)",
        "last_parse_ms": None,
        "mode": "keyword-only",
    }


class TextIn(BaseModel):
    text: str
    language: Optional[str] = None  # yo | ha | ig | en, chosen by the speaker


class CommandIn(BaseModel):
    intent: str
    device: Optional[str] = None
    location: Optional[Union[str, list[str]]] = None
    value: Optional[int] = None
    language: Optional[str] = None


@app.get("/api/meta")
def meta():
    """Active model, endpoint, and parser telemetry."""
    return _model_meta()


@app.post("/api/command")
def command_from_text(body: TextIn):
    """Transcript (typed or from ASR) -> parser -> device layer."""
    t0 = time.perf_counter()
    result = dispatcher.handle_text(body.text, body.language)
    handle_ms = round((time.perf_counter() - t0) * 1000, 2)
    result["timing_ms"] = {
        "asr_ms": None,
        "handle_ms": handle_ms,
        "parse_ms": _natlas_parser.last_latency_ms if _natlas_parser else None,
        "total_ms": handle_ms,
    }
    result["model_info"] = _model_meta()
    return result


@app.post("/api/transcribe")
def transcribe_only(language: str = Form("en"), audio: UploadFile = File(...)):
    """WAV audio + chosen language -> NCAIR ASR transcript only (for verify-before-run demo)."""
    t_asr = time.perf_counter()
    try:
        audio_bytes = audio.file.read()
        text = transcribe(audio_bytes, language)
    except ASRError as e:
        return {"status": "failed", "message": str(e), "transcript": None}
    asr_ms = round((time.perf_counter() - t_asr) * 1000, 2)
    return {"status": "ok", "transcript": text, "asr_ms": asr_ms}


@app.post("/api/voice")
def command_from_voice(language: str = Form(...), audio: UploadFile = File(...)):
    """WAV audio + chosen language -> NCAIR ASR -> parser -> device layer."""
    t_total = time.perf_counter()
    t_asr = time.perf_counter()
    try:
        audio_bytes = audio.file.read()
        text = transcribe(audio_bytes, language)
    except ASRError as e:
        asr_ms = round((time.perf_counter() - t_asr) * 1000, 2)
        total_ms = round((time.perf_counter() - t_total) * 1000, 2)
        dispatcher.log.add(raw_text="(audio)", status="failed", message=str(e))
        return {
            "status": "failed",
            "message": str(e),
            "command": None,
            "states": [],
            "transcript": None,
            "timing_ms": {
                "asr_ms": asr_ms,
                "handle_ms": None,
                "parse_ms": None,
                "total_ms": total_ms,
            },
            "model_info": _model_meta(),
        }
    asr_ms = round((time.perf_counter() - t_asr) * 1000, 2)

    t_handle = time.perf_counter()
    result = dispatcher.handle_text(text, language)
    handle_ms = round((time.perf_counter() - t_handle) * 1000, 2)
    total_ms = round((time.perf_counter() - t_total) * 1000, 2)

    result["transcript"] = text
    result["timing_ms"] = {
        "asr_ms": asr_ms,
        "handle_ms": handle_ms,
        "parse_ms": _natlas_parser.last_latency_ms if _natlas_parser else None,
        "total_ms": total_ms,
    }
    result["model_info"] = _model_meta()
    return result


@app.post("/api/command/structured")
def command_structured(body: CommandIn):
    """Already-parsed command (the JSON contract) -> device layer."""
    return dispatcher.handle_command(Command.from_dict(body.model_dump()))


@app.get("/api/state")
def state():
    return [s.to_dict() for s in dispatcher.actuator.get_all_states()]


@app.get("/api/log")
def log(limit: int = 30):
    return dispatcher.log.recent(limit)


@app.post("/api/reset")
def reset():
    dispatcher.actuator.reset()
    dispatcher.log.clear()
    dispatcher.last_location = None
    return {"status": "reset"}


@app.get("/")
def dashboard():
    return FileResponse(Path(__file__).parent / "static" / "index.html")