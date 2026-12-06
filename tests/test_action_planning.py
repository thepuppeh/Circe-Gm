# SPDX-License-Identifier: AGPL-3.0-only
import json
import unittest
from unittest.mock import patch

from test_retrieval import MemoryFixture
import circe_bridge
from action_planning import interpret, merchant_plan, review_intent, settle_repeated_trade, trade_direction, validate


def step(kind, evidence, **fields):
    return {"kind":kind,"evidence":evidence,**fields}


def envelope(*steps, answers=False):
    return {"steps":list(steps),"answers_pending":answers}


class ActionValidationTests(unittest.TestCase):
    def test_commercial_restatement_does_not_queue_another_sale(self):
        text = "I accept the offer for my spear. I'll hand it over."
        plan = envelope(step("sell","I accept the offer for my spear.",item="my spear"),
                        step("sell","I'll hand it over.",item="Spear",target="Doria"))
        with patch.object(circe_bridge,"chat",return_value='{"quantity":1}') as model:
            settled = settle_repeated_trade(model,"test",text,{"shopkeeper":"Doria"},plan,observer=None)
        self.assertEqual(len(settled["steps"]),1)
        self.assertEqual(settled["steps"][0]["quantity"],1)
        with patch.object(circe_bridge,"chat",return_value='{"quantity":0}') as model:
            self.assertIsNone(settle_repeated_trade(model,"test",text,{"shopkeeper":"Doria"},plan,observer=None))

    def test_inventory_inquiry_without_conversation_or_executable_evidence(self):
        text = "Good evening! What weapons do you have for sale?"
        context = {"shopkeeper":"Doria","scene":{"conversation":[]},"actors":[]}
        proposal = json.dumps({"kind":"shop","stock_kind":"weapon"})
        with patch.object(circe_bridge,"chat",return_value=proposal) as model:
            plan = interpret(model,"test",text,context)
        self.assertEqual(plan["steps"][0]["kind"],"shop")
        self.assertEqual(plan["steps"][0]["stock_kind"],"weapon")
        self.assertEqual(model.call_count,1)
        with patch.object(circe_bridge,"chat",return_value='{"kind":"buy","item":"Spear"}') as model:
            self.assertIsNone(merchant_plan(model,"test",text,context,think=False))

    def test_whole_turn_narration_does_not_depend_on_quoted_evidence(self):
        text = "Veyra nods. ‘I’m glad you came. Will you stay?’ She smiles."
        plan = validate(envelope({"kind":"dialogue","clause":99,"evidence":"She is pleased."}),text,{})
        self.assertEqual(plan["steps"][0]["evidence"],text)
        split = validate(envelope({"kind":"routine","clause":3},{"kind":"dialogue"}),text,{})
        self.assertEqual(split["steps"],[step("dialogue",text)])
        with patch.object(circe_bridge,"chat",return_value='{"kind":"routine"}') as model:
            result = interpret(model,"test",text,{"structured_rp":True})
        self.assertEqual(result["steps"],[step("dialogue",text)])
        self.assertEqual(model.call_count,1)

    def test_token_spans_keep_mixed_dialogue_and_equipment_in_order(self):
        text = "‘Stay.’ I draw the dagger."
        speech = {"kind":"dialogue","span":[1,4]}
        draw = {"kind":"draw","span":[5,9],"item":"Dagger"}
        proposal = validate(envelope(speech,draw),text,{})
        self.assertEqual([row["evidence"] for row in proposal["steps"]],["‘Stay.’","I draw the dagger."])
        for invalid in ([5,10],[4,9],[True,9],[6,5]):
            with self.assertRaisesRegex(ValueError,"out of order"):
                validate(envelope(dict(speech),{**draw,"span":invalid}),text,{})
        with self.assertRaisesRegex(ValueError,"out of order"):
            validate(envelope({"kind":"draw","item":"Dagger"}),"I draw the dagger.",{})

    def test_structured_mixed_turn_requires_full_mechanical_plan(self):
        text = "I smile. I draw the dagger."
        raw = json.dumps(envelope({"kind":"routine","clause":1},{"kind":"draw","clause":2,"item":"Dagger"}))
        with patch.object(circe_bridge,"chat",side_effect=['{"kind":"plan_required"}',raw,raw]) as model:
            result = interpret(model,"test",text,{"structured_rp":True})
        self.assertEqual([row["kind"] for row in result["steps"]],["routine","draw"])
        self.assertEqual(model.call_count,3)

    def test_merchant_plan_rejects_malformed_quantity_before_verification(self):
        context = {"scene":{"conversation":["Smith"]},"actors":[{"name":"Smith","merchant":True}]}
        text = "I'd like to buy the chisel."
        invalid = json.dumps({"kind":"buy","quantity":True,"item":"Chisel","evidence":text})
        with patch.object(circe_bridge,"chat",return_value=invalid) as model:
            self.assertIsNone(merchant_plan(model,"test",text,context,think=False))
            self.assertEqual(model.call_count,1)

    def test_commerce_requires_a_verified_payer(self):
        agreed = {"committed":True,"otherwise":"unclear","goods_from":"player","money_from":"merchant","evidence":"We have a deal."}
        with patch.object(circe_bridge,"chat",return_value=json.dumps(agreed)) as model:
            self.assertEqual(trade_direction(model,"test","We have a deal.","We have a deal.",{}),"sell")
        unresolved = json.dumps({"recipient":"unknown","evidence":"We have a deal."})
        with patch.object(circe_bridge,"chat",side_effect=[json.dumps({**agreed,"money_from":"unknown"}),unresolved]) as model:
            self.assertEqual(trade_direction(model,"test","We have a deal.","We have a deal.",{}),"unclear")
        recipient = json.dumps({"recipient":"merchant","evidence":"We have a deal."})
        with patch.object(circe_bridge,"chat",side_effect=[json.dumps({**agreed,"money_from":"unknown"}),recipient]) as model:
            self.assertEqual(trade_direction(model,"test","We have a deal.","We have a deal.",{}),"sell")

    def test_wrong_direction_needs_two_grounded_verdicts_and_a_verified_source_item(self):
        text = "I'm handing over my chisel at the price you offered."
        sheet = {"actors":[{"name":"Smith","merchant":True}], "inventory":[{"name":"Chisel"}]}
        review = '{"decisions":[{"kind":"buy","reason":"Original direction"}]}'
        roles = json.dumps({"committed":True,"otherwise":"unclear","goods_from":"player",
                            "money_from":"merchant","evidence":"I'm handing over my chisel"})
        with patch.object(circe_bridge,"chat",side_effect=[review,roles,roles]) as model:
            plan = review_intent(model,"test",text,sheet,envelope(step("buy",text,item="Chisel")),observer=None)
        self.assertEqual(plan["steps"][0]["kind"],"sell")
        self.assertTrue(model.call_args.kwargs["think"])
        for context in ({**sheet,"inventory":[]},{**sheet,"action_tags":[{"tag":"buy"}]}):
            with patch.object(circe_bridge,"chat",side_effect=[review,roles]) as model:
                self.assertIsNone(review_intent(model,"test",text,context,
                                               envelope(step("buy",text,item="Chisel")),observer=None))
    def test_independent_review_blocks_disputed_transfer_direction(self):
        text = "I'll give you the usual price for that shovel."
        proposal = envelope(step("sell",text,item="Shovel"))
        with patch.object(circe_bridge,"chat",return_value='{"decisions":[{"kind":"buy","reason":"Player pays"}]}') as model:
            self.assertIsNone(review_intent(model,"test",text,{},proposal,observer=None))

    def test_disputed_traversal_requires_a_second_supported_check(self):
        text = "I balance along the loose stones above the stream."
        review = '{"decisions":[{"kind":"check","reason":"Unstable footing"}]}'
        sheet = {"statistics":{"acrobatics":{}}}
        check = dict(warranted=True,statistic="acrobatics",difficulty="trained",visibility="public",reason="Unstable footing")
        with patch.object(circe_bridge,"chat",side_effect=[review,json.dumps(check)]) as model:
            plan = review_intent(model,"test",text,sheet,envelope(step("move",text)),observer=None)
        self.assertEqual(plan["steps"][0]["statistic"],"acrobatics")
        check["statistic"] = "missing"
        with patch.object(circe_bridge,"chat",side_effect=[review,json.dumps(check)]) as model:
            self.assertIsNone(review_intent(model,"test",text,sheet,envelope(step("move",text)),observer=None))

    def test_price_review_preserves_read_only_merchant_route(self):
        text = "How much are the iron spikes?"
        proposal = envelope(step("dialogue",text))
        with patch.object(circe_bridge,"chat",return_value=(
            '{"decisions":[{"kind":"shop","reason":"Stock question","item":"Iron Spike"}]}'
        )) as model:
            plan = review_intent(model,"test",text,{},proposal,observer=None)
        self.assertEqual((plan["steps"][0]["kind"],plan["steps"][0]["item"]),("shop","Iron Spike"))
        proposal = envelope(step("dialogue",text))
        with patch.object(circe_bridge,"chat",return_value='{"decisions":[{"kind":"buy","reason":"wrong"}]}') as model:
            plan = review_intent(model,"test",text,{},proposal,observer=None)
        self.assertEqual(plan["steps"][0]["kind"],"dialogue")

    def test_invalid_plan_can_recover_only_as_a_verified_stock_inquiry(self):
        context = {"actors":[{"name":"Smith","merchant":True}]}
        text = "Got any nails left?"
        replies = ["{}"] * 3 + ['{"inquiry":true,"item":"Nails","target":"Smith"}']
        with patch.object(circe_bridge,"chat",side_effect=replies) as model:
            plan = interpret(model,"test",text,context)
        self.assertEqual(plan["steps"],[step("shop",text,item="Nails",target="Smith")])
        replies = ["{}"] * 3 + ['{"inquiry":false,"item":"Nails","target":"Smith"}']
        with patch.object(circe_bridge,"chat",side_effect=replies) as model:
            self.assertIsNone(interpret(model,"test","I buy three nails.",context))

    def test_exact_or_unambiguous_normalized_evidence_and_proposal_order(self):
        text = "Neris draws her daggr, then eyes the door."
        result = validate(envelope(step("draw","Neris draws her dagger",item="Dagger"),
                                   step("routine","then eyes the door")),text,{})
        self.assertIn("daggr", result["steps"][0]["evidence"])
        with self.assertRaisesRegex(ValueError,"out of order|skipped"):
            validate(envelope(step("routine","eyes the door"),step("draw","Neris draws her daggr",item="Dagger")),text,{})
        with self.assertRaisesRegex(ValueError,"ending"):
            validate(envelope(step("draw","Neris draws her daggr",item="Dagger")),text,{})

    def test_invalid_statistic_retries_and_lookup_provides_evidence(self):
        text = "I test the lock."
        replies = [envelope(step("check",text,statistic="arcana",difficulty="trained",visibility="secret",reason="locked")),
                   envelope(step("check",text,statistic="thievery",difficulty="trained",visibility="secret",reason="locked")),
                   envelope(step("check",text,statistic="thievery",difficulty="trained",visibility="secret",reason="locked"))]
        calls = []

        def fake(_model, _prompt, payload, **_):
            calls.append(json.loads(payload))
            return json.dumps(replies.pop(0))

        self.assertEqual(interpret(fake,"test",text,{"statistics":{"thievery":{}}})["steps"][0]["statistic"],"thievery")
        self.assertIn("arcana", calls[1]["rejected_proposal"])
        replies.extend([envelope(step("lookup",text,reason="watchtower coffer")),envelope(step("routine",text))])
        interpret(fake,"test",text,{},retrieve=lambda query:{"known":query})
        self.assertEqual(calls[-1]["lookup"],{"known":"watchtower coffer"})

    def test_second_pass_can_remove_an_unwarranted_check(self):
        text = "Would the guard let anyone across?"
        first = envelope(step("check",text,statistic="diplomacy",difficulty="trained",visibility="public",reason="guard"))
        second = envelope(step("dialogue",text))
        with patch.object(circe_bridge,"chat",side_effect=[json.dumps(first),json.dumps(second)]) as chat:
            result = interpret(chat,"test",text,{"statistics":{"diplomacy":{}}})
        self.assertEqual(result["steps"][0]["kind"],"dialogue")
        self.assertEqual(chat.call_count,2)

    def test_second_pass_can_cancel_a_misread_offer(self):
        text = "I wonder aloud if you would pay for this dagger."
        first = envelope(step("sell",text,item="Dagger",target="Neris"))
        second = envelope(step("dialogue",text))
        with patch.object(circe_bridge,"chat",side_effect=[json.dumps(first),json.dumps(second)]) as chat:
            result = interpret(chat,"test",text,{})
        self.assertEqual(result["steps"][0]["kind"],"dialogue")
        self.assertEqual(chat.call_count,2)

    def test_long_turn_rechecks_clauses_with_context_and_stops_at_uncertainty(self):
        text = "She greets the smith. She draws her dagger. She tries to get past it. She buys some rope."
        observed = []

        def fake(_model, _prompt, payload, **_):
            current = json.loads(payload)
            observed.append(current)
            if current["turn_context"].get("whole_turn"):
                return "{}"
            return json.dumps(envelope(step({1:"dialogue",2:"draw",3:"clarify"}[current["turn_context"]["current_clause"]],
                                            current["player"], item="Dagger", reason="What are you trying to get past?")))

        plan = interpret(fake,"test",text,{})
        self.assertEqual([step["kind"] for step in plan["steps"]],["dialogue","blocked"])
        self.assertEqual(observed[-1]["turn_context"]["earlier_intentions"],["dialogue"])

    def test_requires_must_point_to_an_earlier_verified_action(self):
        text = "I say hello. I put away the dagger."
        with self.assertRaisesRegex(ValueError, "Dependencies"):
            validate(envelope(step("dialogue","I say hello."),step("sheathe","I put away the dagger.",
                             item="Dagger",requires=[1])),text,{})

    def test_activation_cannot_consume_a_live_toolkit(self):
        text = "I use my healer's toolkit to Treat Wounds."
        sheet = {"inventory":[{"id":"kit","name":"Healer's Toolkit","type":"equipment"}]}
        with self.assertRaisesRegex(ValueError,"not a consumable"):
            validate(envelope(step("activate",text,item="kit")),text,sheet)


class PlannedTurnTests(MemoryFixture):
    def setUp(self):
        super().setUp()
        self.addCleanup(circe_bridge.ACTION_QUEUES.clear)
        handoffs = patch.object(circe_bridge,"CHECKS",circe_bridge.CheckHandoffs())
        handoffs.start()
        self.addCleanup(handoffs.stop)
        self.payload = {"campaign":"plan","actor_uuid":"Actor.hero","actionPlanning":1,"inventoryActions":True,
                        "skillChecks":True,"character":{"type":"character","inventory":[
                            {"name":"Dagger","id":"owned","quantity":1}],"skills":{"athletics":{"mod":5}}}}

    def test_structured_chat_splits_quotes_emotes_and_ooc_without_treating_contractions_as_quotes(self):
        payload = {**self.payload,"chatInterpretation":"structured"}
        with patch.object(circe_bridge,"MEMORY",self.memory), patch.object(
            circe_bridge,"planned_turn",return_value={"action":"reply","text":"RP"}
        ) as plan, patch.object(circe_bridge,"gm_segment",return_value={"action":"reply","text":"OOC"}) as ooc:
            circe_bridge.gm_turn({**payload,"text":"I don't think that's the rule."})
            self.assertTrue(ooc.call_args.kwargs["is_ooc"])
            self.assertTrue(ooc.call_args.args[0]["_plain_ooc"])
            plan.assert_not_called()
            circe_bridge.gm_turn({**payload,"text":"'I don't know (honestly).' (history)"})
            self.assertIn("(honestly)",plan.call_args.args[0]["text"])
            self.assertEqual(ooc.call_args.args[0]["text"],"(history)")
            circe_bridge.gm_turn({**payload,"text":"‘I’m ready (truly).’ Veyra bows.", "nativeRP":True})
            self.assertIn("(truly)",plan.call_args.args[0]["text"])
            circe_bridge.gm_turn({**payload,"text":"Veyra bows.", "chatInterpretation":"automatic"})
            self.assertEqual(plan.call_args.args[0]["text"],"Veyra bows.")

    def test_structured_unquoted_clarification_is_scoped_and_can_be_abandoned(self):
        self.memory.gameplay.ask("plan","Actor.hero","I climb.",[],"What surface are you climbing?")
        with patch.object(circe_bridge,"MEMORY",self.memory), patch.object(
            circe_bridge,"interpret",return_value=envelope(step("cancel_pending","I'll leave it alone."))
        ) as planner:
            result = circe_bridge.gm_turn({**self.payload,"chatInterpretation":"structured","text":"I'll leave it alone."})
        self.assertIn("set aside",result["text"])
        self.assertEqual(planner.call_args.args[3]["pending"]["original"],"I climb.")
        self.assertIsNone(self.memory.gameplay.pending("plan","Actor.hero"))

    def test_structured_unquoted_attempt_cannot_display_model_narration_or_write_a_turn(self):
        response = '{"kind":"attempt","answer":"You drink the draught."}'
        with patch.object(circe_bridge,"MEMORY",self.memory), patch.object(circe_bridge,"chat",return_value=response):
            result = circe_bridge.gm_turn({**self.payload,"chatInterpretation":"structured","text":"I drink the draught."})
        self.assertIn("quoted dialogue",result["text"])
        self.assertTrue(result["setting"])
        self.assertEqual(self.memory.recent("plan"),[])

    def test_merchant_quote_focus_and_attitudes_use_live_stock(self):
        dagger = {"name":"Dagger","id":"stock-dagger","quantity":2,"priceCp":20,"pricePer":1}
        merchant = {"name":"Doria","id":"smith","merchant":True,"stock":[dagger]}
        npc = {"name":"Doria","inclination":1}
        context = {"scene":{"conversation":["Doria"]},"npcs":[npc],"actors":[merchant],
                   "inventory":[],"displayed_item":dagger}
        for attitude,price in ((1,"1 sp 8 cp"),(0,"2 sp"),(-1,"2 sp 1 cp")):
            npc["inclination"] = attitude
            quote = circe_bridge.shop_reply(step("shop","How much?",item="that dagger"),context)
            self.assertIn(price,quote["text"])
            self.assertEqual(quote["merchandise"],{"merchant":"smith","item":"Dagger"})
            trade = circe_bridge.planned_inventory(step("buy","I accept.",item="it"),context)
            self.assertEqual(trade["command"]["fields"][:3],["Dagger","smith","1"])
        npc["inclination"] = -2
        self.assertIn("refuses",circe_bridge.shop_reply(step("shop","How much?"),context)["text"])
        self.assertIn("refuses",circe_bridge.planned_inventory(step("buy","I accept.",item="it"),context)["text"])

    def test_tag_does_not_authorize_an_opposite_transfer(self):
        text = "I'll consider making an offer. (sell)"
        with patch.object(circe_bridge,"MEMORY",self.memory), patch.object(
            circe_bridge,"interpret",return_value=envelope(step("buy","I'll consider making an offer.",item="Dagger"))
        ) as planner:
            reply = circe_bridge.gm_turn({**self.payload,"text":text})
        self.assertIn("disagree", reply["text"])
        self.assertEqual(planner.call_args.args[3]["action_tags"][0]["tag"],"sell")

    def test_cancel_group_rebuilds_scene_and_keeps_private_audit_after_restart(self):
        with self.memory.connect() as db:
            self.memory.store_turn(db,"plan","I enter the tower.","You arrive at the tower.")
            for player, gm in [("I enter a mill.","You arrive at the old mill."),
                               ("I greet the keeper.","A woman named Tess greets you.")]:
                turn = self.memory.store_turn(db,"plan",player,gm)
                db.execute("INSERT INTO campaign_exchanges VALUES(?,?,?,?,?)",
                           (turn,"group","Actor.hero","I enter the mill and greet the keeper.",0))
            db.execute("UPDATE turns SET event='The keeper named Tess',processed=1 WHERE id=?", (turn,))
        with patch.object(circe_bridge,"MEMORY",self.memory):
            denied = circe_bridge.gm_turn({**self.payload,"actor_uuid":"Actor.other","text":"(cancel that)"})
            self.assertIn("no latest", denied["text"])
            reply = circe_bridge.gm_turn({**self.payload,"text":"(cancel that)"})
        self.assertTrue(reply["clear_dialogue"])
        reopened = self.open_memory()
        self.assertEqual(len(reopened.scenes.snapshot("plan")["history"]),1)
        self.assertEqual(len(reopened.recent("plan")),1)
        with reopened.connect() as db:
            audits = db.execute("SELECT original FROM campaign_corrections WHERE campaign='plan'").fetchall()
        self.assertEqual(len(audits),2)
        self.assertTrue(any("Tess" in row[0] for row in audits))

    def test_mechanical_exchange_is_never_cancelled_as_text(self):
        turn = self.turn("I drink.","You drink the draught.",campaign="plan")
        with self.memory.connect() as db:
            db.execute("INSERT INTO campaign_exchanges VALUES(?,?,?,?,?)",
                       (turn,"group","Actor.hero","I drink.",1))
        with patch.object(circe_bridge,"MEMORY",self.memory):
            reply = circe_bridge.gm_turn({**self.payload,"text":"(retry)"})
        self.assertIn("Review it in Foundry",reply["text"])
        self.assertEqual(len(self.memory.recent("plan")),1)

    def test_retry_uses_the_previous_input_and_retires_the_original(self):
        turn = self.turn("I rest.","You watch the rain.",campaign="plan")
        with self.memory.connect() as db:
            db.execute("INSERT INTO campaign_exchanges VALUES(?,?,?,?,?)",
                       (turn,"group","Actor.hero","I rest. (memory status)",0))
        with patch.object(circe_bridge,"MEMORY",self.memory), patch.object(
            circe_bridge, "planned_turn", return_value={"action":"reply","text":"The rain eases.","exchange":"replacement"}
        ) as plan:
            result = circe_bridge.gm_turn({**self.payload,"text":"(retry)"})
        self.assertEqual(result["retired_exchange"],"group")
        self.assertEqual(plan.call_args.args[0]["text"],"I rest.")
        self.assertTrue(plan.call_args.args[0]["_regenerate"])
        self.assertEqual(self.memory.recent("plan"),[])

    def test_failed_retry_restores_the_original(self):
        turn = self.turn("I rest.","You watch the rain.",campaign="plan")
        with self.memory.connect() as db:
            db.execute("INSERT INTO campaign_exchanges VALUES(?,?,?,?,?)",
                       (turn,"group","Actor.hero","I rest.",0))
        with patch.object(circe_bridge,"MEMORY",self.memory), patch.object(
            circe_bridge, "planned_turn", side_effect=TimeoutError
        ):
            result = circe_bridge.gm_turn({**self.payload,"text":"(retry)"})
        self.assertIn("restored",result["text"])
        self.assertEqual(self.memory.recent("plan")[0]["gm"],"You watch the rain.")

    def test_shop_provisions_only_established_merchants_and_refuses_hostile(self):
        npc = {"id":8,"name":"Doria","aliases":["the smith"],"inclination":1,"grounding":{"occupation":"city blacksmith"}}
        context = {"scene":{"conversation":["the smith"]},"npcs":[npc],"actors":[]}
        inquiry = step("shop","What blades do you have?")
        read = circe_bridge.shop_reply(inquiry,context)
        self.assertIn("no verified stock",read["text"])
        result = circe_bridge.shop_reply(inquiry,context,provision=True)
        self.assertEqual((result["action"],result["merchant"]["profile"]),("provision-merchant","smith"))
        npc["inclination"] = -2
        self.assertIn("refuses", circe_bridge.shop_reply(inquiry,context)["text"])

    def test_inventory_leaves_existing_clarification_open(self):
        self.memory.gameplay.ask("plan","Actor.hero","I climb.",[],"What surface are you climbing?")
        text = "She compares the contents of her pack and purse."
        with patch.object(circe_bridge,"MEMORY",self.memory), patch.object(circe_bridge,"interpret",return_value=envelope(step("inventory",text))):
            result = circe_bridge.gm_turn({**self.payload,"text":text})
        self.assertEqual(result["action"],"inventory-status")
        self.assertEqual(self.memory.gameplay.pending("plan","Actor.hero")["original"],"I climb.")

    def test_failed_or_wrong_receipt_cannot_advance_equipment_then_check(self):
        draw, climb = "She unslings the dagger", "then climbs the slippery wall."
        plan = envelope(step("draw",draw,item="Dagger"),
                        step("check",climb,rule="climb",statistic="athletics",difficulty="trained",
                             visibility="public",reason="slippery wall"))
        with patch.object(circe_bridge,"MEMORY",self.memory), patch.object(circe_bridge,"interpret",return_value=plan):
            result = circe_bridge.gm_turn({**self.payload,"text":draw+", "+climb})
            self.assertEqual(result["command"],{"kind":"equip","fields":["owned"]})
            resume = {**self.payload,"plan_id":result["continuation"],"receipt_id":"unrelated"}
            self.assertIn("not been verified",circe_bridge.resume_action_plan(resume)["text"])
            receipt = {**self.payload,"transaction_id":"inventory-verified-1","receipt":{
                "kind":"equip","quantity":1,"item":"Dagger","price_cp":0,"source":"Hero","target":"","replaced":""}}
            self.memory.inventory_history.begin(receipt)
            self.memory.inventory_history.record(receipt)
            next_step = circe_bridge.resume_action_plan({**resume,"receipt_id":receipt["transaction_id"]})
            self.assertEqual(next_step["check"]["statistic"],"athletics")
            self.assertIn("expired",circe_bridge.resume_action_plan(resume)["text"])

    def test_merchant_context_resolves_alias_without_executing_a_price_question(self):
        with self.memory.connect() as db:
            self.memory.store_turn(db,"plan","I enter the shop.","You enter the shop. Neris greets you.")
        actors = [{"name":"Neris' stall", "npc":"Neris", "id":"merchant", "merchant":True}]
        text = "I'll pay her listed price for a torch."
        with patch.object(circe_bridge,"MEMORY",self.memory), patch.object(circe_bridge,"npc_social_context",
                return_value=[{"id":1,"name":"Neris","aliases":["Keeper"],"grounding":{},"facts":{}}]), \
                patch.object(circe_bridge,"interpret",return_value=envelope(step("buy",text,item="Torch",target="Keeper"))):
            result = circe_bridge.gm_turn({**self.payload,"text":text,"actionActors":actors})
        self.assertEqual(result["command"],{"kind":"buy","fields":["Torch","merchant","1"]})

    def test_scene_projection_accepts_third_person_movement_but_rejects_movement_during_dialogue(self):
        with self.memory.connect() as db:
            self.memory.store_turn(db,"plan","I enter the workshop.","You enter the workshop.")
            self.memory.store_turn(db,"plan","Countess Neris strides to the courtyard.","You enter the courtyard.",
                                   scene_metadata={"_planned_movement":True})
            self.memory.store_turn(db,"plan","I ask what lies outside.","You enter the forest.",
                                   scene_metadata={"_planned_movement":False})
        self.assertEqual(self.memory.scenes.snapshot("plan")["location"],"the courtyard")
