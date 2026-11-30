import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Python"))
import circe_bridge


class PF2eFoundryContractTests(unittest.TestCase):
    def setUp(self):
        self.adapter = circe_bridge.RULESET
        self.payload = {
            "actor": "Circe Potion Tester", "hp": 8, "maxHp": 10, "potions": 1,
            "character": {
                "name": "Lyra", "level": 2, "class": "Wizard", "ac": 17,
                "hp": {"current": 14, "max": 16},
                "inventory": [{"name": "Rope", "quantity": 2}],
                "spells": ["Shield"], "feats": ["Cantrip Expansion"],
            },
        }

    def test_existing_foundry_payload_and_legacy_fallback(self):
        self.assertTrue(self.adapter.accepts_payload(self.payload))
        self.assertFalse(self.adapter.accepts_payload({**self.payload, "hp": True}))
        self.assertFalse(self.adapter.accepts_payload({"actor": "Lyra"}))
        self.assertFalse(self.adapter.accepts_payload([]))
        legacy = {key: value for key, value in self.payload.items() if key != "character"}
        self.assertTrue(self.adapter.accepts_payload(legacy))
        self.assertNotIn("live_foundry_sheet", self.adapter.character_context(legacy))
        self.assertIn('"live_foundry_sheet":', self.adapter.character_context(self.payload))

    def test_character_and_inventory_commands_through_bridge(self):
        with patch.object(circe_bridge.circe_art, "command", return_value=None):
            sheet = circe_bridge.gm_turn({**self.payload, "text": "(character sheet)"})
            inventory = circe_bridge.gm_turn({**self.payload, "text": "(my inventory)"})
        self.assertEqual(sheet["action"], "reply")
        self.assertTrue(sheet["setting"])
        self.assertIn("Lyra — Level 2", sheet["text"])
        self.assertIn("HP 14/16 | AC 17", sheet["text"])
        self.assertIn("Spells: 1", sheet["text"])
        self.assertIn("Rope × 2", inventory["text"])

    def test_existing_mechanical_replies_through_bridge(self):
        with patch.object(circe_bridge.circe_art, "command", return_value=None):
            for action in ("drink", "status"):
                with self.subTest(action=action), patch.object(
                    circe_bridge, "chat", return_value=json.dumps({"action": action})
                ):
                    self.assertEqual(
                        circe_bridge.gm_turn({**self.payload, "text": "Test action"}),
                        {"action": action},
                    )
        self.assertEqual(self.adapter.direct_action("drink"), {"action": "drink"})
        self.assertIsNone(self.adapter.direct_action("unknown"))
        self.assertIsNone(self.adapter.mechanical_reply("I look around", lambda *a, **k: '{"action":"reply"}'))
