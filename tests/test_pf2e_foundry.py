# SPDX-License-Identifier: AGPL-3.0-only
import json
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Python"))
import circe_bridge
from pf2e_checks import CheckHandoffs, basic_degree, checked_narration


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
            for action, text in (("drink", "I drink a minor healing potion."), ("status", "What's my HP?")):
                with self.subTest(action=action), patch.object(
                    circe_bridge, "chat", side_effect=AssertionError("Direct intent should skip the model")
                ) as chat:
                    self.assertEqual(
                        circe_bridge.gm_turn({**self.payload, "text": text}),
                        {"action": action},
                    )
                    chat.assert_not_called()
        self.assertEqual(self.adapter.direct_action("drink"), {"action": "drink"})
        self.assertIsNone(self.adapter.direct_action("unknown"))
        self.assertIsNone(self.adapter.mechanical_reply("I look around", lambda *a, **k: '{"action":"reply"}'))

    def test_potion_handler_rejects_misclassified_roleplay(self):
        varek = "I politely ask Varek to make an exception and let me through without a permit."
        for text in (varek, "I drink it.", "I drink water.", "I don't drink my healing potion.",
                     "I offer Varek a healing potion.", "I drink a minor healing potion if Varek lets me through."):
            with self.subTest(text=text):
                self.assertIsNone(self.adapter.mechanical_reply(text, lambda *a, **k: '{"action":"drink"}'))
        data = {**self.payload, "actor_uuid":"Actor.test", "skillChecks":True, "character":{
            "type":"character", "skills":{"diplomacy":{"mod":3}}}}
        plan = '{"action":"check","statistic":"deception","difficulty":"trained","visibility":"public"}'
        self.assertEqual(self.adapter.mechanical_reply(varek, lambda *a, **k: plan, data)["check"]["statistic"],
                         "diplomacy")
        no_dc = '{"action":"check","statistic":"diplomacy","visibility":"public"}'
        self.assertIn("reason or concession", self.adapter.mechanical_reply(varek, lambda *a, **k: no_dc, data)["text"])

    def test_check_handoff_validates_result_and_narrates_only_after_resolution(self):
        data = {**self.payload, "campaign": "test", "actor_uuid": "Actor.lyra", "skillChecks": True,
                "text": "I try to move the stuck lever.", "character": {**self.payload["character"],
                    "type": "character", "skills": {"athletics": {"mod": 8, "rank": 2}}}}
        plan = {"action": "check", "statistic": "athletics", "difficulty": "trained",
                "visibility": "public", "reason": "The wall is slippery."}
        checks = CheckHandoffs()
        with patch.object(circe_bridge, "MEMORY", None), patch.object(circe_bridge, "LORE", None), \
                patch.object(circe_bridge, "CHECKS", checks), patch.object(
                    circe_bridge, "chat", side_effect=[json.dumps(plan),
                        "The stubborn lever shifts with a dry scrape.", '{"outcome":true,"agency":true,"world":true}']
                ) as chat:
            offered = circe_bridge.gm_turn(data)
            self.assertEqual(offered["action"], "check")
            self.assertEqual(offered["check"]["dc"], 15)
            self.assertEqual(chat.call_count, 1)
            result = {"statistic": "athletics", "dc": 15, "die": 7, "modifier": 8, "total": 15,
                      "degree": "success", "source": "native"}
            wire = {**data, "check_id": offered["check_id"], "result": result}
            with self.assertRaises(ValueError):
                checks.finish({**wire, "actor_uuid": "Actor.other"})
            with self.assertRaises(ValueError):
                checks.finish({**wire, "result": {**result, "total": 19}})
            initial, verified = checks.finish(wire)
            reply = circe_bridge.gm_segment(initial, is_ooc=False, verified=verified)
            self.assertIn("stubborn lever shifts", reply["text"])
            self.assertEqual(chat.call_count, 3)
            self.assertIn("Binding verified athletics outcome: success", chat.call_args_list[1].args[1])
            with self.assertRaises(ValueError):
                checks.finish(wire)

    def test_degrees_including_natural_roll_adjustments(self):
        for die, total, dc, expected in (
            (2, 5, 15, "critical failure"), (7, 14, 15, "failure"),
            (8, 15, 15, "success"), (18, 25, 15, "critical success"),
            (20, 20, 25, "success"), (20, 20, 40, "failure"),
            (1, 16, 15, "failure"), (1, 26, 15, "success"),
        ):
            self.assertEqual(basic_degree(die, total, dc), expected)

    def test_public_procedure_questions_do_not_request_checks(self):
        examples = ("I ask Varek where to obtain a permit.",
                    "I politely ask Varek how I can apply for a permit?",
                    "I ask Varek where can I get a permit?")
        with patch.object(circe_bridge, "MEMORY", None), patch.object(circe_bridge, "LORE", None), \
                patch.object(circe_bridge, "chat", side_effect=[
                    '"I do not know," Varek says.', '{"outcome":true,"agency":true,"world":true}'] * 3) as chat:
            for question in examples:
                reply = circe_bridge.gm_turn({**self.payload,"text":question})
                self.assertEqual(reply["action"], "reply")
                self.assertNotIn("setting", reply)
            retry = circe_bridge.gm_turn({**self.payload,"text":examples[0]+" (roll diplomacy)"})
            self.assertIn("does not call", retry["text"])
            self.assertEqual(chat.call_count, len(examples) * 2)

    def test_verified_social_narration_is_checked_and_secret_outcomes_stay_neutral(self):
        models = {"narration":"circe-rp","planner":"qwen3:8b"}
        valid = 'Varek folds his arms. "I heard you. My answer is still no."'
        accepted = '{"outcome":true,"agency":true,"world":true}'
        rejected = '{"outcome":false,"agency":true,"world":true}'
        args = (models, "GM rules", "I ask Varek for entry.", [], {})
        for degree in ("critical failure","failure","success","critical success"):
            result = {"statistic":"diplomacy","degree":degree,"visibility":"public"}
            candidate = ('"Fair point. I will listen," Varek says.' if degree.endswith("success") else valid)
            with self.subTest(degree=degree), patch.object(circe_bridge,"chat",
                    side_effect=[candidate, rejected, candidate, rejected]) as chat:
                self.assertEqual(circe_bridge.narrate_guarded(*args, result, []), checked_narration(result))
                self.assertIn(f"outcome: {degree}.", chat.call_args_list[0].args[1])
        failed = {"statistic":"diplomacy","degree":"failure","visibility":"public"}
        with patch.object(circe_bridge,"chat",side_effect=[valid,accepted]):
            self.assertEqual(circe_bridge.narrate_guarded(*args, failed, []), valid)
        with patch.object(circe_bridge,"chat",side_effect=[valid, '"Fair point," Varek says.', accepted]):
            self.assertEqual(circe_bridge.narrate_guarded(*args, {**failed,"degree":"critical success"}, []),
                             '"Fair point," Varek says.')
        with patch.object(circe_bridge,"chat",return_value='You agree. "I will go," you say.') as chat:
            self.assertEqual(circe_bridge.narrate_guarded(*args, failed, []), checked_narration(failed))
            self.assertEqual(chat.call_count, 2)
        with patch.object(circe_bridge,"chat",side_effect=[
                'The other guards watch. "I can let you pass, but it will cost you."', valid, accepted]) as chat:
            self.assertEqual(circe_bridge.narrate_guarded(*args, failed, []), valid)
            self.assertEqual(chat.call_count, 3)
        with patch.object(circe_bridge,"chat",side_effect=["The fire crackles.",accepted]) as chat:
            secret = {**failed,"visibility":"secret","degree":"critical failure","die":1}
            self.assertEqual(circe_bridge.narrate_guarded(*args, secret, []), "The fire crackles.")
            self.assertNotIn("critical failure", str(chat.call_args_list))
        with patch.object(circe_bridge,"chat",side_effect=[
                '"Pay the fee at the wooden shack," Varek says.', '"The permit desk is here," Varek says.', accepted]):
            self.assertEqual(circe_bridge.narrate_guarded(models, "GM rules", "I ask where to obtain a permit.",
                [{"gm":"The permit desk is here."}], {}, None, []), '"The permit desk is here," Varek says.')

    def test_concurrent_handoff_can_resolve_only_once(self):
        checks = CheckHandoffs()
        scope = {"actor_uuid":"Actor.test", "campaign":"test"}
        plan = {"statistic":"athletics", "dc":15, "visibility":"public"}
        offer = checks.offer(scope, plan)
        payload = {**scope, "check_id":offer["check_id"], "result":{
            **plan, "die":11, "modifier":4, "total":15, "degree":"success", "source":"basic"}}

        def finish(_):
            try:
                checks.finish(payload)
            except ValueError:
                return False
            return True

        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(finish, range(16))), 1)

    def test_no_statistic_or_cancelled_check_cannot_narrate_a_success(self):
        plan = '{"action":"check","statistic":"athletics","difficulty":"trained","visibility":"secret"}'
        output = self.adapter.mechanical_reply("I climb the wall.", lambda *a, **k: plan, self.payload)
        self.assertIn("No roll", output["text"])
        handoffs = CheckHandoffs()
        scope = {"actor_uuid": "Actor.one", "campaign": "test"}
        offered = handoffs.offer(scope, {"statistic":"athletics","dc":15,"visibility":"secret"})
        self.assertEqual(handoffs.finish({**scope, "check_id":offered["check_id"], "cancelled":True}), (scope, None))

    def test_rejects_an_invented_dice_result(self):
        with patch.object(circe_bridge, "MEMORY", None), patch.object(circe_bridge, "LORE", None), \
                patch.object(circe_bridge, "chat", return_value="You rolled a 17.") as chat:
            output = circe_bridge.gm_turn({**self.payload, "text": "I walk to the table."})
        chat.assert_called_once()
        self.assertTrue(output["setting"])
        self.assertIn("left unchanged", output["text"])

    def test_failed_checks_cannot_be_overridden_and_secret_mechanics_are_redacted(self):
        failed = {"degree": "failure", "visibility": "public", "statistic":"athletics",
                  "roll_option":"action:climb"}
        self.assertIn("little purchase", checked_narration(failed))
        secret = {**failed, "degree": "success", "visibility": "secret"}
        self.assertEqual(checked_narration(secret), checked_narration({**secret, "degree":"failure"}))

    def test_social_check_preserves_intended_approach(self):
        data = {**self.payload, "actor_uuid":"Actor.test", "skillChecks":True, "character":{
            "type":"character", "skills":{slug:{"mod":4} for slug in ("diplomacy", "deception", "intimidation")}}}
        def planner(*args, **kwargs):
            return '{"action":"check","statistic":"intimidation","difficulty":"trained","visibility":"public"}'
        for action, expected in (
            ("I persuade the guard to listen.", "diplomacy"),
            ("I bluff my way past the guard.", "deception"),
            ("I threaten the guard.", "intimidation"),
        ):
            with self.subTest(action=action):
                reply = self.adapter.mechanical_reply(action, planner, data)
                self.assertEqual(reply["check"]["statistic"], expected)
        for action in ("I ask the guard for help.", "I don't threaten the guard.", "I lie down.",
                       'The guard says, "I threaten you."'):
            self.assertIn("What do you say", self.adapter.mechanical_reply(action, planner, data)["text"])

    def test_natural_climb_intent_uses_native_statistic_without_model_details(self):
        data = {**self.payload, "actor_uuid": "Actor.test", "skillChecks": True,
                "character": {"type": "character", "skills": {"ath": {"mod": 4, "rank": 1}}}}
        def unexpected(*args, **kwargs):
            self.fail("A deterministic Climb plan should not need a model decision")
        for text, dc in (("I attempt to climb a wall", 15),
                         ("I attempt to climb a nearby rough stone wall using the protruding stones as handholds.", 20)):
            with self.subTest(text=text):
                result = self.adapter.mechanical_reply(text, unexpected, data)
                self.assertEqual((result["check"]["statistic"], result["check"]["dc"]), ("athletics", dc))
                self.assertEqual(result["check"]["roll_option"], "action:climb")
        self.assertIsNone(self.adapter.mechanical_reply("I climb the stairs.", unexpected, data))
        self.assertIn("What are you trying to climb", self.adapter.mechanical_reply("I climb it.", unexpected, data)["text"])
        secret = self.adapter.mechanical_reply("I climb a wall. Make it a secret Athletics check.", unexpected, data)
        self.assertEqual(secret["check"]["visibility"], "secret")

    def test_check_diagnostics_distinguish_missing_statistic_dc_and_unsupported_action(self):
        data = {**self.payload, "actor": "test", "actor_uuid": "Actor.test", "skillChecks": True,
                "character": {"type": "character", "skills": {"ath": {"mod": 4}}}}
        scenarios = [
            ({"action":"check","statistic":"acrobatics","difficulty":"trained","visibility":"public"},
             "missing_statistic", "Foundry did not supply acrobatics"),
            ({"action":"check","statistic":"ath","difficulty":"unknown","dc":17,"visibility":"public"},
             "planner_invalid_dc", "What feature makes the task difficult"),
            ({"action":"clarify","blocker":"opposed"}, "unsupported_action", "Which target"),
        ]
        for plan, code, message in scenarios:
            with self.subTest(code=code), patch("builtins.print") as log:
                result = self.adapter.mechanical_reply("I attempt to shift the heavy mechanism.",
                    lambda *a, **k: json.dumps(plan), data)
                self.assertIn(message, result["text"])
                self.assertIn(f'"decision": "{code}"', log.call_args.args[1])
