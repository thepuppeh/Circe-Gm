# SPDX-License-Identifier: AGPL-3.0-only
import unittest

from test_retrieval import MemoryFixture
from merchant_profiles import discover_merchant, link_merchant, linked_actor, opening_profile, reserve_merchant, settlement_capacity
import circe_bridge
from unittest.mock import patch


def merchant(npc, occupation="blacksmith", **facts):
    return {"id":npc,"name":f"Trader {npc}","grounding":{"occupation":occupation,**facts}}


class MerchantProfilesTests(unittest.TestCase):
    def test_settlement_facts_control_capacity_and_professions(self):
        village = settlement_capacity({"population":"83","settlement_level":"1","settlement_type":"village",
                                       "geography":"isolated","merchant_professions":"outfitter"})
        city = settlement_capacity({"population":"4,200","settlement_level":"8","settlement_type":"city",
                                    "trade_connections":"prosperous port","culture":"dwarven smithing"})
        self.assertLess(village["merchantLimit"],city["merchantLimit"])
        self.assertEqual(village["professionLimits"]["smith"],0)
        self.assertGreater(city["professionLimits"]["smith"],0)

    def test_profile_is_seeded_and_respects_known_access(self):
        local = {"settlement":"Gullbridge","settlement_type":"city","settlement_level":"7",
                 "culture":"Tideward","resources":"iron","rarity_access":"uncommon"}
        first = opening_profile("a",merchant(3,wealth="wealthy"),local)
        self.assertEqual(first,opening_profile("a",merchant(3,wealth="wealthy"),local))
        self.assertNotEqual(first["seed"],opening_profile("b",merchant(3),local)["seed"])
        self.assertEqual(first["levelLimit"],7)
        self.assertEqual(first["rarity"],["common","uncommon"])
        self.assertEqual(first["context"]["culture"],"Tideward")


class MerchantDiscoveryTests(MemoryFixture):
    def test_commerce_provisions_three_types_and_links_existing_reservations(self):
        examples = (
            ("Reed Harbor","The Lowlands","apothecary","herbalist","uncommon"),
            ("Copper Ridge","High Range","smith","blacksmith","common"),
            ("Fox Crossing","East Road","outfitter","chandler","common"),
        )
        with patch.object(circe_bridge,"MEMORY",self.memory):
            for index,(town,region,profile,occupation,rarity) in enumerate(examples,1):
                campaign = f"merchant-{index}"
                self.entity(town,"location",campaign=campaign,settlement_type="town",
                            settlement_level=str(index),region=region,merchant_professions=occupation,rarity_access=rarity)
                self.memory.scenes.set_settlement(campaign,town)
                scene = self.memory.scenes.snapshot(campaign)
                settlement,local = circe_bridge.merchant_location(campaign,scene)
                shop = discover_merchant(self.memory.connect,campaign,settlement,local,profile)
                with self.memory.connect() as db:
                    self.memory.store_turn(db,campaign,f"I enter {shop['shop']}.",f"You enter {shop['shop']}.")
                step = {"kind":"shop","evidence":"What are your terms?"}
                data = {"actor_uuid":"Actor.hero","campaign":campaign,"inventoryActions":True,"gmControl":True,
                        "text":step["evidence"]}
                result = circe_bridge.planned_progress(data,[step])
                self.assertEqual(result["action"],"provision-merchant")
                proposal = result["merchant"]
                self.assertEqual(proposal["npc"],shop["id"])
                self.assertEqual(proposal["profile"],profile)
                self.assertEqual(proposal["location"]["region"],region)
                actor = str(index) * 16
                link_merchant(self.memory.connect,campaign,shop["id"],actor,proposal["generation"]["seed"])
                with self.assertRaisesRegex(ValueError,"already linked"):
                    link_merchant(self.memory.connect,campaign,shop["id"],"Z"*16,proposal["generation"]["seed"])
                reopened = self.open_memory()
                with reopened.connect() as db:
                    self.assertEqual(linked_actor(db,campaign,shop["id"]),actor)
                repeated = circe_bridge.planned_progress(data,[step])["merchant"]
                self.assertEqual(repeated["actorId"],actor)
                self.assertEqual(repeated["generation"],proposal["generation"])
                unrelated = {"id":"differentactor","name":shop["name"],"merchant":True,
                             "stock":[{"name":"Unrelated supply","quantity":1,"priceCp":20}]}
                repeated = circe_bridge.planned_progress({**data,"actionActors":[unrelated]},[step])["merchant"]
                self.assertEqual(repeated["actorId"],actor)

    def test_return_and_restart_reuse_slot_and_preserve_scope(self):
        local = {"population":"90","settlement_type":"village","merchant_professions":"smith"}
        first = reserve_merchant(self.memory.connect,"test",merchant(2),"a",local,"Stone Forge")
        self.assertEqual(first["shop"],"Stone Forge")
        reopened = self.open_memory()
        self.assertEqual(reserve_merchant(reopened.connect,"test",merchant(2),"a",{},"Different Shop"),first)
        self.assertIsNone(reserve_merchant(reopened.connect,"test",merchant(5),"a",{"population":"9000"},"Other"))
        self.assertIsNotNone(reserve_merchant(reopened.connect,"test",merchant(5),"b",local,"Other"))
        self.assertIsNone(reserve_merchant(reopened.connect,"test",merchant(6,"herbalist"),"c",local,"Herbalist"))

    def test_shop_location_returns_to_canonical_settlement(self):
        town = self.entity("Stoneford","location",population="810",settlement_type="town")
        self.entity("Stone Forge","location",settlement="Stoneford")
        with patch.object(circe_bridge,"MEMORY",self.memory):
            inside = circe_bridge.merchant_location("alpha",{"location":"Stone Forge"})
            outside = circe_bridge.merchant_location("alpha",{"location":"Stoneford"})
            self.assertEqual(circe_bridge.merchant_location("alpha",{"location":"Unnamed stall"}),("unlocated",{}))
        self.assertEqual(inside[0],f"location:{town}")
        self.assertEqual(inside[0],outside[0])

    def test_discovery_only_materializes_requested_profession_and_reuses_shop(self):
        local = {"settlement":"Stoneford","population":"700","merchant_professions":"smith outfitter"}
        first = discover_merchant(self.memory.connect,"test","a",local,"smith")
        self.assertEqual(first["shop"],"Stoneford Smithy")
        self.assertEqual(len(self.memory.entities("test")),1)
        reopened = self.open_memory()
        self.assertEqual(discover_merchant(reopened.connect,"test","a",local,"smith"),first)
        self.assertIsNone(discover_merchant(reopened.connect,"test","a",local,"apothecary"))
        self.assertEqual(len(reopened.entities("test")),1)
        self.assertEqual(reopened.entities("test")[0]["facts"]["occupation"],"blacksmith")
        self.assertTrue(discover_merchant(reopened.connect,"test","a",local,"outfitter"))
        self.assertEqual(len(reopened.entities("test")),2)

    def test_explicit_market_listing_stays_lazy(self):
        self.entity("Stoneford","location",population="810",settlement_type="town",merchant_professions="smith")
        with patch.object(circe_bridge,"MEMORY",self.memory):
            listing = circe_bridge.market_reply("alpha",{"location":"Stoneford"})
            self.assertIn("Shops you can look for: smithy",listing["text"])
            self.assertEqual(len(self.memory.entities("alpha")),1)
            reply = circe_bridge.market_reply("alpha",{"location":"Stoneford"},"blacksmith")
            self.assertIn("Stoneford Smithy",reply["text"])
            self.assertEqual(len(self.memory.entities("alpha")),2)
            self.assertEqual(circe_bridge.merchant_location("alpha",{"location":"Stoneford Smithy"})[1]["settlement"],
                             "Stoneford")

    def test_existing_shop_migration_keeps_profile_and_binds_an_interior(self):
        self.memory.scenes.set_settlement("alpha","Gullbridge")
        ident = self.entity("Doria",occupation="blacksmith")
        npc = {"id":ident,"name":"Doria","grounding":{"occupation":"blacksmith"}}
        profile = reserve_merchant(self.memory.connect,"alpha",npc,"name:gullbridge",{},"Gullbridge Smithy")
        # Reproduce a campaign created before the establishment tables existed.
        with self.memory.connect() as db:
            db.execute("DELETE FROM establishment_staff")
            db.execute("DELETE FROM establishments")
        reopened = self.open_memory()
        data = {"actor_uuid":"Actor.hero","actionActors":[{"id":"shop","name":"Doria","merchant":True,
                    "merchantIdentity":f"alpha:{ident}","stock":[{"name":"Dagger","type":"weapon","priceCp":20,"quantity":1}]}]}
        scene = {"location":"the interior of Gullbridge Smithy","place":{"settlement":"Gullbridge"},"conversation":[]}
        with patch.object(circe_bridge,"MEMORY",reopened):
            context = circe_bridge.action_context(data,"alpha",scene)
            self.assertEqual(context["shopkeeper"],"Doria")
            self.assertEqual(context["establishment"]["category"],"smithy")
            self.assertEqual(circe_bridge.shop_reply({"kind":"shop","stock_kind":"weapon"},context)["merchandise"]["item"],"Dagger")
            outside = circe_bridge.action_context(data,"alpha",{**scene,"location":"street outside Gullbridge Smithy"})
            self.assertNotIn("shopkeeper",outside)
        self.assertEqual(reserve_merchant(reopened.connect,"alpha",npc,"name:gullbridge",{},"Gullbridge Smithy"),profile)
