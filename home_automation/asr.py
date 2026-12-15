"""Speech to text with NCAIR's per-language Whisper models.

    transcribe(audio, language) -> str
    audio: WAV bytes or a path to a WAV file

NCAIR publishes one ASR model per language, so the speaker's language choice
selects the model. The models are gated on Hugging Face: accept the terms on each
model page, then set HF_TOKEN (or run `hf auth login`).
Needs: pip install -r requirements-ml.txt
The public entry point is transcribe; helper functions below handle decoding and model selection
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
from typing import Union
import urllib.error
import urllib.request
import wave

MODELS = {
    "yo": "NCAIR1/Yoruba-ASR",
    "ha": "NCAIR1/Hausa-ASR",
    "ig": "NCAIR1/Igbo-ASR",
    "en": "NCAIR1/NigerianAccentedEnglish",
}
SAMPLE_RATE = 16000
_pipes: dict = {}

LOW_CUT_HZ = 80.0
HIGH_CUT_HZ = 4800.0


class ASRError(RuntimeError):
  """Transcription could not be done. The message is safe to show the user."""


def _bandpass_filter(samples, sample_rate: int = SAMPLE_RATE):
  """Remove low rumble (<80 Hz) and high-pitched noise (>4,800 Hz) while keeping speech."""
  try:
    from scipy.signal import butter, sosfiltfilt
  except ImportError:
    return samples

  if len(samples) < 32:
    return samples

  nyquist = 0.5 * sample_rate
  low = max(1.0, LOW_CUT_HZ) / nyquist
  high = min(nyquist * 0.95, HIGH_CUT_HZ) / nyquist
  if low >= high:
    return samples

  sos = butter(N=4, Wn=[low, high], btype="bandpass", output="sos")
  return sosfiltfilt(sos, samples).astype("float32")


def preprocess_audio(samples, sample_rate: int = SAMPLE_RATE):
  """DC-offset removal, silence guard, band-pass noise filtering, and normalization."""
  import numpy as np

  if len(samples) == 0:
    raise ASRError("The recording is empty.")

  x = np.asarray(samples, dtype="float32")
  x = x - float(np.mean(x))

  peak = float(np.max(np.abs(x))) if len(x) else 0.0
  if peak < 1e-4:
    raise ASRError(
        "I could not hear any speech. Try again closer to the microphone."
    )

  if os.getenv("ASR_BANDPASS_FILTER", "1").strip() not in (
      "0",
      "false",
      "False",
  ):
    x = _bandpass_filter(x, sample_rate)
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    if peak < 1e-4:
      raise ASRError(
          "I could not hear any speech after noise filtering. Try again closer"
          " to the microphone."
      )

  if peak > 0.0:
    x = (x / peak) * 0.9

  return x.astype("float32")


def wav_to_array(audio: Union[bytes, str]):
  """Decode 16-bit PCM WAV to mono float32 at 16 kHz. No ffmpeg needed."""
  import numpy as np

  try:
    src = io.BytesIO(audio) if isinstance(audio, (bytes, bytearray)) else audio
    with wave.open(src) as w:
      channels, width, rate, frames = (
          w.getnchannels(),
          w.getsampwidth(),
          w.getframerate(),
          w.readframes(w.getnframes()),
      )
  except (wave.Error, EOFError, OSError):
    raise ASRError(
        "Audio must be a WAV file. Use the dashboard's record button, or"
        " convert the file to WAV."
    )
  if width != 2:
    raise ASRError("Audio must be 16-bit PCM WAV.")
  x = np.frombuffer(frames, dtype="<i2").astype("float32") / 32768.0
  if channels > 1:
    x = x.reshape(-1, channels).mean(axis=1)
  if rate != SAMPLE_RATE and len(x):
    n = int(len(x) * SAMPLE_RATE / rate)
    x = np.interp(
        np.linspace(0, len(x) - 1, n), np.arange(len(x)), x
    ).astype("float32")
  if len(x) < SAMPLE_RATE // 4:
    raise ASRError(
        "The recording is too short. Hold the button and speak for a second or"
        " two."
    )
  return preprocess_audio(x, SAMPLE_RATE)


def _pipeline(language: str):
  if language not in MODELS:
    raise ASRError(
        f"No speech model for language '{language}'. Choose Yoruba, Hausa,"
        " Igbo or English."
    )
  if language not in _pipes:
    try:
      from transformers import pipeline
    except ImportError:
      raise ASRError(
          "Speech recognition is not installed. Run: pip install -r"
          " requirements-ml.txt"
      )
    try:
      _pipes[language] = pipeline(
          "automatic-speech-recognition",
          model=MODELS[language],
          token=os.getenv("HF_TOKEN") or None,
      )
    except Exception as e:
      raise ASRError(
          f"Could not load {MODELS[language]}: {e}. Check you accepted the"
          " model terms on Hugging Face and set HF_TOKEN."
      )
  return _pipes[language]


def _transcribe_remote(audio_bytes: bytes, language: str, base_url: str) -> str:
  boundary = "----NatlasAsrBoundary7MA4YWxkTrZu0gW"
  url = base_url.rstrip("/") + "/transcribe"

  body = (
      f"--{boundary}\r\n"
      f'Content-Disposition: form-data; name="language"\r\n\r\n'
      f"{language}\r\n"
      f"--{boundary}\r\n"
      f'Content-Disposition: form-data; name="audio"; filename="command.wav"\r\n'
      f"Content-Type: audio/wav\r\n\r\n"
  ).encode("utf-8") + audio_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

  req = urllib.request.Request(
      url,
      data=body,
      headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
      method="POST",
  )
  try:
    with urllib.request.urlopen(req, timeout=60) as resp:
      payload = json.loads(resp.read().decode("utf-8"))
  except urllib.error.HTTPError as exc:
    err_body = exc.read().decode("utf-8", errors="replace")
    raise ASRError(f"Remote ASR HTTP {exc.code}: {err_body}") from exc
  except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
    raise ASRError(f"Remote ASR request failed: {exc}") from exc

  text = (payload.get("text") or "").strip()
  if not text:
    raise ASRError("Remote ASR returned an empty transcript.")
  return text


def transcribe(audio: Union[bytes, str], language: str) -> str:
  remote_url = os.getenv("ASR_BASE_URL", "").strip()
  if remote_url:
    raw_bytes = (
        Path(audio).read_bytes()
        if isinstance(audio, str)
        else bytes(audio)
    )
    return _transcribe_remote(raw_bytes, language, remote_url)

  samples = wav_to_array(audio)
  pipe = _pipeline(language)
  try:
    text = pipe({"raw": samples, "sampling_rate": SAMPLE_RATE})["text"].strip()
  except Exception as e:
    raise ASRError(f"Transcription failed: {e}")
  if not text:
    raise ASRError(
        "I could not hear any speech. Try again closer to the microphone."
    )
  return text
