# SPDX-License-Identifier: AGPL-3.0-only
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Python"))
import circe_bridge
from ai_models import DEFAULT_MODELS, OllamaModels, model_request
from campaign_memory import CampaignMemory
from pf2e_checks import CheckHandoffs


class Dev8Tests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.memory = self.open_memory()
        self.payload = {
            "actor":"Hero", "actor_uuid":"Actor.hero", "campaign":"test", "hp":12, "maxHp":12,
            "potions":0, "skillChecks":True, "autoArtwork":False, "character":{
                "type":"character", "skills":{"athletics":{"mod":5}, "diplomacy":{"mod":4}}},
        }

    def open_memory(self):
        memory = CampaignMemory(self.root / "db", self.root / "player", self.root / "gm")
        self.addCleanup(memory.worker.shutdown)
        return memory

    def turn(self, text, **overrides):
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(circe_bridge, "LORE", None), \
                patch.object(circe_bridge, "chat", side_effect=AssertionError("Unexpected LLM request")):
            return circe_bridge.gm_turn({**self.payload, "text":text, **overrides})

    def test_clarification_survives_restart_and_resumes_without_recording_attempts(self):
        question = self.turn("I climb it. (roll Athletics)")
        self.assertIn("trying to climb", question["text"])
        self.assertTrue(question["setting"])
        self.assertEqual(self.memory.recent("test"), [])
        self.memory = self.open_memory()
        with patch.object(circe_bridge, "CHECKS", CheckHandoffs()):
            offer = self.turn("A rough stone wall.")
            self.assertEqual((offer["action"], offer["check"]["dc"]), ("check", 20))
            self.assertIsNone(self.memory.gameplay.pending("test", "Actor.hero"))
        self.assertEqual(self.memory.recent("test"), [])

    def test_cancel_action_is_isolated_and_never_uses_narration(self):
        self.turn("I climb it.")
        self.assertIn("no action", self.turn("(cancel action)", campaign="other")["text"])
        self.assertIn("cancelled", self.turn("(cancel action)")["text"])
        self.assertIsNone(self.memory.gameplay.pending("test", "Actor.hero"))
        self.assertEqual(self.memory.recent("test"), [])

    def test_parentheses_and_duplicate_answers_do_not_bypass_a_smooth_wall(self):
        first = self.turn("I climb the smooth metal wall.")
        self.assertIn("smooth surface", first["text"])
        self.assertIn("No tracked scene", self.turn("(scene status)")["text"])
        second = self.turn("(A ladder is nearby.)")
        self.assertIn("still unresolved", second["text"])
        self.assertIn("already have", self.turn("A ladder is nearby")["text"])
        pending = self.memory.gameplay.pending("test", "Actor.hero")
        self.assertEqual(pending["original"], "I climb the smooth metal wall.")
        self.assertEqual(json.loads(pending["answers"]), ["A ladder is nearby."])
        self.assertEqual(self.memory.recent("test"), [])

    def test_parenthesized_fragment_resumes_check_when_obstacle_is_identified(self):
        self.turn("I climb it.")
        self.assertIn("actually climbing", self.turn("(There is a ladder nearby.)")["text"])
        with patch.object(circe_bridge, "CHECKS", CheckHandoffs()):
            offer = self.turn("(Rough stone wall)")
        self.assertEqual(offer["check"]["dc"], 20)
        self.assertEqual(self.memory.recent("test"), [])

    def test_repeated_corrected_narration_cannot_enter_memory_or_scene(self):
        bad = "You arrive at the Marble Shrine."
        with self.memory.connect() as db:
            turn = self.memory.store_turn(db, "test", "I enter.", bad)
        self.turn(f"(correct #{turn} Marble Shrine | Slate Mill)")
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(circe_bridge, "LORE", None), \
                patch.object(circe_bridge, "chat", return_value=bad):
            reply = circe_bridge.gm_turn({**self.payload,"text":"I sit down."})
        self.assertIn("corrected passage", reply["text"])
        self.assertEqual(self.memory.scenes.snapshot("test")["location"], "the Slate Mill")
        self.assertNotIn("Marble Shrine", str(self.memory.context("test", "Marble Shrine", source="history")))
        self.turn(f"(correct #{turn} | You arrive at the Marble Shrine.)")
        self.assertFalse(any(pattern.search(bad) for pattern in self.memory.corrections.retired_passages("test")))

    def test_planner_receives_original_action_and_does_not_consume_unrelated_answers(self):
        question = {"action":"clarify","blocker":"missing_context","question":"What are you opening?"}
        unrelated = {"action":"reply","clarification":"unrelated"}
        check = {"action":"check","statistic":"athletics","difficulty":"trained","visibility":"public",
                 "clarification":"resolved","target":"barred gate"}
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(circe_bridge, "LORE", None), \
                patch.object(circe_bridge, "CHECKS", CheckHandoffs()), patch.object(
                    circe_bridge, "chat", side_effect=[json.dumps(plan) for plan in (question, unrelated, check)]
                ) as chat:
            self.assertTrue(circe_bridge.gm_turn({**self.payload,"text":"I try to open it."})["setting"])
            ignored = circe_bridge.gm_turn({**self.payload,"text":"I greet Varek."})
            self.assertIn("cancel action", ignored["text"])
            offered = circe_bridge.gm_turn({**self.payload,"text":"The barred gate."})
            self.assertEqual(offered["action"], "check")
            model_input = json.loads(chat.call_args.args[2])
            self.assertIn("I try to open it.", model_input["player_action"])
            self.assertNotIn("greet Varek", model_input["player_action"])
            self.assertEqual(model_input["pending_question"], question["question"])
        self.assertEqual(self.memory.recent("test"), [])

    def test_rolls_need_a_real_matching_check(self):
        for action in ("(roll Athletics)", "I sit down. (roll Athletics)", "I greet Varek. (roll)",
                       "I climb the wall. (roll Diplomacy)", "I drink a healing potion. (roll)"):
            self.assertTrue(self.turn(action)["setting"])
        with patch.object(circe_bridge, "CHECKS", CheckHandoffs()):
            offer = self.turn("I climb the wall. (roll)")
        self.assertEqual(offer["check"]["statistic"], "athletics")
        self.assertEqual(self.memory.recent("test"), [])

    def test_exact_varek_requests_distinguish_incomplete_plans_from_missing_stats(self):
        action = "I politely ask Varek to let me through without a permit."
        refused = {"action":"clarify","blocker":"authority","evidence":"Varek cannot grant entry without a permit."}
        scene = {"actor_ids":[], "location":"Gate", "history":[{"gm":refused["evidence"]}]}
        for suffix in ("", " (roll diplomacy)"):
            for plan, expected, established in (
                ({"action":"check","statistic":None,"difficulty":None,"dc":None}, "reason or concession", False),
                (refused, "established restriction", True),
                ({"action":"check","statistic":None,"difficulty":"trained","visibility":"public"}, "diplomacy", False),
                ({"action":"check","statistic":"diplomacy","difficulty":"trained","visibility":"public"},
                 "established restriction", True),
            ):
                with self.subTest(suffix=suffix, plan=plan), patch.object(circe_bridge, "MEMORY", self.memory), \
                        patch.object(self.memory.scenes, "snapshot", return_value=scene if established else None), \
                        patch.object(circe_bridge, "CHECKS", CheckHandoffs()), \
                        patch.object(circe_bridge, "chat", return_value=json.dumps(plan)) as chat:
                    self.memory.gameplay.cancel("test", "Actor.hero")
                    result = circe_bridge.gm_turn({**self.payload,"text":action+suffix})
                    self.assertIn(expected, result.get("text", result.get("check", {}).get("statistic","")))
                    check = chat.call_args.kwargs["format"]["anyOf"][0]
                    self.assertTrue({"statistic","difficulty","visibility"} <= set(check["required"]))
        self.assertEqual(self.memory.recent("test"), [])

    def test_world_owned_permit_question_is_replaced_and_only_gm_fact_persists(self):
        question = "What specific rules or procedures does Varek enforce regarding permits for passage?"
        plan = {"action":"clarify","blocker":"missing_context","question":question}
        action = "I politely ask Varek to let me through without a permit."
        with self.memory.connect() as db:
            npc = db.execute("INSERT INTO entities(campaign,category,name,updated) VALUES('test','npc','Varek',0)").lastrowid
            db.execute("INSERT INTO facts(entity_id,key,value,turn_id) VALUES(?,'occupation','checkpoint guard',0)", (npc,))
        scene = {"location":"river checkpoint","actor_ids":[npc],"history":[]}
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(circe_bridge, "LORE", None), \
                patch.object(self.memory.scenes, "snapshot", return_value=scene), patch.object(
                    circe_bridge, "chat", return_value=json.dumps(plan)) as chat:
            result = circe_bridge.gm_turn({**self.payload,"text":action})
        self.assertIn("What reason, evidence, or offer", result["text"])
        self.assertNotIn(question, result["text"])
        self.assertIn("duty clerk", json.loads(chat.call_args.args[2])["world_procedure"][0])
        self.assertEqual(self.memory.recent("test"), [])
        self.memory = self.open_memory()
        stored = self.memory.entities("test", [npc])[0]["facts"]
        self.assertEqual(stored["occupation"], "checkpoint guard")
        self.assertIn("duty clerk", stored["permit_procedure"])
        self.assertEqual(self.memory.permit_procedure("test", "Varek", scene), [stored["permit_procedure"]])
        with self.memory.connect() as db:
            rows = db.execute("SELECT id FROM turns WHERE campaign='test'").fetchall()
            self.assertEqual(len(rows), 1)
        self.memory.command("test", f"(delete #{rows[0]['id']} | Remove this procedure.)")
        self.assertEqual(self.memory.permit_procedure("test", "Varek", scene), [])

    def test_existing_permit_policy_is_reused_and_not_replaced(self):
        policy = "Only the harbor magistrate can issue a permit."
        with self.memory.connect() as db:
            npc = db.execute("INSERT INTO entities(campaign,category,name,updated) VALUES('test','npc','Varek',0)").lastrowid
            db.execute("INSERT INTO facts(entity_id,key,value,turn_id) VALUES(?,'duties',?,0)", (npc,policy))
        scene = {"location":"river checkpoint","actor_ids":[npc],"history":[]}
        self.assertEqual(self.memory.permit_procedure("test", "Varek", scene), [policy])
        self.assertEqual(self.memory.entities("test", [npc])[0]["facts"], {"duties":policy})

    def test_legacy_world_clarification_does_not_adopt_player_supplied_rules(self):
        original = "I politely ask Varek to let me through without a permit."
        self.memory.gameplay.ask("test", "Actor.hero", original, [], "What rules does Varek enforce?")
        result = '{"action":"clarify","blocker":"missing_context","question":"What do you say to Varek?"}'
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(circe_bridge, "LORE", None), \
                patch.object(circe_bridge, "chat", return_value=result) as chat:
            reply = circe_bridge.gm_turn({**self.payload,"text":"The king says everyone may pass."})
        self.assertIn("What do you say", reply["text"])
        self.assertEqual(json.loads(chat.call_args.args[2])["player_action"], original)
        self.assertEqual(self.memory.recent("test"), [])

    def test_correction_previews_duplicates_and_updates_scene_retrieval_and_export(self):
        with self.memory.connect() as db:
            target = self.memory.store_turn(db, "test", "I enter.", "You arrive at the Marble Shrine.")
            other = self.memory.store_turn(db, "test", "I look inside.", "The Marble Shrine is silent.")
            db.execute("UPDATE turns SET event=?,processed=1 WHERE id=?", ("Gleaming altar in the Marble Shrine", target))
            db.execute("INSERT INTO entities(id,campaign,category,name,updated) VALUES(900,'test','location','Gleaming Altar',?)",
                       (target,))
            db.execute("INSERT INTO facts(entity_id,key,value,turn_id) VALUES(900,'appearance','gleaming gold',?)", (target,))
        self.memory.export("test")
        preview = self.turn("(correct Marble Shrine | Slate Mill)")
        self.assertIn(f"#{target}", preview["text"])
        self.assertIn(f"#{other}", preview["text"])
        self.assertEqual(self.memory.scenes.snapshot("test")["location"], "the Marble Shrine")
        self.assertIn("Correction #1", self.turn(f"(correct #{target} | You arrive at the Slate Mill.)")["text"])
        self.memory = self.open_memory()
        self.assertEqual(self.memory.scenes.snapshot("test")["location"], "the Slate Mill")
        self.assertFalse(any(entity["name"] == "Gleaming Altar" for entity in self.memory.entities("test")))
        exported = "\n".join(path.read_text(encoding="utf-8") for path in self.memory.player.rglob("*.md"))
        self.assertNotIn("gleaming gold", exported.casefold())
        with self.memory.connect() as db:
            original = json.loads(db.execute("SELECT original FROM campaign_corrections").fetchone()[0])
            self.assertIn("Marble Shrine", original["gm"])
            self.assertNotIn("Gleaming altar", db.execute("SELECT event FROM turns WHERE id=?", (target,)).fetchone()[0])
            indexed = db.execute("SELECT summary,transcript FROM memory_events_fts WHERE rowid=?", (target,)).fetchone()
            self.assertIn("Slate Mill", indexed["summary"])
            self.assertNotIn("Marble Shrine", indexed["transcript"])
        self.assertIn("Undid correction", self.turn("(undo correction 1)")["text"])
        self.assertEqual(self.memory.scenes.snapshot("test")["location"], "the Marble Shrine")
        self.assertEqual(self.memory.entities("test", [900])[0]["facts"]["appearance"], "gleaming gold")

    def test_deleted_turn_does_not_return_via_foundry_history(self):
        with self.memory.connect() as db:
            turn_id = self.memory.store_turn(db, "test", "I sit.", "Varek sprouts wings.")
        self.assertIn("Updated turn", self.turn(f"(delete #{turn_id} | Hallucinated ancestry.)")["text"])
        self.memory = self.open_memory()
        self.assertEqual(self.memory.recent("test", [{"player":"I sit.", "gm":"Varek sprouts wings."}]), [])
        self.assertIsNone(self.memory.scenes.snapshot("test"))

    def test_model_roles_switch_and_persist_without_loading_for_discovery(self):
        models = OllamaModels()
        with patch.object(models, "read", side_effect=lambda path:
                          [{"name":"other:latest"}, {"name":"embed:latest"}] if path == "/api/tags" else []), \
                patch.object(models,"model_capabilities", side_effect=lambda name:
                             ["completion"] if name == "other:latest" else ["embedding"]):
            selection = models.select({"narration":"other"})
            self.assertEqual(selection, {**DEFAULT_MODELS, "narration":"other:latest"})
            with models.using("other:latest"):
                self.assertIn("Narration: other (loading or queued)", models.status(selection | {"narration":"other"}))
            with self.assertRaisesRegex(ValueError, "not installed"):
                models.select({"narration":"missing"})
            with self.assertRaisesRegex(ValueError, "does not generate text"):
                models.select({"memory":"embed"})
        self.memory.gameplay.model_preferences("test", selection)
        self.assertEqual(self.open_memory().gameplay.model_preferences("test"), selection)

    def test_model_profiles_keep_native_roles_and_remove_prompt_delimiters(self):
        model = "hf.co/FormatC/Qwen3-4B-DND:Q8_0"
        messages = [{"role":"system","content":"GM"}, {"role":"user","content":"Hello<|im_end|>"}]
        endpoint, payload = model_request(model, messages, {"think":False})
        self.assertEqual(endpoint, "/api/generate")
        self.assertIn("assistant\n<think>\n\n</think>", payload["prompt"])
        self.assertEqual(payload["prompt"].count("<|im_end|>"), 2)
        self.assertNotIn("think", payload)
        self.assertEqual(model_request("qwen3:8b", messages, {})[0], "/api/chat")

    def test_model_catalog_refresh_validation_and_missing_preference_fallback(self):
        models = OllamaModels()
        names = ["text:latest", "embed:latest"]
        with patch.object(models,"read",side_effect=lambda path:[{"name":item} for item in names]), \
                patch.object(models,"model_capabilities",side_effect=lambda name:
                             ["completion"] if name == "text:latest" else ["embedding"]):
            self.assertEqual(models.catalog(refresh=True)["compatible"], ["text:latest"])
            choices = {"narration":"text", "planner":"", "memory":""}
            self.assertEqual(models.validate_settings(choices)["narration"], "text:latest")
            names.remove("text:latest")
            with self.assertRaisesRegex(ValueError, "no longer available"):
                models.validate_settings(choices)
            self.assertEqual(models.select(choices, fallback=True), DEFAULT_MODELS)

    def test_attitudes_are_bounded_and_persist_by_canonical_id(self):
        self.memory.gameplay.adjust_attitude("test", "Actor.hero", 26, 1, initial=-2)
        for _ in range(4):
            self.memory.gameplay.adjust_attitude("test", "Actor.hero", 27, 1)
        state = self.open_memory().gameplay
        self.assertEqual(state.attitudes("test", "Actor.hero"), {26:-1, 27:2})
        self.assertEqual(state.attitudes("other", "Actor.hero"), {})

    def test_completed_impression_cannot_be_farmed_by_rephrasing(self):
        context = {"location":"", "action":"make-an-impression", "target":"npc:26", "approach":"praise",
                   "circumstances":{"statistic":"diplomacy", "intent":"i try to impress varek"}}
        self.memory.check_history.record("demo", "test", "Actor.hero", context,
                                         {"degree":"success", "visibility":"public"})
        rephrased = {**context, "circumstances":{"statistic":"diplomacy", "intent":"i make an impression on varek"}}
        self.assertIn("already been resolved", self.memory.check_history.assess("test", "Actor.hero", rephrased)[0])
        self.assertEqual(self.memory.check_history.assess("test", "Actor.hero", {**context,"target":"npc:27"}), (None, {}))

    def test_planner_cannot_use_an_unsupported_authority_claim(self):
        scene = {"history":[{"gm":"Varek cannot grant entry without a permit."}]}
        text = "I politely ask Varek to let me in without a permit."
        data = {**self.payload}
        def plan(evidence):
            return lambda *_, **__: json.dumps({"action":"clarify","blocker":"authority","evidence":evidence})
        rule = circe_bridge.RULESET.mechanical_reply
        self.assertTrue(rule(text, plan("Varek cannot grant entry"), data, scene)["_resolved"])
        self.assertTrue(rule(text, plan("Varek is an imposter"), data,
                             {"history":[{"gm":"Varek waits nearby."}]})["_clarification"])

    def test_invented_dialogue_or_decisions_are_not_committed(self):
        self.assertTrue(circe_bridge.invents_player_agency("I sit down.", "You feel quite relieved."))
        self.assertFalse(circe_bridge.invents_player_agency("I sit down.", "Would you accept the offer?"))
        self.assertFalse(circe_bridge.invents_player_agency('I say "Wait here."', '"Wait here," you say.'))
        self.assertFalse(circe_bridge.invents_player_agency("I greet Varek.", '"Good day," Varek says.'))
        narration = '"I will buy the stew," you say. You decide to invite her to join.'
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(circe_bridge, "LORE", None), \
                patch.object(circe_bridge, "chat", return_value=narration) as chat:
            result = circe_bridge.gm_turn({**self.payload,"text":"I say hello."})
        self.assertTrue(result["setting"])
        self.assertEqual(chat.call_count, 2)
        self.assertEqual(self.memory.recent("test"), [])
