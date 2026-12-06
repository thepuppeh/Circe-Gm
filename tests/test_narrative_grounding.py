# SPDX-License-Identifier: AGPL-3.0-only
import gc
import json
from unittest.mock import patch

from test_encounter_resolution import outcome
from test_retrieval import MemoryFixture
import circe_bridge
from action_interpretation import READ_ONLY, validate


class NarrativeGroundingTests(MemoryFixture):
    clock = {"tick": 50000, "elapsed": 50000, "date": "2 Rain 3", "time": "13:53", "period": "afternoon"}

    def test_clock_and_encounter_reads_do_not_write_campaign_turns(self):
        record = outcome()
        record["participants"][1]["name"] = "Second Harbor Guard"
        self.memory.encounters.save("alpha", record)
        self.memory.encounters.save("alpha", {**record, "id":"battle-2", "kind":"victory"})
        self.assertIn("clock", READ_ONLY)
        self.assertIn("encounter-history", READ_ONLY)
        self.assertEqual(validate({"steps":[{"kind":"encounter-history","clause":1}]},
                                  "What happened to the Harbor Guard?", {})["steps"][0]["kind"], "encounter-history")
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(circe_bridge, "chat", side_effect=AssertionError):
            data = {"campaign":"alpha","campaignClock":self.clock,"text":"fixture"}
            date = circe_bridge.planned_progress(data, [{"kind":"clock","evidence":"What hour is it?"}])
            past = circe_bridge.planned_progress(data, [{"kind":"encounter-history","evidence":"What became of the Harbor Guard?"}])
            hidden = circe_bridge.planned_progress(data, [{"kind":"encounter-history","evidence":"What about the Secret Observer?"}])
        self.assertIn("13:53 on 2 Rain 3", date["text"])
        self.assertLess(past["text"].index("Surrender accepted"), past["text"].index("Victory"))
        self.assertNotIn("Secret Observer", past["text"])
        self.assertIn("confirmed public outcome", hidden["text"])
        self.assertFalse(self.memory.recent("alpha"))

    def test_clocked_narration_separates_present_from_old_prose_and_withholds_hooks(self):
        self.addCleanup(gc.collect)
        past = "At dawn a wagon rolled past."
        private = "GLASS KITE CACHE"
        self.turn("I open the curtain.", past, hook=private)
        self.assertIn(private, str(self.memory.context("alpha", "I wait.")[1]))
        data = {"text":"I stay here and listen.", "campaign":"alpha", "campaignClock":self.clock, "autoArtwork":False,
                "_plan_step":{"kind":"routine"}}
        good = "The shutters tick in the breeze."
        with patch.object(circe_bridge,"MEMORY",self.memory), patch.object(circe_bridge,"LORE",None), \
                patch.object(circe_bridge,"assess_saved_scene",return_value={}), \
                patch.object(self.memory,"record",return_value=1), \
                patch.object(circe_bridge,"chat",side_effect=[
                    good, json.dumps({"consistent":True,"issue":"","span":"","replacement":""})
                ]) as model:
            reply = circe_bridge.gm_segment(data, is_ooc=False)
        narrator, reviewer = model.call_args_list
        self.assertEqual(reply["text"], good)
        self.assertNotIn(private, str(narrator))
        self.assertNotIn(private, str(reviewer))
        self.assertNotIn(past, str(narrator.kwargs["history"]))
        self.assertIn('"period": "afternoon"', narrator.args[1])
        self.assertIn("afternoon", reviewer.args[2])

    def test_review_repairs_only_a_verified_unique_span(self):
        original = "The sun rises. A loose shutter clacks."
        with patch.object(circe_bridge, "chat", side_effect=[
                json.dumps({"consistent":False,"issue":"Afternoon is confirmed.",
                            "span":"The sun rises.","replacement":"Shadows stretch across the ground."}),
                json.dumps({"consistent":True,"issue":"","span":"","replacement":""})
        ]) as review:
            result = circe_bridge.review_narration({"planner":"test"}, "I stay here.", [], {}, original,
                                                   lambda _: self.fail("A local repair should not regenerate"),
                                                   present={"clock":self.clock})
        self.assertEqual(result, "Shadows stretch across the ground. A loose shutter clacks.")
        self.assertEqual(review.call_count, 2)
