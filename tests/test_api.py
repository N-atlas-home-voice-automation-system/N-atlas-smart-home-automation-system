import unittest

try:
    from fastapi.testclient import TestClient
    from home_automation.api import app
except ImportError:  # fastapi/httpx not installed
    app = None


@unittest.skipIf(app is None, "fastapi/httpx not installed")
class ApiTests(unittest.TestCase):
    def setUp(self):
        self.c = TestClient(app)
        self.c.post("/api/reset")

    def test_text_command_updates_state_and_log(self):
        r = self.c.post("/api/command", json={"text": "Tan ina ninu yara mi"}).json()
        self.assertEqual(r["status"], "executed")
        light = [s for s in self.c.get("/api/state").json()
                 if s["device"] == "light" and s["location"] == "bedroom"][0]
        self.assertTrue(light["on"])
        self.assertEqual(len(self.c.get("/api/log").json()), 1)

    def test_structured_command(self):
        r = self.c.post("/api/command/structured",
                        json={"intent": "set_level", "device": "fan", "location": "kitchen", "value": 3}).json()
        self.assertEqual(r["states"][0]["level"], 3)

    def test_dashboard_served(self):
        self.assertEqual(self.c.get("/").status_code, 200)


if __name__ == "__main__":
    unittest.main()
