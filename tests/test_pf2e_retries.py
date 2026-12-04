# SPDX-License-Identifier: AGPL-3.0-only
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Python"))
from campaign_memory import CampaignMemory
from pf2e_retries import check_context


class RetryHistoryTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.history = self.open_history()

    def open_history(self):
        memory = CampaignMemory(self.root / "db", self.root / "player", self.root / "gm")
        self.addCleanup(memory.worker.shutdown)
        return memory.check_history

    def climb(self, text="I climb the wall.", dc=20, combat=False, inventory=(), location="Hall"):
        return check_context({"text": text, "inCombat": combat, "character": {"inventory": inventory}},
                             {"location": location}, {"statistic": "athletics", "dc": dc,
                                                       "roll_option": "action:climb"})

    def record(self, context, degree, visibility="public"):
        self.history.record("token", "campaign", "Actor.test", context,
                            {"degree": degree, "visibility": visibility})

    def test_paid_retry_persists_and_preserves_difficulty_on_rephrasing(self):
        self.record(self.climb(), "failure")
        self.history = self.open_history()
        repeated = self.climb("I try to scale a nearby wall.", dc=15)
        self.assertEqual(self.history.assess("campaign", "Actor.test", repeated),
                         (None, {"retry_seconds": 6, "dc": 20}))
        material_change = self.climb("I climb the wall using my rope.", dc=15,
                                     inventory=[{"name":"Rope", "quantity":1}])
        self.assertEqual(self.history.assess("campaign", "Actor.test", material_change),
                         (None, {"retry_seconds": 6, "dc": 15}))
        unverified = self.climb("I climb the wall using my rope.", dc=15)
        self.assertEqual(self.history.assess("campaign", "Actor.test", unverified)[1]["dc"], 20)
        self.assertIn("encounter action", self.history.assess("campaign", "Actor.test", self.climb(combat=True))[0])

    def test_fall_blocks_same_obstacle_but_not_other_checks(self):
        self.record(self.climb(), "critical failure")
        self.assertIn("fall", self.history.assess("campaign", "Actor.test", self.climb())[0])
        for campaign, actor, context in (
            ("other", "Actor.test", self.climb()),
            ("campaign", "Actor.other", self.climb()),
            ("campaign", "Actor.test", self.climb("I climb the tree.")),
            ("campaign", "Actor.test", self.climb(location="Courtyard")),
        ):
            self.assertEqual(self.history.assess(campaign, actor, context), (None, {}))
        self.assertFalse(self.history.resolve_fall("campaign", "Actor.other", {"location":"Hall"}))
        self.assertTrue(self.history.resolve_fall("campaign", "Actor.test", {"location":"Hall"}))
        self.assertFalse(self.history.resolve_fall("campaign", "Actor.test", {"location":"Hall"}))
        self.assertEqual(self.history.assess("campaign", "Actor.test", self.climb())[1]["retry_seconds"], 6)

    def test_secret_history_has_same_response_for_success_and_failure(self):
        self.record(self.climb(), "success", "secret")
        result = self.history.assess("campaign", "Actor.test", self.climb())
        with self.history.connect() as db:
            db.execute("UPDATE pf2e_check_history SET degree='critical failure'")
        self.assertEqual(self.history.assess("campaign", "Actor.test", self.climb()), result)
        self.assertFalse(self.history.resolve_fall("campaign", "Actor.test", {"location":"Hall"}))

    def test_new_target_can_use_same_statistic(self):
        def search(target):
            return check_context({"text": f"I search the {target}."}, {"location":"Hall"},
                                 {"statistic":"perception", "dc":15, "target":"the " + target})
        self.record(search("chest"), "failure")
        self.assertTrue(self.history.assess("campaign", "Actor.test", search("chest"))[0])
        self.assertEqual(self.history.assess("campaign", "Actor.test", search("desk")), (None, {}))

    def test_one_skill_can_cover_distinct_actions_against_the_same_target(self):
        scene = {"actors":["Mara"], "actor_ids":[4], "location":"Hall"}
        plan = {"statistic":"diplomacy", "dc":15, "target":"Mara"}
        request = check_context({"text":"I ask Mara for help."}, scene, plan)
        impression = check_context({"text":"I try to impress Mara."}, scene, plan)
        self.assertEqual(request["target"], impression["target"])
        self.record(request, "failure")
        self.assertTrue(self.history.assess("campaign", "Actor.test", request)[0])
        self.assertEqual(self.history.assess("campaign", "Actor.test", impression), (None, {}))
