# SPDX-License-Identifier: AGPL-3.0-only
import json
import threading
from unittest.mock import patch
from urllib.request import Request, urlopen

from test_retrieval import MemoryFixture
import circe_bridge
from encounter import available_opponents, encounter_proposal, encounter_state, narrative_context


SCENE = {"state": "none", "scene": "canal"}
HOSTILE = "Nera vaults the rail and lunges at you with her spear."


def combat_payload(npc, **extra):
    return {"campaign": "alpha", "actor_uuid": "Actor.hero", "actor": "Ari", "gmControl": True, "hp": 22, "maxHp": 22, "potions": 0,
            "combatState": SCENE, "combatSuggestions": True,
            "combatCandidates": [
                {"kind": "character", "bound": True, "token": "heroToken", "actor": "hero", "name": "Ari"},
                {"kind": "npc", "token": "neraToken", "actor": "nera", "name": "Nera",
                 "canonical": f"alpha:{npc}"},
            ], **extra}


def active(round_number=2, own_turn=True, **extra):
    return {"combatState": {"state": "active", "scene": "canal", "id": "canal",
                            "round": round_number, "turn": 0, "current": "Ari" if own_turn else "Nera",
                            "participantPrivateData": "hidden", "participating": True, "playerTurn": own_turn,
                            "order": [{"name": "Ari", "initiative": 20}, {"name": "Nera", "initiative": 18}], **extra}}


class EncounterTests(MemoryFixture):
    def setUp(self):
        super().setUp()
        self.npc = self.entity("Nera Stonemere", alias="Nera")

    def candidates(self, payload):
        return available_opponents(payload, encounter_state(payload), self.memory.entities("alpha"), "alpha")

    def test_exact_canonical_identity_in_its_own_campaign_and_ambiguity(self):
        payload = combat_payload(self.npc)
        other_token = {**payload["combatCandidates"][1], "token": "duplicate"}
        self.assertIn(self.npc, self.candidates(payload)["opponents"])
        payload["combatCandidates"].append(other_token)
        self.assertEqual(self.candidates(payload)["opponents"], {})
        payload["combatCandidates"].pop()
        payload["combatCandidates"][1]["canonical"] = f"beta:{self.npc}"
        self.assertEqual(self.candidates(payload)["opponents"], {})
        payload["combatCandidates"][1].pop("canonical")
        self.assertIn(self.npc, self.candidates(payload)["opponents"])
        self.entity("Nera Oakhill", alias="Nera")
        self.assertEqual(self.candidates(payload)["opponents"], {})
        self.assertFalse(self.candidates({**payload, "gmControl": False}))

    def test_proposal_requires_actual_non_dialogue_evidence_and_resolved_actors(self):
        candidates = self.candidates(combat_payload(self.npc))
        def offer(narration, evidence=None, hostility="engaged", opponents=None):
            return encounter_proposal({"hostility": hostility, "combat_evidence": evidence or narration,
                "combat_npcs": opponents or [self.npc]}, narration, candidates, SCENE, 10, "Ari")

        self.assertEqual(offer(HOSTILE)["opponents"], [{"npc": self.npc, "token": "neraToken", "actor": "nera"}])
        samples = [
            ("Nera drops behind the overturned cart and fires at Ari.", "engaged", True),
            ("Nera grips the knife but keeps it in its sheath.", "threat", False),
            ('Nera says, “I am coming for you.”', "threat", False),
            ('The herald announces, “Nera fires at you.”', "engaged", False),
            ("Nera could charge you if the signal comes.", "engaged", False),
            ("Nera told you of the battle fought at the ford.", "engaged", False),
            ("Nera fires into the empty practice yard.", "engaged", False),
            ("A scout rushes you from behind the wagon.", "engaged", False),
        ]
        for narration, hostility, expected in samples:
            with self.subTest(narration=narration):
                self.assertEqual(bool(offer(narration, hostility=hostility)), expected)
        self.assertIsNone(offer(HOSTILE, opponents=[999999]))
        self.assertIsNone(offer(HOSTILE, evidence="Nera strikes you."))

    def test_scene_assessor_uses_same_completed_narration_call(self):
        captured = {}
        def model(_model, _prompt, saved, **options):
            captured.update(json.loads(saved))
            self.assertEqual(options["format"]["properties"]["combat_npcs"]["items"]["enum"], [self.npc])
            index = next(int(i) for i, excerpt in captured["evidence_by_id"].items() if "lunges" in excerpt)
            return json.dumps({"movement": "none", "movement_evidence": 0, "conversation": "keep",
                               "conversation_evidence": 0, "hostility": "engaged",
                               "combat_evidence": index, "combat_npcs": [self.npc]})
        with patch.object(circe_bridge, "chat", side_effect=model) as call:
            metadata = circe_bridge.assess_saved_scene("I hold my ground.", HOSTILE, "the canal",
                self.candidates(combat_payload(self.npc))["opponents"])
        self.assertEqual(call.call_count, 1)
        self.assertEqual(captured["narration"], HOSTILE)
        self.assertEqual(metadata["combat_evidence"].rstrip("."), HOSTILE.rstrip("."))

    def test_after_restart_state_comes_from_tracker_and_origin_from_correctable_memory(self):
        turn = self.turn("I wait at the railing.", HOSTILE)
        state = encounter_state(active(4, False, originTurn=turn))
        self.memory = self.open_memory()
        context = narrative_context(state, self.memory, "alpha")
        self.assertEqual(context["opening_narration"], HOSTILE)
        self.assertEqual(context["round"], 4)
        self.assertFalse(context["player_turn"])
        self.assertNotIn("participantPrivateData", context)
        self.assertNotIn("opening_narration", narrative_context(state, self.memory, "beta"))
        self.memory.corrections.apply_command("alpha", f"(delete #{turn} | Incorrect opening)")
        self.assertNotIn("opening_narration", narrative_context(state, self.memory, "alpha"))
        self.assertEqual(narrative_context(encounter_state({"combatState": SCENE}), self.memory, "alpha"), {})
        self.assertIsNone(encounter_state(active(round_number=-1)))

    def test_combat_operation_is_deferred_to_native_sheet_or_tracker(self):
        attempt = {"kind": "move", "evidence": "I sprint to the gate."}
        with patch.object(circe_bridge,"gm_segment") as narrate:
            for own_turn in (True, False):
                data = combat_payload(self.npc, text=attempt["evidence"], **active(1, own_turn))
                result = circe_bridge.planned_progress(data, [attempt])
                self.assertIn("native" if own_turn else "Wait", result["text"])
            narrate.assert_not_called()

    def test_http_request_follows_live_tracker_and_returns_only_a_proposal(self):
        with self.memory.connect() as db:
            self.memory.store_turn(db, "alpha", "I enter the canal yard.", "You reach the canal yard.", scene_metadata={})
        snapshot = self.memory.scenes.snapshot("alpha")
        snapshot["actor_ids"] = [self.npc]
        outcome = {"hostility": "engaged", "combat_evidence": HOSTILE, "combat_npcs": [self.npc]}
        plan = {"steps": [{"kind": "routine", "evidence": "I wait beside the rail."}], "answers_pending": False}
        server = circe_bridge.BridgeServer(("127.0.0.1", 0), circe_bridge.TesterHandler)
        serving = threading.Thread(target=server.serve_forever, daemon=True)
        serving.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def post(data):
            request = Request(f"http://127.0.0.1:{server.server_port}/tester", json.dumps(data).encode(),
                              {"Content-Type": "application/json", "Origin": "http://localhost:30000"})
            with urlopen(request, timeout=5) as response:
                return json.load(response)

        with patch.object(circe_bridge,"MEMORY",self.memory), patch.object(circe_bridge,"interpret",return_value=plan), \
                patch.object(circe_bridge,"chat",return_value=HOSTILE), patch.object(self.memory,"queue_extraction"), \
                patch.object(circe_bridge,"assess_saved_scene",return_value=outcome) as assess, \
                patch.object(self.memory.scenes,"snapshot",return_value=snapshot):
            prepared = post(combat_payload(self.npc, action="gm", actionPlanning=1,
                                           text="I wait beside the rail.", autoArtwork=False))
            self.assertEqual(prepared["action"], "reply")
            self.assertEqual(prepared["encounter_proposal"]["player"], "heroToken")
            self.assertEqual(assess.call_args.args[1], HOSTILE)
            status = post(combat_payload(self.npc, action="gm", actionPlanning=1, text="(combat status)", **active(3, False)))
            self.assertEqual(status["text"], "Round 3. Nera is up.")
            status = post(combat_payload(self.npc, action="gm", actionPlanning=1, text="(combat status)", **active(4)))
            self.assertIn("your character’s turn", status["text"])
            self.assertEqual(assess.call_count, 1)
