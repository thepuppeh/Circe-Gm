# SPDX-License-Identifier: AGPL-3.0-only
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Thread
from unittest.mock import patch
from urllib.request import Request, urlopen

from test_retrieval import MemoryFixture
import circe_bridge
from inventory_history import claims_unverified_transaction


class InventoryHistoryTests(MemoryFixture):
    def payload(self, ident="purchase-00000000001"):
        return {"actor_uuid":"Actor.hero", "campaign":"freight", "transaction_id":ident,
                "receipt":{"kind":"buy", "item":"Dagger", "source":"Smith", "target":"Hero",
                           "quantity":2, "price_cp":40, "replaced":""}}

    def test_receipt_is_idempotent_after_restart_and_visible_as_confirmed_evidence(self):
        payload = self.payload()
        self.assertTrue(self.memory.inventory_history.begin(payload)["claimed"])
        self.assertFalse(self.memory.inventory_history.record(payload)["duplicate"])
        self.memory = self.open_memory()
        self.assertTrue(self.memory.inventory_history.record(payload)["duplicate"])
        self.assertIn("error", self.memory.inventory_history.begin(payload))
        with self.memory.connect() as db:
            rows = db.execute("SELECT event,processed FROM turns WHERE campaign='freight'").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["processed"])
        self.assertIn("2 × Dagger from Smith for 4 sp", rows[0]["event"])

    def test_serializes_mutations_and_rejects_replayed_or_forged_receipts(self):
        first = self.payload()
        second = self.payload("purchase-00000000002")
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(self.memory.inventory_history.begin, [first, second]))
        winner = (first, second)[next(i for i, result in enumerate(results) if result.get("claimed"))]
        self.assertEqual(sum(bool(result.get("claimed")) for result in results), 1)
        with self.assertRaisesRegex(ValueError, "No matching"):
            self.memory.inventory_history.record({**winner, "actor_uuid":"Actor.other"})
        with self.assertRaisesRegex(ValueError, "quantity or price"):
            self.memory.inventory_history.record({**winner, "receipt":{**winner["receipt"],"price_cp":-1}})
        self.assertTrue(self.memory.inventory_history.record(winner)["recorded"])
        with self.assertRaisesRegex(ValueError, "different receipt"):
            self.memory.inventory_history.record({**winner, "receipt":{**winner["receipt"],"quantity":1}})

    def test_open_claim_survives_restart_and_can_be_closed_without_mutation(self):
        payload = self.payload()
        self.memory.inventory_history.begin(payload)
        self.memory = self.open_memory()
        self.assertIn("open", self.memory.inventory_history.begin(self.payload("purchase-00000000002"))["error"])
        self.assertFalse(self.memory.inventory_history.close({**payload,"actor_uuid":"Actor.other"})["closed"])
        self.assertTrue(self.memory.inventory_history.close(payload)["closed"])
        with self.assertRaisesRegex(ValueError, "No matching"):
            self.memory.inventory_history.record(payload)
        self.assertEqual(self.memory.recent("freight"), [])

    def test_disconnected_claim_is_visible_only_to_owner_and_retired_ids_cannot_restart(self):
        payload = self.payload()
        self.assertTrue(self.memory.inventory_history.begin(payload)["claimed"])
        self.memory = self.open_memory()
        self.assertEqual(self.memory.inventory_history.status(payload)["open_id"], payload["transaction_id"])
        self.assertIsNone(self.memory.inventory_history.status({**payload,"actor_uuid":"Actor.other"})["open_id"])
        self.assertTrue(self.memory.inventory_history.close(payload)["closed"])
        self.assertIn("closed after review", self.memory.inventory_history.begin(payload)["error"])
        self.assertEqual(self.memory.recent("freight"), [])

    def test_close_cannot_be_undone_by_a_delayed_claim(self):
        payload = self.payload()
        self.assertTrue(self.memory.inventory_history.close(payload)["closed"])
        self.assertIn("error", self.memory.inventory_history.begin(payload))
        self.assertIsNone(self.memory.inventory_history.status(payload)["open_id"])

    def test_native_inventory_requests_are_served_while_narration_holds_the_bridge_lock(self):
        server = circe_bridge.BridgeServer(("127.0.0.1", 0), circe_bridge.TesterHandler)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def post(action, inventory):
            payload = {**inventory, "actor":"Hero", "hp":1, "maxHp":2, "potions":0, "action":action}
            request = Request(f"http://127.0.0.1:{server.server_port}/tester", json.dumps(payload).encode(),
                              {"Content-Type":"application/json", "Origin":"http://localhost:30000"})
            with urlopen(request, timeout=5) as response:
                return json.load(response)

        first = self.payload()
        second = self.payload("purchase-00000000002")
        with patch.object(circe_bridge, "MEMORY", self.memory), server.command_lock:
            self.assertTrue(post("inventory-begin", first)["claimed"])
            self.assertIn("open", post("inventory-begin", second)["error"])
            self.assertTrue(post("inventory-receipt", first)["recorded"])
            self.assertTrue(post("inventory-receipt", first)["duplicate"])
            self.assertTrue(post("inventory-begin", second)["claimed"])
            self.assertTrue(post("inventory-close", second)["closed"])

    def test_native_healing_roll_is_one_receipt_and_cannot_record_overhealing(self):
        healing = {"rolled":8, "before":17, "after":18, "max":18, "message_id":"abcdefghijk12345"}
        payload = self.payload()
        payload["receipt"].update(kind="use",item="Healing Potion (Minor)",quantity=1,price_cp=0,healing=healing)
        self.memory.inventory_history.begin(payload)
        invalid = {**payload, "receipt":{**payload["receipt"],"healing":{**healing,"after":25}}}
        with self.assertRaisesRegex(ValueError, "healing verification"):
            self.memory.inventory_history.record(invalid)
        self.assertIn("restored 1 HP", self.memory.inventory_history.record(payload)["text"])
        self.memory = self.open_memory()
        self.assertTrue(self.memory.inventory_history.record(payload)["duplicate"])
        different = {**payload,"transaction_id":"purchase-00000000002"}
        self.assertTrue(self.memory.inventory_history.begin(different)["claimed"])
        with self.assertRaisesRegex(ValueError, "already recorded"):
            self.memory.inventory_history.record(different)

    def test_backend_diagnostics_are_ooc_and_require_no_model(self):
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(circe_bridge, "chat", side_effect=AssertionError):
            result = circe_bridge.gm_turn({"text":"(retrieval status)", "campaign":"freight", "retrievalBackend":"lancedb"})
        self.assertTrue(result["setting"])
        self.assertIn("Selected backend: lancedb", result["text"])

    def test_completed_trade_claims_are_distinct_from_negotiation(self):
        self.assertTrue(claims_unverified_transaction("You pay 2 gp. The merchant slides over a wrench."))
        self.assertFalse(claims_unverified_transaction("If you pay 2 gp, the merchant is willing to sell."))
        self.assertFalse(claims_unverified_transaction("Would you pay a little more?"))
        self.assertTrue(claims_unverified_transaction("You drink the healing potion. The vial is empty."))
        self.assertFalse(claims_unverified_transaction("If you drink the potion, its label says it will warm you up."))

    def test_inventory_and_activation_bypass_pending_clarifications(self):
        data = {"campaign":"freight", "actor_uuid":"Actor.hero", "inventoryActions":True,
                "character":{"inventory":[{"name":"Smokestick", "type":"consumable"}]}}
        self.memory.gameplay.ask("freight","Actor.hero","I try to climb.",[],"What surface are you climbing?")
        cases = (
            ("I check what equipment and money I currently possess.", "inventory-status", None),
            ("What am I carrying?", "inventory-status", None),
            ("I attempt to drink a minor healing potion.", "inventory-use", "minor healing potion"),
            ("I activate my Smokestick.", "inventory-use", "Smokestick"),
            ("I use Antidote (Lesser) on myself.", "inventory-use", "Antidote (Lesser)"),
            ("I quaff an elixir of life. (roll Medicine)", "inventory-use", "elixir of life"),
        )
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(circe_bridge, "chat", side_effect=AssertionError):
            for text, action, item in cases:
                with self.subTest(text=text):
                    result = circe_bridge.gm_turn({**data,"text":text})
                    self.assertEqual((result["action"], result.get("item")), (action, item))
        pending = self.memory.gameplay.pending("freight", "Actor.hero")
        self.assertEqual(pending["original"], "I try to climb.")
        self.assertEqual(self.memory.recent("freight"), [])

    def test_skill_actions_and_hypothetical_use_stay_out_of_inventory_activation(self):
        for text in ("I use Battle Medicine on Varek.", "I use my healer's toolkit to Treat Wounds.",
                     "I use a crowbar to force the lock.", "I drink a healing potion if the guard agrees.",
                     "I offer Varek a healing potion.", "I drink water."):
            with self.subTest(text=text):
                self.assertIsNone(circe_bridge.RULESET.inventory_action(text, {"inventoryActions":True}))

    def test_planner_cannot_offer_medicine_for_conditional_potion_activation(self):
        planned = '{"action":"check","statistic":"medicine","difficulty":"trained","visibility":"public"}'
        data = {"actor_uuid":"Actor.hero","skillChecks":True,
                "character":{"type":"character","skills":{"medicine":{"mod":5}}}}
        for text in ("I drink a healing potion if the guard agrees.", "I use a healing potion to treat my wounds."):
            result = circe_bridge.RULESET.mechanical_reply(text, lambda *args, **kwargs: planned, data)
            self.assertEqual(result["action"], "reply")
            self.assertIn("No Medicine check", result["text"])
        result = circe_bridge.RULESET.mechanical_reply("I Treat Wounds using my healer's toolkit.",
                                                        lambda *args, **kwargs: planned, data)
        self.assertEqual(result["check"]["statistic"], "medicine")
