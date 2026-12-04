# SPDX-License-Identifier: AGPL-3.0-only
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Python"))
import circe_bridge
from campaign_memory import CampaignMemory
from conversation import conversation_topic, dialogue, dialogue_context
from ooc_routing import split_message
from pf2e_checks import CheckHandoffs


class ConversationTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        self.memory = CampaignMemory(root/"db", root/"player", root/"gm")
        self.addCleanup(self.memory.worker.shutdown)
        self.payload = {"actor":"Hero", "actor_uuid":"Actor.hero", "campaign":"test",
                        "hp":12,"maxHp":12,"potions":0,"autoArtwork":False}

    def store(self, player, gm, campaign="test"):
        with self.memory.connect() as db:
            turn = self.memory.store_turn(db, campaign, player, gm)
            db.execute("UPDATE turns SET processed=1 WHERE id=?", (turn,))

    def seed(self, campaign, npc, location, line):
        with self.memory.connect() as db:
            db.execute("INSERT INTO entities(campaign,category,name,updated) VALUES(?,'npc',?,0)", (campaign, npc))
        self.store(f"I greet {npc}.", f'You arrive at {location}. {npc} says, "{line}"', campaign)

    def follow(self, text, reply, campaign="test"):
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(circe_bridge, "LORE", None), \
                patch.object(circe_bridge, "assess_saved_scene", return_value={}), \
                patch.object(self.memory, "queue_extraction"), \
                patch.object(circe_bridge.RULESET,"mechanical_reply",side_effect=AssertionError("Planner called")), \
                patch.object(circe_bridge,"chat",return_value=reply) as chat:
            response = circe_bridge.gm_turn({**self.payload,"campaign":campaign,"text":text})
        chat.assert_called_once()
        self.assertEqual(response["text"], reply)
        return chat.call_args.args[1]

    def test_followups_use_partner_and_recent_topic_across_scenarios(self):
        cases = (
            ("watch", "Mara", "the watchtower", "You'll need proof you can handle what's up ahead.",
             "What sort of proof would satisfy you?", "A sealed letter from the captain will do."),
            ("dock", "Selki", "the port", "The ferry runs only at low tide.",
             '“When does that happen again?”', "Low tide is just after sunset."),
            ("shop", "Iona", "the apothecary", "The antidote takes time to prepare.",
             "I ask her how long it takes.", "The preparation takes an hour."),
        )
        for campaign, npc, place, topic, question, answer in cases:
            with self.subTest(npc=npc):
                self.seed(campaign, npc, place, topic)
                self.assertEqual(self.memory.scenes.snapshot(campaign)["conversation"], [npc])
                prompt = self.follow(question, f'She replies, "{answer}"', campaign)
                self.assertIn(f'"partner": "{npc}"', prompt)
                self.assertIn(topic, prompt)
                next_prompt = self.follow('"And why?"', f'{npc} pauses. "That is how it works."', campaign)
                self.assertIn(answer, next_prompt)

    def test_explicit_alias_switches_partner_and_farewell_clears_focus(self):
        self.seed("test","Mara","the archive","You need a letter.")
        with self.memory.connect() as db:
            npc = db.execute("INSERT INTO entities(campaign,category,name,updated) VALUES('test','npc','Selki',0)").lastrowid
            db.execute("INSERT INTO aliases VALUES(?, 'Archivist')", (npc,))
        self.store("I look around.", 'Mara says, "Maybe you could find a letter." Selki stands nearby.')
        prompt = self.follow('Archivist, when was the charter signed?', 'Selki answers, "Last winter."')
        self.assertIn('"partner": "Selki"', prompt)
        self.assertNotIn('"topic": "You need a letter."', prompt)
        self.assertEqual(self.memory.scenes.snapshot("test")["conversation"], ["Selki"])
        self.store("I say goodbye.", "Selki waves.")
        self.assertEqual(self.memory.scenes.snapshot("test")["conversation"], [])
        self.store("I go to the docks.", "You arrive at the docks.")
        self.assertIsNone(dialogue_context("And why?", self.memory.scenes.snapshot("test")))

    def test_mechanical_intent_and_quoted_parentheses(self):
        self.assertEqual(split_message('"What about (the missing key)?"'), ('"What about (the missing key)?"', []))
        for action in ('"You must let me through."', "I threaten her.",
                       "What is in there? I pick the lock.", "I ask her what is in there and grab the key."):
            self.assertIsNone(dialogue(action), action)

    def test_multi_intent_banter_answers_questions_and_keeps_context(self):
        cases = (
            ("Mara", "the watchtower", "You'll need proof that you're ready.",
             "How would you like me to prove myself? Or maybe if I smile very cutely you'll give me yours?",
             "A signed letter. A smile might brighten my watch, but it won't sign the letter."),
            ("Selki", "the docks", "The ferry may be late.",
             '“When does it leave? Do the fish get a timetable too?”',
             "At sunset. The fish keep their own hours."),
            ("Iona", "the apothecary", "The medicine costs two silver.",
             "I ask her: What does it taste like? Oh, brilliant. Does it also polish my boots?",
             "Bitter as bark. Your boots are safe."),
        )
        for npc, location, topic, question, answer in cases:
            with self.subTest(npc=npc):
                self.seed(npc, npc, location, topic)
                prompt = self.follow(question, f'{npc} replies, "{answer}"', npc)
                self.assertIn(topic, prompt)
                self.assertEqual(self.memory.scenes.snapshot(npc)["conversation"], [npc])
                self.assertIsNone(self.memory.gameplay.pending(npc, "Actor.hero"))

    def test_actual_actions_in_mixed_turns_still_reach_planner(self):
        self.seed("test", "Mara", "the gate", "The wall is rough stone.")
        for text in (
            '"Who built this?" I climb the wall using the cracks.',
            "When is your shift over? I try to pick the lock.",
            "Who is in charge? Could you let me through without a pass?",
            "I ask her who's inside and then try to climb the wall.",
        ):
            with self.subTest(text=text):
                self.assertIsNone(dialogue(text))
                with patch.object(circe_bridge, "MEMORY", self.memory), \
                        patch.object(circe_bridge.RULESET, "mechanical_reply", return_value={
                            "action":"reply", "setting":True, "text":"Handled by planner"}) as planner:
                    result = circe_bridge.gm_turn({**self.payload, "text":text})
                self.assertEqual(result["text"], "Handled by planner")
                self.assertEqual(planner.call_args.args[0], text)

        climb = '"Who built this?" I climb the rough stone wall using the cracks.'
        data = {**self.payload, "skillChecks":True,
                "character":{"type":"character", "skills":{"athletics":{"mod":4}}}}
        scene = self.memory.scenes.snapshot("test")
        with patch.object(circe_bridge, "chat", side_effect=AssertionError("Unexpected model call")) as chat:
            result = circe_bridge.RULESET.mechanical_reply(climb, chat, data, scene)
        self.assertEqual(result["check"]["statistic"], "athletics")

    def test_topic_attribution_does_not_cross_paragraphs_or_speakers(self):
        history = [{"player":"What records do you keep?", "gm":
                    'Mara says, "You still need proof."\n\nSelki continues recording entries.'},
                   {"player":"I ask Selki about the records.", "gm":
                    'Selki glances up from the ledger and replies, "These records are updated every evening."'}]
        self.assertEqual(conversation_topic(history[:-1], "Selki", ["Mara"]), "")
        self.assertEqual(conversation_topic(history, "Selki", ["Mara"]), "These records are updated every evening.")
        history.append({"player":"I ask her when they were last updated.", "gm":
                        'Selki flips back through a few pages in the ledger. "The latest entry is from two days ago." '
                        'She looks up. "Why do you ask?"'})
        self.assertEqual(conversation_topic(history, "Selki", ["Mara"]), "The latest entry is from two days ago.")

    def test_information_question_does_not_consume_pending_action(self):
        self.seed("test", "Mara", "the gate", "The gate is barred.")
        self.memory.gameplay.ask("test","Actor.hero","I try to open it.",[],"What are you opening?")
        self.follow("Why is it barred?", 'Mara says, "It is shut for repairs."')
        self.assertEqual(self.memory.gameplay.pending("test","Actor.hero")["original"], "I try to open it.")

    def test_explicit_intimidation_still_calls_planner_and_resolves_pronoun_target(self):
        self.seed("test","Mara","the gate","The gate is barred.")
        data = {**self.payload,"skillChecks":True,
                "character":{"type":"character","skills":{"intimidation":{"mod":5}}}}
        plan = {"action":"check","check":{"statistic":"intimidation","dc":15,"visibility":"public","target":"her"}}
        checks = CheckHandoffs()
        with patch.object(circe_bridge,"MEMORY",self.memory), patch.object(circe_bridge,"CHECKS",checks), \
                patch.object(circe_bridge.RULESET,"mechanical_reply",return_value=plan) as planner:
            offered = circe_bridge.gm_turn({**data,"text":"I threaten her to get through the gate."})
        planner.assert_called_once()
        self.assertEqual(offered["check"]["statistic"], "intimidation")
        initial = checks.pending[offered["check_id"]][1]
        self.assertTrue(initial["_check_context"]["target"].startswith("npc:"))
        self.assertIsNone(dialogue_context("And then?", {"conversation":["Mara","Selki"]}))
