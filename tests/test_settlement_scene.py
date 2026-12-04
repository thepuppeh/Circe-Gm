# SPDX-License-Identifier: AGPL-3.0-only
import json
from unittest.mock import patch

from test_retrieval import MemoryFixture
from action_planning import interpret
import circe_bridge


class SettlementSceneTests(MemoryFixture):
    def arrive(self, player, destination):
        gm = f"You arrive at {destination}."
        with self.memory.connect() as db:
            self.memory.store_turn(db,"alpha",player,gm,scene_metadata={"movement":"arrival",
                "destination":destination,"movement_evidence":gm,"_planned_movement":True})

    def test_confirmed_arrival_initializes_market_and_preserves_nested_place(self):
        self.arrive("I make my way to Gullbridge.","Gullbridge")
        self.arrive("I head into Low Quays.","Low Quays")
        self.arrive("I go inside the Harbor Inn.","Harbor Inn")
        self.arrive("I walk upstairs to the guest room.","the guest room")
        reopened = self.open_memory()
        state = reopened.scenes.snapshot("alpha")
        self.assertEqual(state["place"],{"region":"Tideward Coast","settlement":"Gullbridge","district":"Low Quays",
                                          "building":"Harbor Inn","room":"the guest room"})
        with patch.object(circe_bridge,"MEMORY",reopened):
            listing = circe_bridge.market_reply("alpha",state)
            self.assertIn("Gullbridge",listing["text"])
            first = circe_bridge.market_reply("alpha",state,"smith")
            self.assertEqual(circe_bridge.market_reply("alpha",state,"smith"),first)
        with reopened.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM merchant_settlements").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT count(*) FROM discovered_merchants").fetchone()[0],1)

    def test_legacy_location_facts_and_transit_are_respected(self):
        self.entity("Stoneford","location",settlement_type="town",region="The Coast")
        self.entity("Old Quarter","location",place_type="district",settlement="Stoneford")
        self.entity("Blue Forge","location",place_type="building",district="Old Quarter")
        self.arrive("I step inside the Blue Forge.","Blue Forge")
        with self.memory.connect() as db:
            db.execute("UPDATE campaign_scenes SET place=NULL")
        reopened = self.open_memory()
        self.assertEqual(reopened.scenes.snapshot("alpha")["place"]["settlement"],"Stoneford")
        with reopened.connect() as db:
            db.execute("UPDATE campaign_scenes SET in_transit=1")
        with patch.object(circe_bridge,"MEMORY",reopened):
            self.assertIn("hasn't been established",circe_bridge.market_reply("alpha",reopened.scenes.snapshot("alpha"))["text"])
        self.assertIsNone(reopened.scenes.set_settlement("alpha","Gullbridge"))

    def test_failed_movement_preserves_current_settlement(self):
        self.arrive("I travel to Gullbridge.","Gullbridge")
        gm = "The gate stays shut. You fail to enter Wrenhold."
        with self.memory.connect() as db:
            self.memory.store_turn(db,"alpha","I try to enter Wrenhold.",gm,scene_metadata={
                "movement":"arrival","destination":"Wrenhold","movement_evidence":gm,"_verified_movement_failure":True,
                "_planned_movement":True})
        self.assertEqual(self.memory.scenes.snapshot("alpha")["place"]["settlement"],"Gullbridge")

    def test_literal_named_actor_movement_recovers_a_bad_model_excerpt(self):
        gm = "The road into Gullbridge is busy. Veyra steps through the gate into Gullbridge."
        signal = {"movement":"arrival","destination":"Gullbridge","movement_evidence":"The road into Gullbridge is busy.",
                  "_planned_movement":True,"_planned_destination":"Gullbridge","_player_actor":"Veyra"}
        with self.memory.connect() as db:
            self.memory.store_turn(db,"alpha","Veyra follows the road through the gate.",gm,scene_metadata=signal)
            self.memory.store_turn(db,"other","Veyra follows the road through the gate.",gm.replace("Veyra","A guard"),
                                   scene_metadata=signal)
        self.assertEqual(self.open_memory().scenes.snapshot("alpha")["place"]["settlement"],"Gullbridge")
        self.assertEqual(self.memory.scenes.snapshot("other")["place"],{})

    def test_manual_settlement_is_gm_only_without_moving_character(self):
        data = {"actionPlanning":1,"campaign":"alpha","text":"(set settlement Gullbridge)"}
        with patch.object(circe_bridge,"MEMORY",self.memory):
            self.assertIn("active Foundry GM",circe_bridge.gm_turn(data)["text"])
            command = circe_bridge.gm_turn({**data,"gmControl":True})
            self.assertIn("Gullbridge",command["text"])
        scene = self.open_memory().scenes.snapshot("alpha")
        self.assertEqual(scene["location"],"")
        self.assertEqual(scene["place"]["settlement"],"Gullbridge")

    def test_singleton_movement_recovers_reference_but_still_gets_reviewed(self):
        text = "Veyra follows the road through the gate into Gullbridge."
        invalid = json.dumps({"steps":[{"kind":"move","target":"Gullbridge","span":[70,72]}],"answers_pending":False})
        review = '{"decisions":[{"kind":"move","reason":"Confirmed player movement intent"}]}'
        with patch.object(circe_bridge,"chat",side_effect=[invalid,invalid,review]) as model:
            plan = interpret(model,"test",text,{})
        self.assertEqual(plan["steps"][0]["evidence"],text)
        self.assertEqual(model.call_count,3)

    def test_planner_travel_context_does_not_confirm_arrival(self):
        self.memory.context("alpha","Veyra follows the road through the gate.",planned_destination="Gullbridge")
        self.assertTrue(self.memory.last_route["alpha"]["travel_intent"])
        self.assertIsNone(self.memory.scenes.snapshot("alpha"))
