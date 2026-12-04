# SPDX-License-Identifier: AGPL-3.0-only
from unittest.mock import patch

from test_retrieval import MemoryFixture
import circe_bridge
from ooc_routing import split_message


class OOCRoutingTests(MemoryFixture):
    def run_turn(self, text):
        return circe_bridge.gm_turn({"campaign": "alpha", "text": text, "autoArtwork": False})

    def test_ooc_questions_typos_and_multiple_groups_never_write_a_turn(self):
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(circe_bridge, "LORE", None), \
                patch.object(circe_bridge, "chat", return_value="You meet a new wizard.") as chat:
            self.assertIn("(scene status)", self.run_turn("(scene sttaus)")["text"])
            self.assertIn("(render status)", self.run_turn("(render sttaus)")["text"])
            self.assertIn("No tracked scene", self.run_turn("(scene status)")["text"])
            chat.assert_not_called()
            answer = self.run_turn("(What does this spell do?) (Could my character walk to Arcadia?)")
            self.assertTrue(answer["setting"])
            self.assertEqual(len(answer["ooc_replies"]), 1)
            self.assertIn("OUT-OF-CHARACTER", chat.call_args.args[1])
            self.assertNotIn("Respond to the final player message as a new action", chat.call_args.args[1])
        self.assertEqual(self.memory.recent("alpha"), [])
        self.assertEqual(self.memory.entities("alpha"), [])
        self.assertIsNone(self.memory.scenes.snapshot("alpha"))

    def test_mixed_message_indexes_only_the_rp_text(self):
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(circe_bridge, "LORE", None), \
                patch.object(circe_bridge.RULESET, "mechanical_reply", return_value=None), \
                patch.object(circe_bridge, "assess_saved_scene", return_value={}) as assessor, \
                patch.object(self.memory, "queue_extraction") as queue, \
                patch.object(circe_bridge, "chat", side_effect=["Use a check.", "You cross the bridge."]):
            result = self.run_turn("I cross (What skill should I use?) the bridge.")
        self.assertEqual(result["history_player"], "I cross the bridge.")
        self.assertEqual(result["ooc_replies"][0]["text"], "Use a check.")
        self.assertEqual(self.memory.recent("alpha"), [{"player": "I cross the bridge.", "gm": "You cross the bridge."}])
        assessor.assert_called_once()
        queue.assert_called_once()

    def test_nested_or_unclosed_parentheses_and_legacy_history_syntax(self):
        line = '(portrait profile Mira | {"appearance":{"hair":"black (braided)"}})'
        self.assertEqual(split_message(line), ("", [line]))
        self.assertEqual(split_message("I look. (How much"), ("I look.", ["(How much"]))
        self.assertEqual(split_message("(history) Mira"), ("", ["(history) Mira"]))

    def test_explicit_correction_is_audited_without_narration(self):
        self.turn("I meet Mira.", "Mira has brown hair.")
        self.entity("Mira", hair="brown")
        before = self.memory.recent("alpha")
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(circe_bridge, "LORE", None), \
                patch.object(circe_bridge, "chat") as chat:
            result = self.run_turn("(correct Mira: hair is silver)")
        self.assertIn("Corrected Mira", result["text"])
        self.assertEqual(self.memory.entities("alpha")[0]["facts"]["hair"], "silver")
        self.assertEqual(self.memory.recent("alpha"), before)
        self.assertIsNone(self.memory.scenes.snapshot("alpha"))
        chat.assert_not_called()
