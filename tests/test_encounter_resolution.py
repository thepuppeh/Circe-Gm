# SPDX-License-Identifier: AGPL-3.0-only
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Python"))
from campaign_memory import CampaignMemory
from encounter_resolution import EncounterHistory


def outcome():
    return {"id": "battle-1", "scene": "scene", "place": "Market Gate", "kind": "surrender",
            "terms": "Leave their weapons and depart.", "publicTerms": False, "xp": 80,
            "participants": [
                {"id": "pc", "name": "Scout", "actor": "Actor.pc", "token": "Scene.scene.Token.a",
                 "side": "party", "level": 1, "pc": True, "state": "active", "disposition": ""},
                {"id": "a", "name": "Harbor Guard", "actor": "Actor.guard", "token": "Scene.scene.Token.b",
                 "side": "opposition", "level": 1, "state": "unconscious", "disposition": "surrendered"},
                {"id": "b", "name": "Secret Observer", "actor": "Actor.secret", "token": "Scene.scene.Token.c",
                 "side": "opposition", "level": 1, "state": "active", "disposition": "", "hidden": True},
            ]}


class EncounterResolutionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.memory = CampaignMemory(root, root / "player", root / "gm")
        self.addCleanup(self.memory.worker.shutdown, wait=True)
        self.history = self.memory.encounters

    def test_outcome_survives_restart_and_duplicate_replays_without_rewriting(self):
        first = self.history.save("one", outcome())
        restarted = EncounterHistory(self.memory.connect)
        self.assertEqual(restarted.save("one", outcome()), first)
        self.assertEqual(restarted.recent("one", "scene"), [first])
        self.assertEqual(restarted.recent("two", "scene"), [])
        with self.assertRaisesRegex(ValueError, "different recorded"):
            restarted.save("one", {**outcome(), "kind": "victory"})

    def test_history_is_grounded_and_filters_hidden_facts_and_private_terms(self):
        self.history.save("one", outcome())
        public, _, _ = self.memory.context("one", "What happened to the Harbor Guard?", source="history")
        self.assertTrue(any("Surrender accepted" in row for row in public["recent_events"]))
        self.assertNotIn("Secret Observer", str(public))
        self.assertNotIn("Leave their weapons", str(public))
        self.assertEqual(self.history.evidence("one", "What about the Secret Observer?"), [])
        self.assertEqual(self.history.evidence("two", "Harbor Guard"), [])
        self.history.save("one", {**outcome(), "id": "battle-2", "publicTerms": True})
        self.assertTrue(any("Leave their weapons" in row for row in self.history.evidence("one", "Harbor Guard")))

    def test_xp_receipts_are_idempotent_and_loot_requires_verified_transfer(self):
        self.history.save("one", outcome())
        req = {"encounter": "battle-1", "reward": "xp-pc", "actor": "Actor.pc", "kind": "xp"}
        self.assertEqual(self.history.reward("one", req)["amount"], 80)
        self.assertEqual(self.history.reward("one", req)["amount"], 80)
        with self.assertRaisesRegex(ValueError, "no award"):
            self.history.reward("one", {**req, "actor": "Actor.guard"})
        with self.assertRaisesRegex(ValueError, "no verified"):
            self.history.reward("one", {**req, "kind": "loot", "reward": "transfer-unverified"})

    def test_confirmed_loot_links_to_one_encounter_without_creating_possessions(self):
        self.history.save("one", outcome())
        transfer = {"campaign": "one", "actor_uuid": "Actor.pc", "transaction_id": "valid-transaction-1",
                    "receipt": {"kind": "loot", "item": "Shortsword", "quantity": 1, "source": "Harbor Guard",
                                "target": "Scout", "replaced": "", "price_cp": 0}}
        self.memory.inventory_history.begin(transfer)
        self.memory.inventory_history.record(transfer)
        ask = {"encounter": "battle-1", "reward": transfer["transaction_id"], "kind": "loot"}
        recorded = self.history.reward("one", ask)
        self.assertEqual(recorded["receipt"]["item"], "Shortsword")
        self.assertEqual(self.history.reward("one", ask), recorded)
        with self.assertRaisesRegex(ValueError, "No matching encounter"):
            self.history.reward("another-campaign", ask)
