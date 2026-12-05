# SPDX-License-Identifier: AGPL-3.0-only
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.request import Request, urlopen

from test_retrieval import MemoryFixture
from action_interpretation import interpret, validate
from circe_bridge import BridgeServer, TesterHandler
from merchant_profiles import discover_merchant
from location_hierarchy import settlement_record
import circe_bridge


class UnifiedInterpretationTests(MemoryFixture):
    def save(self, player, gm):
        with self.memory.connect() as db:
            return self.memory.store_turn(db,"alpha",player,gm)

    def test_only_operations_need_ordered_source_evidence(self):
        text = 'She stows her blade. “What ships are due today?”'
        plan = validate({"steps": [{"kind":"sheathe","item":"blade","clause":1,"span":[1,5]},
                                  {"kind":"dialogue","span":[70,80]}]}, text, {})
        self.assertEqual([step["kind"] for step in plan["steps"]], ["sheathe","dialogue"])
        self.assertNotIn("stows",plan["steps"][1]["evidence"])
        self.assertEqual(validate({"steps":[{"kind":"shop","span":[999,1000]}]}, text,{})["steps"][0]["kind"],"shop")
        with self.assertRaisesRegex(ValueError,"distinct, ordered"):
            validate({"steps":[{"kind":"sheathe","item":"blade","clause":1},
                               {"kind":"draw","item":"spear","clause":1}]},text,{})

    def test_verifier_can_reject_a_mutation_without_competing_routing(self):
        model = Mock(side_effect=[
            json.dumps({"steps":[{"kind":"buy","item":"rope","clause":1}]}),
            json.dumps({"invalid_steps":[1],"reason":"The price question gives no consent."}),
            json.dumps({"steps":[{"kind":"shop","item":"rope"}]}),
            json.dumps({"invalid_steps":[],"reason":"Asks for a price."}),
        ])
        trace = Mock()
        plan = interpret(model,"test","What would two lengths of rope cost?",{},trace=trace)
        self.assertEqual([step["kind"] for step in plan["steps"]],["shop"])
        self.assertTrue(any(call.args[0] == "validation" and not call.kwargs["accepted"]
                            for call in trace.call_args_list))

    def test_trade_requires_independent_goods_and_payment_direction(self):
        approval = json.dumps({"invalid_steps":[],"reason":"","trade_bindings":[
            {"step":1,"commitment":"give_goods_and_receive_payment"}]})
        model = Mock(side_effect=[
            json.dumps({"steps":[{"kind":"buy","item":"Spear","clause":1}]}), approval,
            json.dumps({"steps":[{"kind":"sell","item":"Spear","clause":1}]}), approval,
        ])
        plan = interpret(model,"test","Your three silver for the spear in my pack. Agreed.",{})
        self.assertEqual([step["kind"] for step in plan["steps"]],["sell"])

    def test_merchandise_read_cannot_be_repeated_as_free_narration(self):
        text = '"Good day! How many throwing knives are on offer?"'
        plan = validate({"steps":[{"kind":"shop","item":"throwing knives"},
                                  {"kind":"dialogue","clause":1}]},text,{})
        self.assertEqual([step["kind"] for step in plan["steps"]],["shop"])
        text = 'Do you sell rope? "How is your daughter?"'
        plan = validate({"steps":[{"kind":"shop","item":"rope","clause":1},
                                  {"kind":"dialogue","clause":2}]},text,{})
        self.assertEqual(plan["steps"][1]["evidence"],'"How is your daughter?"')

    def test_captured_dependency_failure_keeps_the_verified_price_read(self):
        text = '"Hey gorgeous how much does a simple dagger cost? nothing fancy just something I can buy off you right away?"'
        proposals = {"steps":[{"kind":"shop","target":"","span":[1,23]},
                              {"kind":"buy","item":"dagger","span":[9,9],"requires":[1]}]}
        model = Mock(side_effect=[json.dumps(proposals),
                                  json.dumps({"invalid_steps":[],"reason":"Asks for a price."})])
        plan = interpret(model,"test",text,{})
        self.assertEqual([step["kind"] for step in plan["steps"]],["shop"])
        self.assertIn("invalid prerequisite",plan["rejected"][0]["reason"])
        self.assertEqual(model.call_count,2)

    def test_rejected_operation_cannot_block_disjoint_dialogue_or_restore_later_operations(self):
        text = 'I ready my dagger. “Where is the watch post?” I go through the postern.'
        proposals = {"steps":[{"kind":"draw","item":"Dagger","clause":1},
                              {"kind":"dialogue","clause":2},
                              {"kind":"move","target":"the postern","clause":3,"requires":[1]}]}
        model = Mock(side_effect=[json.dumps(proposals),
            json.dumps({"invalid_steps":[1,3],"reason":"Only the question can proceed."})])
        plan = interpret(model,"test",text,{})
        self.assertEqual([(step["kind"],step["evidence"]) for step in plan["steps"]],
                         [("dialogue","“Where is the watch post?”")])

    def test_even_an_approved_transfer_needs_evidence_distinct_from_the_read(self):
        model = Mock(side_effect=[
            json.dumps({"steps":[{"kind":"shop","item":"rope","clause":1},
                                  {"kind":"buy","item":"rope","clause":1}]}),
            json.dumps({"invalid_steps":[],"reason":"","trade_bindings":[
                {"step":2,"commitment":"receive_goods_and_pay"}]}),
        ])
        plan = interpret(model,"test","What is a length of rope here?",{})
        self.assertEqual([step["kind"] for step in plan["steps"]],["shop"])
        self.assertIn("not distinct",plan["rejected"][0]["reason"])

    def test_separately_grounded_purchase_and_price_question_can_both_continue(self):
        model = Mock(side_effect=[
            json.dumps({"steps":[{"kind":"shop","item":"rope","clause":1},
                                  {"kind":"buy","item":"lantern","clause":2}]}),
            json.dumps({"invalid_steps":[],"reason":"","trade_bindings":[
                {"step":2,"commitment":"receive_goods_and_pay"}]}),
        ])
        plan = interpret(model,"test","What is a length of rope here? I'll buy one lantern at the marked price.",{})
        self.assertEqual([step["kind"] for step in plan["steps"]],["shop","buy"])

    def test_false_overlapping_inquiry_does_not_veto_independently_verified_purchase(self):
        model = Mock(side_effect=[
            json.dumps({"steps":[{"kind":"buy","item":"Needle","quantity":3,"clause":1},
                                  {"kind":"shop","span":[1,2]}]}),
            json.dumps({"invalid_steps":[2],"reason":"The customer already committed.",
                        "trade_bindings":[{"step":1,"commitment":"receive_goods_and_pay"}]}),
        ])
        plan = interpret(model,"test","Three needles for me at the stated price.",{})
        self.assertEqual([(step["kind"],step["quantity"]) for step in plan["steps"]],[("buy",3)])
        reviewer_request = json.loads(model.call_args_list[1].args[2])
        self.assertEqual(reviewer_request["proposed"]["1"]["kind"],"proposed_trade")

    def test_read_dependencies_are_ignored_and_a_malformed_operation_does_not_authorize_narration(self):
        text = 'I move the shipment. “What is left in my purse?”'
        plan = validate({"steps":[{"kind":"drop","clause":1},
                                  {"kind":"inventory","clause":2,"requires":[1]},
                                  {"kind":"dialogue","clause":1}]},text,{})
        self.assertEqual([step["kind"] for step in plan["steps"]],["inventory"])
        self.assertNotIn("requires",plan["steps"][0])
        text = 'I ready the shield. “What happened to the courier?”'
        plan = validate({"steps":[{"kind":"draw","item":"Shield"},
                                  {"kind":"dialogue","clause":2}]},text,{})
        self.assertEqual([(step["kind"],step["evidence"]) for step in plan["steps"]],
                         [("dialogue","“What happened to the courier?”")])

    def test_native_failure_can_resume_only_independent_parts(self):
        token = "test-abandoned-native-handoff"
        data = {"actor_uuid":"Actor.hero","campaign":"alpha"}
        after = [{"kind":"inventory"},{"kind":"check"},{"kind":"dialogue"},{"kind":"move"}]
        queued = {"expiry":float("inf"),"data":data,"steps":after,"state":"waiting"}
        with patch.dict(circe_bridge.ACTION_QUEUES,{token:queued}), patch.object(
            circe_bridge,"planned_progress",return_value={"action":"reply","text":"read"}) as progress:
            response = circe_bridge.resume_action_plan({**data,"plan_id":token,"plan_failed":True})
            self.assertEqual(response["text"],"read")
            self.assertEqual(progress.call_args.args[1],[after[0],after[2]])
            self.assertNotIn(token,circe_bridge.ACTION_QUEUES)

    def test_valid_read_survives_unnecessary_clarification(self):
        model = Mock(side_effect=[
            json.dumps({"steps":[{"kind":"shop","item":"rope"},
                                  {"kind":"lookup","reason":"Find the shop's price in campaign memory."},
                                  {"kind":"clarify","reason":"What price does the merchant charge?"}]}),
            json.dumps({"invalid_steps":[2],"reason":"The price belongs to the merchant."}),
        ])
        lookup = Mock()
        plan = interpret(model,"test","What is a length of rope here?",{},retrieve=lookup)
        self.assertEqual([step["kind"] for step in plan["steps"]],["shop"])
        lookup.assert_not_called()

    def test_pending_scope_preserves_independent_read_and_blocks_stale_answer(self):
        self.save("I enter the library.", "You enter the library.")
        initial = self.memory.scenes.snapshot("alpha")
        self.memory.gameplay.ask("alpha","Actor.hero","I try the archive lock.",[],
                                 "Which tool do you use?",action_id="lock",scene=initial)
        pending = self.memory.gameplay.pending("alpha","Actor.hero")
        self.assertTrue(self.memory.gameplay.in_scope(pending,initial))
        unrelated = validate({"pending":"unrelated","steps":[{"kind":"inventory"}]},
                             "What is in my pack?",{"pending":dict(pending)})
        self.assertFalse(unrelated["answers_pending"])
        self.save("I enter the courtyard.", "You enter the courtyard.")
        self.assertFalse(self.memory.gameplay.in_scope(pending,self.memory.scenes.snapshot("alpha")))
        self.assertEqual(self.memory.gameplay.pending("alpha","Actor.hero")["action_id"],"lock")

    def test_repair_projects_shop_and_speaker_from_confirmed_visit(self):
        self.save("I visit Gullbridge.", "You arrive at Gullbridge.")
        with self.memory.connect() as db:
            scope, facts = settlement_record(db,"alpha","Gullbridge")
        shop = discover_merchant(self.memory.connect,"alpha",scope,facts,"outfitter")
        name = shop["shop"]
        speech = 'a canvas apron tied around his neck turns toward you'
        player = f"I enter {name}."
        gm = (f"You open the doors to {name}. You step onto the dusty plank floor. "
              f"A man in {speech}. \"Welcome to {name}!\" he says.")
        with self.memory.connect() as db:
            turn = self.memory.store_turn(db,"alpha",player,gm,scene_metadata={"movement":"arrival",
                "movement_evidence":"You step onto the dusty plank floor","destination":"the dusty plank floor",
                "conversation":"focus","speaker":"a canvas apron tied around his neck","conversation_evidence":speech,
                "_planned_movement":True})
            state = self.memory.scenes.active(db,"alpha")
            # Simulate the legacy projection while preserving its original evidence.
            db.execute("UPDATE campaign_scenes SET location=?,place=? WHERE id=?",
                       ("the dusty plank floor",json.dumps({"settlement":"Gullbridge","room":"the dusty plank floor"}),
                        state["id"]))
        reopened = self.open_memory()
        state = reopened.scenes.snapshot("alpha")
        self.assertEqual(state["place"]["building"],name)
        self.assertEqual(state["location_description"],"the dusty plank floor")
        self.assertEqual(state["speaker_id"],shop["id"])
        self.assertEqual(state["conversation"],[shop["name"]])
        self.assertEqual(state["last_turn"],turn)
        with reopened.connect() as db:
            self.assertEqual(db.execute("SELECT gm FROM turns WHERE id=?",(turn,)).fetchone()[0],gm)

    def test_read_only_http_requests_trace_context_without_mutating_campaign(self):
        model = Mock(side_effect=[json.dumps({"steps":[{"kind":"shop","item":"rope","target":"Keeper"}]}),
                                  json.dumps({"invalid_steps":[],"reason":"Availability question."})] * 2)
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ",{"CIRCE_REQUEST_TRACE_FILE":
                str(Path(folder)/"requests.jsonl")}), patch.object(circe_bridge,"MEMORY",self.memory), \
                patch.object(circe_bridge,"chat",model), BridgeServer(("127.0.0.1",0),TesterHandler) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                ids = []
                with self.memory.connect() as db:
                    for _ in range(2):
                        data = {"action":"gm","actor":"Hero","actor_uuid":"Actor.hero","campaign":"alpha",
                                "hp":12,"maxHp":12,"potions":0,"actionPlanning":1,"text":"Any rope available?",
                                "actionActors":[{"id":"shop","name":"Keeper","merchant":True,
                                                 "stock":[{"name":"Rope","quantity":2,"priceCp":100}]}]}
                        request = Request(f"http://127.0.0.1:{server.server_port}/tester",json.dumps(data).encode(),
                                          {"Content-Type":"application/json","Origin":"http://127.0.0.1:30000"})
                        with urlopen(request,timeout=10) as response:
                            ids.append(response.headers["X-Circe-Request"])
                            reply = json.load(response)
                            self.assertNotIn(ids[-1], reply["text"])
                        self.assertEqual(reply["action"],"reply")
                        self.assertIn("1 gp",reply["text"])
                    for table in ("turns","discovered_merchants","verified_inventory_transactions","pending_actions"):
                        self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0],0)
                self.assertEqual(len(set(ids)),2)
                traces = [json.loads(line) for line in (Path(folder)/"requests.jsonl").read_text(encoding="utf-8").splitlines()]
                for ident in ids:
                    self.assertTrue({"received","interpretation_context","proposal","validation","dispatch","response"} <=
                                    {event["event"] for event in traces if event["request"] == ident})
            finally:
                server.shutdown()
                thread.join()


class GeographyInterpretationTests(unittest.TestCase):
    def test_geography_read_does_not_authorize_travel(self):
        text="Could I see the next town from here?"
        plan=validate({"steps":[{"kind":"geography","approach":"nearby"}]},text,{})
        self.assertEqual(plan["steps"],[{"kind":"geography","approach":"nearby","evidence":text}])

    def test_geography_review_does_not_confuse_missing_facts_with_intent(self):
        question="What country governs Grimsby?"
        plan={"steps":[{"kind":"geography","approach":"location","target":"Grimsby"}]}
        model=Mock(side_effect=[json.dumps(plan),'{"intent":"atlas"}'])
        self.assertEqual(interpret(model,"test",question,{})["steps"][0]["kind"],"geography")
        model=Mock(side_effect=[json.dumps(plan),'{"intent":"routine"}'])
        self.assertEqual(interpret(model,"test","I shake the snow from my boots.",{})["steps"][0]["kind"],"routine")

    def test_grounded_atlas_read_survives_mixed_dialogue_verdict(self):
        question="I greet the ferryman and ask how far it is to Grimsby."
        plan={"steps":[{"kind":"geography","approach":"distance","target":"Grimsby"}]}
        model=Mock(side_effect=[json.dumps(plan),'{"intent":"dialogue"}'])
        context={"geography":{"places":[{"id":"grimsby","name":"Grimsby"}]}}
        self.assertEqual(interpret(model,"test",question,context)["steps"][0]["kind"],"geography")

    def test_current_journey_read_does_not_need_an_invented_origin(self):
        question="Where are we headed right now?"
        plan={"steps":[{"kind":"geography","approach":"journey","item":"Unverified origin"}]}
        model=Mock(side_effect=[json.dumps(plan),'{"intent":"atlas"}'])
        context={"geography":{"journey_destination":"Grimsby","position_known":True}}
        self.assertEqual(interpret(model,"test",question,context)["steps"],
                         [{"kind":"geography","approach":"journey","evidence":question}])

    def test_atlas_review_distinguishes_current_location_from_nearby_places(self):
        question="What towns are nearest our camp?"
        plan={"steps":[{"kind":"geography","approach":"position","target":"Camp"}]}
        model=Mock(side_effect=[json.dumps(plan),'{"intent":"atlas","topic":"nearby"}'])
        context={"geography":{"location":"Camp","position_known":True}}
        self.assertEqual(interpret(model,"test",question,context)["steps"],
                         [{"kind":"geography","approach":"nearby","evidence":question}])

    def test_grounded_atlas_fallback_remains_read_only_after_failed_review(self):
        question="How long would it take to walk to Grimsby?"
        plan={"steps":[{"kind":"geography","approach":"route","target":"Grimsby"}]}
        model=Mock(side_effect=[json.dumps(plan),'{"intent":"other"}']*3)
        context={"geography":{"places":[{"id":"grimsby","name":"Grimsby"}]}}
        self.assertEqual([step["kind"] for step in interpret(model,"test",question,context)["steps"]],["geography"])
        trip={"geography":{"journey_destination":"Grimsby","position_known":True}}
        model=Mock(side_effect=[json.dumps(plan),'{"intent":"other"}']*3)
        self.assertEqual([step["kind"] for step in interpret(model,"test",question,trip)["steps"]],["geography"])
