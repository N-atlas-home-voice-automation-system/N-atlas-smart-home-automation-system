import json
import struct
import threading
import unittest
import wave
import io
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from home_automation import build_dispatcher
from home_automation.asr import ASRError, MODELS, transcribe
from home_automation.mock_parser import parse
from home_automation.natlas_parser import NatlasParser


class LanguageSelectionTests(unittest.TestCase):
    def test_selected_language_is_used(self):
        c = parse("Sanya fan naa si 2", "yo")
        self.assertEqual((c.intent, c.language), ("set_level", "yo"))
        # "kashe" is Hausa: with Yoruba chosen it must not be understood as turn_off
        self.assertNotEqual(parse("Kashe fitila a ɗakin kwana", "yo").intent, "turn_off")
        self.assertEqual(parse("Kashe fitila a ɗakin kwana", "ha").intent, "turn_off")

    def test_english_words_allowed_in_any_language(self):
        c = parse("Pa fan ninu yara mi", "yo")
        self.assertEqual((c.intent, c.device, c.location), ("turn_off", "fan", "bedroom"))

    def test_dispatcher_stores_selected_language(self):
        d = build_dispatcher()
        d.handle_text("Kashe fitila a ɗakin kwana", "ha")
        self.assertEqual(d.log.recent()[0]["language"], "ha")


def fake_server(replies):
    """Serves the given chat replies in order, as an OpenAI-style endpoint."""
    seq = list(replies)

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            body = json.dumps({"choices": [{"message": {"content": seq.pop(0) if seq else "{}"}}]}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(body)
        def log_message(self, *a): pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class NatlasParserTests(unittest.TestCase):
    def run_with(self, replies, **kw):
        srv = fake_server(replies)
        self.addCleanup(srv.shutdown)
        return NatlasParser(base_url=f"http://127.0.0.1:{srv.server_address[1]}/v1", timeout=5, **kw)

    def test_valid_reply(self):
        p = self.run_with(['{"intent":"turn_off","device":"light","location":"bedroom","value":null,"language":"yo"}'])
        c = p("Pa ina ninu yara mi", "yo")
        self.assertEqual((c.intent, c.device, c.location, p.last_source), ("turn_off", "light", "bedroom", "n-atlas"))

    def test_reply_wrapped_in_prose_and_local_words_normalised(self):
        p = self.run_with(['Sure! {"intent":"turn_off","device":"ina","location":"yara","value":null,"language":"yo"}'])
        c = p("Pa ina ninu yara mi", "yo")
        self.assertEqual((c.device, c.location), ("light", "bedroom"))

    def test_retry_after_malformed_json(self):
        p = self.run_with(["I think you want the light off", '{"intent":"turn_on","device":"tv","location":"kitchen"}'])
        self.assertEqual(p("x", "en").device, "tv")
        self.assertEqual(p.last_source, "n-atlas")

    def test_falls_back_to_keywords_when_model_keeps_failing(self):
        p = self.run_with(["nope"] * 5, retries=1)
        c = p("Pa ina ninu yara mi", "yo")
        self.assertEqual((c.intent, p.last_source), ("turn_off", "keyword (bad model output)"))

    def test_falls_back_when_unreachable(self):
        p = NatlasParser(base_url="http://127.0.0.1:9/v1", timeout=1)
        self.assertEqual(p("Pa ina ninu yara mi", "yo").intent, "turn_off")
        self.assertTrue(p.last_source.startswith("keyword"))

    def test_full_pipeline_reports_parser(self):
        p = self.run_with(['{"intent":"turn_on","device":"fan","location":"kitchen","value":null,"language":"en"}'])
        d = build_dispatcher(parser=p)
        r = d.handle_text("switch on the fan in the kitchen", "en")
        self.assertEqual((r["status"], r["parser"]), ("executed", "n-atlas"))


def wav(seconds=1.0, rate=16000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(struct.pack("<h", 0) * int(rate * seconds))
    return buf.getvalue()


class AsrTests(unittest.TestCase):
    def test_one_model_per_language(self):
        self.assertEqual(set(MODELS), {"yo", "ha", "ig", "en"})

    def test_rejects_non_wav_and_short_audio(self):
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("numpy not installed")
        with self.assertRaises(ASRError):
            transcribe(b"not audio", "yo")
        with self.assertRaises(ASRError):
            transcribe(wav(0.05), "yo")

    def test_unknown_language(self):
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest("numpy not installed")
        with self.assertRaises(ASRError):
            transcribe(wav(), "fr")


if __name__ == "__main__":
    unittest.main()
