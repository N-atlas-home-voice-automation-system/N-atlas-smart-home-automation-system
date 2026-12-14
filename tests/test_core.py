import unittest

from home_automation import (Actuator, ActuatorError, Command, CommandError, Device, Location,
                             SimulatedActuator, build_dispatcher)
from home_automation.mock_parser import normalise, parse


class ParserTests(unittest.TestCase):
    def check(self, text, intent, device, location, value, lang):
        c = parse(text)
        self.assertEqual((c.intent, c.device, c.location, c.value, c.language),
                         (intent, device, location, value, lang), text)

    def test_yoruba(self):
        self.check("Pa ina ninu yara mi", "turn_off", "light", "bedroom", None, "yo")
        self.check("Sanya fan naa si 2", "set_level", "fan", None, 2, "yo")
        self.check("Tan ina ni yara ibugbe", "turn_on", "light", "living_room", None, "yo")

    def test_hausa(self):
        self.check("Kashe fitila a ɗakin kwana", "turn_off", "light", "bedroom", None, "ha")
        self.check("Saita fanka zuwa biyu a falo", "set_level", "fan", "living_room", 2, "ha")

    def test_igbo(self):
        self.check("Gbanye ọkụ n'ụlọ nri", "turn_on", "light", "kitchen", None, "ig")

    def test_english_and_negative(self):
        self.check("turn on the tv in the living room", "turn_on", "tv", "living_room", None, "en")
        self.assertEqual(parse("what is the weather").intent, "unknown")

    def test_diacritics_do_not_matter(self):
        self.assertEqual(normalise("Ọkụ"), normalise("oku"))


class SchemaTests(unittest.TestCase):
    def test_from_dict(self):
        c = Command.from_dict({"intent": "Set_Level", "device": "fan", "location": "living room", "value": 3.0})
        self.assertEqual((c.intent, c.location, c.value), ("set_level", "living_room", 3))

    def test_malformed(self):
        for bad in ("text", {}, {"intent": 5}, {"intent": "turn_on", "value": "two"}, {"intent": "x", "value": True}):
            with self.assertRaises(CommandError):
                Command.from_dict(bad)


class ActuatorTests(unittest.TestCase):
    def test_is_abstract(self):
        with self.assertRaises(TypeError):
            Actuator()

    def test_state_changes(self):
        a = SimulatedActuator()
        self.assertEqual(len(a.get_all_states()), 9)  # 3 devices x 3 rooms
        self.assertTrue(a.turn_on(Device.FAN, Location.KITCHEN).on)
        self.assertEqual(a.set_level(Device.FAN, Location.KITCHEN, 4).level, 4)
        self.assertFalse(a.set_level(Device.FAN, Location.KITCHEN, 0).on)
        with self.assertRaises(ActuatorError):
            a.set_level(Device.FAN, Location.KITCHEN, 6)


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.d = build_dispatcher()

    def state(self, device, location):
        return self.d.actuator.get_state(Device(device), Location(location))

    def test_turn_off_logs_and_changes_state(self):
        self.d.handle_text("Tan ina ninu yara mi")
        self.assertTrue(self.state("light", "bedroom").on)
        r = self.d.handle_text("Pa ina ninu yara mi")
        self.assertEqual(r["status"], "executed")
        self.assertFalse(self.state("light", "bedroom").on)
        log = self.d.log.recent()
        self.assertEqual(len(log), 2)
        self.assertEqual((log[0]["intent"], log[0]["language"]), ("turn_off", "yo"))

    def test_missing_room_asks_then_uses_last_room(self):
        r = self.d.handle_text("Sanya fan naa si 2")
        self.assertEqual((r["status"], r["message"]), ("clarify", "Which room?"))
        self.d.handle_text("Tan ina ni yara ibugbe")  # last used room: living room
        r = self.d.handle_text("Sanya fan naa si 2")
        self.assertEqual(r["status"], "executed")
        self.assertEqual(self.state("fan", "living_room").level, 2)

    def test_out_of_range_rejected_and_state_unchanged(self):
        r = self.d.handle_text("set the fan to 9 in the kitchen")
        self.assertEqual(r["status"], "rejected")
        self.assertFalse(self.state("fan", "kitchen").on)

    def test_unknown_device_and_room_rejected(self):
        for cmd in (Command("turn_on", "microwave", "kitchen"), Command("turn_on", "fan", "garage")):
            self.assertEqual(self.d.handle_command(cmd)["status"], "rejected")

    def test_query_status(self):
        self.d.handle_text("turn on the light in the kitchen")
        r = self.d.handle_text("is the light on in the kitchen")
        self.assertEqual(r["states"][0]["on"], True)

    def test_unknown_command_logged(self):
        self.assertEqual(self.d.handle_text("what is the weather")["status"], "rejected")
        self.assertEqual(self.d.log.recent()[0]["status"], "rejected")

    def test_parser_returning_dict_or_garbage(self):
        d = build_dispatcher(parser=lambda t, language=None: {"intent": "turn_on", "device": "tv", "location": "kitchen"})
        self.assertEqual(d.handle_text("x")["status"], "executed")
        d = build_dispatcher(parser=lambda t, language=None: "not json")
        self.assertEqual(d.handle_text("x")["status"], "rejected")


if __name__ == "__main__":
    unittest.main()
