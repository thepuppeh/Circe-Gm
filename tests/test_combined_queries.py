# SPDX-License-Identifier: AGPL-3.0-only
import json
from unittest.mock import Mock, patch

from test_retrieval import MemoryFixture
from action_interpretation import interpret, validate
from campaign_queries import RecentSubjects, npc_answer, npc_view
import circe_bridge


class CombinedQueriesTests(MemoryFixture):
    def test_composes_independent_clock_deadline_and_vitality_reads_without_campaign_turn(self):
        data = {"text":"A mixed inquiry", "campaign":"alpha",
                "character":{"hp":{"current":7,"max":21,"temp":2},"conditions":[{"name":"Frightened","value":2}]},
                "campaignClock":{"tick":60,"elapsed":60,"date":"1 Dust 4","time":"14:12","period":"afternoon",
                                 "revision":1,"events":[{"id":"ferry","title":"Ferry leaves","tick":660,"status":"pending"}]}}
        steps = [{"kind":kind,"evidence":data["text"]} for kind in ("clock","deadlines","vitality")]
        with patch.object(circe_bridge,"MEMORY",self.memory), patch.object(circe_bridge,"chat",side_effect=AssertionError):
            reply = circe_bridge.planned_progress(data, steps)
        for expected in ("14:12","Ferry leaves","10 min","7/21","2 temporary","Frightened 2"):
            self.assertIn(expected, reply["text"])
        self.assertFalse(self.memory.recent("alpha"))

    def test_coverage_can_restore_a_grounded_read_but_cannot_propose_a_mutation(self):
        model = Mock(side_effect=[
            json.dumps({"steps":[{"kind":"clock","clause":1}]}),
            json.dumps({"invalid_steps":[],"reason":"","missing_reads":[
                {"kind":"vitality","clause":2},{"kind":"activate","item":"Potion","clause":2},
                {"kind":"deadlines","clause":9}],"unresolved_clauses":[3]}),
        ])
        plan = interpret(model,"test","What time is it? How is my health? Who deserves the moon?",{})
        self.assertEqual([step["kind"] for step in plan["steps"]],["clock","vitality"])
        self.assertEqual(len(plan["rejected"]),1)

    def test_spurious_read_edges_do_not_discard_independent_reads(self):
        plan = validate({"steps":[{"kind":"clock","clause":1,"after":2},
                                  {"kind":"vitality","clause":2,"after":1}]},
                        "How late is it? What is my HP?", {})
        self.assertEqual([step["kind"] for step in plan["steps"]],["clock","vitality"])
        self.assertFalse(any("after" in step for step in plan["steps"]))

    def test_addressed_dialogue_survives_an_overlapping_npc_read(self):
        text = 'I ask Ada, "How has your afternoon been?"'
        plan = validate({"steps":[{"kind":"dialogue","clause":1},{"kind":"npc-facts","clause":1}]},text,{})
        self.assertEqual(plan["steps"],[{"kind":"dialogue","evidence":text}])

    def test_routine_proposal_survives_when_all_overlapping_reads_are_rejected(self):
        model = Mock(side_effect=[
            json.dumps({"steps":[{"kind":"routine","clause":1},{"kind":"vitality","clause":1}]}),
            json.dumps({"invalid_steps":[1],"reason":"A gesture is not a request about HP."}),
        ])
        text = "I tap the dust off the hem of my cloak."
        plan = interpret(model,"test",text,{})
        self.assertEqual(plan["steps"],[{"kind":"routine","evidence":text}])
        self.assertFalse(plan["rejected"])

    def test_failed_native_action_leaves_dependent_read_open_but_keeps_independent_one(self):
        model = Mock(side_effect=[
            json.dumps({"steps":[{"kind":"activate","item":"Potion","clause":1},
                                 {"kind":"vitality","clause":2},{"kind":"clock","clause":3}]}),
            json.dumps({"invalid_steps":[],"reason":"","dependent_reads":[{"read":2,"operation":1}],
                        "gear_bindings":[{"step":1,"commitment":"activate"}]}),
        ])
        text = "I drink a potion. Tell me the HP afterward. What time is it already?"
        plan = interpret(model,"test",text,{})
        token = "verified-independent-read-fixture"
        data = {"campaign":"alpha","actor_uuid":"Actor.hero"}
        queue = {"expiry":float("inf"),"data":data,"steps":plan["steps"][1:],"state":"waiting"}
        with patch.dict(circe_bridge.ACTION_QUEUES,{token:queue}), patch.object(
                circe_bridge,"planned_progress",return_value={"action":"reply","text":"confirmed time"}) as progress:
            response = circe_bridge.resume_action_plan({**data,"plan_id":token,"plan_failed":True})
            self.assertEqual([step["kind"] for step in progress.call_args.args[1]],["clock"])
            self.assertIn("still open",response["prior_replies"][0]["text"])
            self.assertNotIn(token,circe_bridge.ACTION_QUEUES)

    def test_contextual_npc_reads_scope_and_decline_unresolved_ambiguity(self):
        first = self.entity("Ysra Coal",occupation="bookbinder")
        second = self.entity("Lane Crest",occupation="gardener")
        references = RecentSubjects()
        scene = {"id":5}
        references.remember("alpha","Actor.hero",scene,[first])
        resolve = lambda text,ids: npc_answer(npc_view(self.memory,"alpha",text,scene,ids),"","occupation")
        self.assertIn("bookbinder",resolve("And what does she do?",references.get("alpha","Actor.hero",scene))[0])
        self.assertIn("Which person",resolve("And what do they do?",[first,second])[0])
        self.assertFalse(references.get("beta","Actor.hero",scene))
        self.assertFalse(references.get("alpha","Actor.other",scene))
        self.assertFalse(references.get("alpha","Actor.hero",{"id":6}))

    def test_geography_review_does_not_replace_an_observation_with_a_map_report(self):
        model = Mock(side_effect=[
            json.dumps({"steps":[{"kind":"routine","clause":1},
                                 {"kind":"geography","approach":"position","clause":1},
                                 {"kind":"vitality","clause":1}]}),
            json.dumps({"invalid_steps":[2],"reason":"The gesture says nothing about HP."}),
            json.dumps({"intent":"routine"}),
        ])
        text = "I stand by the water and watch the ripples."
        plan = interpret(model,"test",text,{"geography":{"position_known":True}})
        self.assertEqual(plan["steps"],[{"kind":"routine","evidence":text}])

    def test_available_map_position_does_not_override_an_emote_verdict(self):
        model = Mock(side_effect=[
            json.dumps({"steps":[{"kind":"geography","approach":"position","clause":1}]}),
            json.dumps({"intent":"routine"}),
        ])
        text = "I rest my shoulder against the gatepost and listen."
        plan = interpret(model,"test",text,{"geography":{"position_known":True}})
        self.assertEqual(plan["steps"],[{"kind":"routine","evidence":text}])

    def test_equipment_gesture_needs_independent_confirmation_to_change_carry_state(self):
        text = "I pull my existing scarf up against the wind."
        model = Mock(side_effect=[
            json.dumps({"steps":[{"kind":"draw","item":"scarf","clause":1}]}),
            json.dumps({"invalid_steps":[],"reason":"","gear_bindings":[{"step":1,"commitment":"routine"}]}),
        ])
        self.assertEqual(interpret(model,"test",text,{})["steps"],[{"kind":"routine","evidence":text}])
        model = Mock(side_effect=[
            json.dumps({"steps":[{"kind":"draw","item":"Dagger","clause":1}]}),
            json.dumps({"invalid_steps":[],"reason":"","gear_bindings":[{"step":1,"commitment":"draw"}]}),
        ])
        self.assertEqual(interpret(model,"test","I draw the dagger from its sheath.",{})["steps"][0]["kind"],"draw")
