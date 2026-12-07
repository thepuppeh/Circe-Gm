import unittest
from unittest.mock import patch

from test_retrieval import MemoryFixture, circe_bridge


class GameplayHubTests(MemoryFixture):
    def test_player_memory_reads_remain_public_and_campaign_scoped(self):
        self.entity("Mira Penn", campaign="harbor")
        hidden_id = self.entity("Hidden Agent", campaign="harbor")
        self.entity("Different World", campaign="other")
        self.turn("I help Mira", "You saved the fishing boat with Mira.",
                  event="Mira saved the fishing boat.", campaign="harbor", hook="Private signet")
        with self.memory.connect() as db:
            db.execute("INSERT INTO hidden_entities(entity_id) VALUES(?)", (hidden_id,))
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(circe_bridge, "chat", side_effect=AssertionError):
            people = circe_bridge.gameplay_hub_read({"campaign":"harbor", "view":"people"})["text"]
            memory = circe_bridge.gameplay_hub_read({"campaign":"harbor", "view":"recall", "subject":"Mira fishing boat"})["text"]
            with self.assertRaisesRegex(ValueError, "unavailable"):
                circe_bridge.gameplay_hub_read({"campaign":"harbor", "view":"scene"})
            with self.assertRaisesRegex(ValueError, "unavailable"):
                circe_bridge.gameplay_hub_read({"campaign":"harbor", "view":"delete", "subject":"Everything"})
        self.assertIn("Mira Penn", people)
        self.assertIn("fishing boat", memory)
        self.assertNotIn("Private signet", memory)
        self.assertNotIn("Different World", people)
        self.assertNotIn("Hidden Agent", people)
        with self.memory.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM turns").fetchone()[0], 1)

    def test_gm_scene_projection_does_not_return_private_events_or_trade_data(self):
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(
            self.memory.scenes, "snapshot", return_value={"location":"North Harbor","open_events":[{"topic":"Hidden"}]}
        ), patch.object(circe_bridge, "current_shop_window", return_value={"shop_window":{"merchant":"nativeID"}}):
            result = circe_bridge.gameplay_hub_read({"campaign":"harbor","view":"scene","gmControl":True,"actor_uuid":"Actor.hero"})
        self.assertEqual(result, {"location":"North Harbor","merchant":True})
