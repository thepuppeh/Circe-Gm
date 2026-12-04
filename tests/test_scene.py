# SPDX-License-Identifier: AGPL-3.0-only
import os
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from unittest.mock import Mock, patch

from test_retrieval import MemoryFixture
from memory_backup import copy_database, daily_snapshots, verify_snapshot
from memory_retrieval import size


EMPTY = {"entities": [], "event": "", "private_hook": ""}



SMOKE_PLAYER = 'I enter the tavern and approach Alden Flintbrook at the bar.'
SMOKE_NARRATION = (
    'The tavern is bustling with activity as you push open the heavy wooden door, the warm glow of lanterns spilling out into the cool night air. Inside, a mix of patrons are gathered around tables or clustered at the bar, their conversations and laughter rising above the clink of glasses and the sizzle of food cooking in the kitchen.\n'
    '\n'
    'Behind the bar, a rugged-looking man with salt-and-pepper hair pulled back in a short ponytail is pouring drinks for two women dressed in simple but well-made tunics. He has a sharp, keen look to him, his blue eyes seeming to take in everything happening in the taproom at once.\n'
    '\n'
    'As you approach, he glances up and gives you a nod of greeting. "Welcome in, friend," he says, his voice deep and friendly. "What can I get for you tonight?"\n'
    '\n'
    'His muscular forearms are exposed beneath rolled-up sleeves, covered in tattoos and scars that speak to a life spent on the sea. Despite the crowd, he seems completely at ease behind the bar, moving with practiced efficiency as he prepares another drink.\n'
    '\n'
    '"Name\'s Alden Flintbrook," he introduces himself with a smile. "I\'ve been running this place for a few years now. Let me know if there\'s anything you need."'
)



TURN12_PLAYER = "I leave the tavern and walk to Gullbridge's marketplace."
TURN12_NARRATION = (
    "You step out of the tavern into the crisp night air, leaving behind the warmth and noise of the crowded taproom. The cobblestone streets of Gullbridge are quiet at this late hour, but you can still hear distant sounds of laughter and music drifting from other establishments in the city's entertainment district.\n"
    '\n'
    'The walk to the marketplace is short, and soon you find yourself among the stalls and shops that line the central square. Even in the dim light of the moon, you can make out the various wares on display - fresh fruits and vegetables, bolts of fine cloth, gleaming weapons and armor.\n'
    '\n'
    'A few hardy merchants are still open for business, hoping to catch the trade of any late-night patrons looking for a deal. One, an elderly human woman with a kind face, looks up from her stall as you approach and gives you a friendly nod.\n'
    '\n'
    '"Looking for anything in particular tonight?" she asks, her voice warm and welcoming. "I\'ve got a nice selection of fresh herbs and spices, just in if you\'re interested."\n'
    '\n'
    'She gestures to the baskets behind her, filled with fragrant plants that fill the air with their scent.'
)


class SceneTests(MemoryFixture):
    def save(self, player, gm, campaign="alpha"):
        with self.memory.connect() as db:
            return self.memory.store_turn(db, campaign, player, gm)

    def test_turn_12_compound_travel_and_confirmed_marketplace_arrival(self):
        self.entity("Alden Flintbrook")
        self.entity("Gullbridge", "location")
        self.entity("tavern", "location")
        self.save("I enter the tavern.", "You enter the tavern. Alden Flintbrook greets you.")
        self.memory.context("alpha", TURN12_PLAYER)
        self.assertTrue(self.memory.last_route["alpha"]["travel_intent"])
        self.assertEqual(self.memory.scenes.snapshot("alpha")["location"], "tavern")
        turn = self.save(TURN12_PLAYER, TURN12_NARRATION)
        scene = self.memory.scenes.snapshot("alpha")
        self.assertEqual(scene["location"], "Gullbridge's marketplace")
        self.assertEqual(scene["started_turn"], turn)
        self.assertEqual(scene["conversation"], [])
        self.assertNotIn("Alden Flintbrook", scene["actors"])

    def test_startup_recovers_already_processed_turn_12(self):
        self.entity("Alden Flintbrook")
        self.save("I enter the tavern.", "You enter the tavern. Alden Flintbrook greets you.")
        old = self.memory.scenes.snapshot("alpha")
        turn = self.turn(TURN12_PLAYER, TURN12_NARRATION)
        with self.memory.connect() as db:
            db.execute("INSERT INTO campaign_scene_turns VALUES(?,?,2,0)", (turn, old["id"]))
            db.execute("UPDATE campaign_scenes SET step=2,last_turn=? WHERE id=?", (turn, old["id"]))
        self.memory = self.open_memory()
        fixed = self.memory.scenes.snapshot("alpha")
        self.assertEqual((fixed["started_turn"], fixed["location"]), (turn, "Gullbridge's marketplace"))
        self.assertFalse(fixed["actors"])
        with self.memory.connect() as db:
            self.assertEqual(tuple(db.execute("SELECT player,gm,processed FROM turns WHERE id=?", (turn,)).fetchone()),
                             (TURN12_PLAYER, TURN12_NARRATION, 1))
            self.assertEqual(db.execute("SELECT movement FROM campaign_scene_updates WHERE turn_id=?", (turn,)).fetchone()[0],
                             "arrival")

    def test_hypothetical_and_interrupted_travel_preserve_evidence_boundaries(self):
        self.entity("Lyra")
        self.save("I enter the inn.", "You enter the inn. Lyra greets you.")
        old = self.memory.scenes.snapshot("alpha")
        self.memory.context("alpha", "If the road clears, I would walk to the beacon.")
        self.assertFalse(self.memory.last_route["alpha"]["travel_intent"])
        self.save("I plan to walk to the beacon.", "You cannot reach the beacon. You remain inside the inn.")
        self.assertEqual(self.memory.scenes.snapshot("alpha")["id"], old["id"])
        turn = self.save("I leave the inn and head for the beacon.",
                         "You step out of the inn. A fallen tree blocks the road to the beacon.")
        transit = self.memory.scenes.snapshot("alpha")
        self.assertEqual(transit["started_turn"], turn)
        self.assertTrue(transit["in_transit"])
        self.assertEqual(transit["actors"], [])
        self.save("I walk over to the beacon.", "The beacon towers above you. The cobbled plaza opens around you.")
        self.assertEqual(self.memory.scenes.snapshot("alpha")["location"], "the beacon")

    def test_structured_evidence_can_complete_arrival_and_switch_conversation(self):
        self.entity("Lyra")
        self.entity("Rowan")
        self.save("I enter Old Inn.", "You enter Old Inn. Lyra greets you.")
        turn = self.save("I follow the old path.",
                         "Beyond the arch, the observatory opens around you. Rowan takes a seat and starts talking with you.")
        result = {**EMPTY, "scene_updates": [
            {"kind": "arrival", "subject": "the observatory", "evidence": "the observatory opens around you"},
            {"kind": "conversation", "subject": "Rowan", "evidence": "Rowan takes a seat and starts talking with you"},
        ]}
        self.memory.index(turn, Mock(return_value=result))
        state = self.memory.scenes.snapshot("alpha")
        self.assertEqual((state["started_turn"], state["location"]), (turn, "the observatory"))
        self.assertEqual(state["conversation"], ["Rowan"])
        self.assertNotIn("Lyra", state["actors"])

    def test_structured_arrival_cannot_promote_quoted_or_invented_outcome(self):
        self.save("I enter the inn.", "You enter the inn.")
        turn = self.save("I head for the beacon.", 'The guard says, “You will arrive at the beacon if you hurry.”')
        result = {**EMPTY, "scene_updates": [
            {"kind": "arrival", "subject": "the beacon", "evidence": "arrive at the beacon"},
            {"kind": "arrival", "subject": "the beacon", "evidence": "You enter the beacon"},
        ]}
        self.memory.index(turn, Mock(return_value=result))
        self.assertEqual(self.memory.scenes.snapshot("alpha")["location"], "the inn")

    def test_smoke_turn_with_indirect_arrival_and_late_npc_extraction(self):
        self.entity("Selene")
        self.save("I greet Selene.", "Selene greets you.")
        turn = self.save(SMOKE_PLAYER, SMOKE_NARRATION)
        before = self.memory.scenes.snapshot("alpha")
        self.assertEqual((before["location"], before["actors"]), ("the tavern", []))
        extracted = {"entities": [{
            "name": "Alden Flintbrook", "category": "npc", "relevance": "direct",
            "evidence": SMOKE_PLAYER, "facts": [],
        }], "event": "", "private_hook": ""}
        self.memory.index(turn, Mock(return_value=extracted))
        self.memory = self.open_memory()
        state = self.memory.scenes.snapshot("alpha")
        self.assertEqual(state["started_turn"], turn)
        self.assertEqual(state["actors"], ["Alden Flintbrook"])
        self.assertEqual(state["conversation"], ["Alden Flintbrook"])
        self.assertNotIn("Selene", str(self.memory.context("alpha", "I listen.")[0]))

    def test_startup_repairs_a_stale_processed_scene_without_rewriting_turn(self):
        self.entity("Selene")
        self.save("I greet Selene.", "Selene greets you.")
        with patch.object(self.memory.scenes, "arrival", return_value=("", 0)):
            turn = self.save(SMOKE_PLAYER, SMOKE_NARRATION)
        self.entity("Alden Flintbrook")
        with self.memory.connect() as db:
            db.execute("UPDATE turns SET processed=1 WHERE id=?", (turn,))
        stale = self.memory.scenes.snapshot("alpha")
        self.assertEqual((stale["location"], stale["conversation"]), ("", ["Selene"]))
        self.memory = self.open_memory()
        fixed = self.memory.scenes.snapshot("alpha")
        self.assertNotEqual(fixed["id"], stale["id"])
        self.assertEqual((fixed["started_turn"], fixed["location"]), (turn, "the tavern"))
        self.assertEqual(fixed["conversation"], ["Alden Flintbrook"])
        with self.memory.connect() as db:
            self.assertEqual(tuple(db.execute("SELECT player,gm,processed FROM turns WHERE id=?", (turn,)).fetchone()),
                             (SMOKE_PLAYER, SMOKE_NARRATION, 1))

    def test_opening_a_door_without_entering_does_not_change_scene(self):
        self.save("I enter Old Inn.", "You enter Old Inn.")
        self.save("I enter the bakery and approach Rowan.", "At the bakery you push open the door. You wait outside.")
        self.assertEqual(self.memory.scenes.snapshot("alpha")["location"], "Old Inn")

    def test_quote_first_self_introduction_switches_conversation_in_same_scene(self):
        self.entity("Lyra")
        self.entity("Rowan")
        self.save("I enter Old Inn.", "You enter Old Inn. Lyra greets you.")
        before = self.memory.scenes.snapshot("alpha")
        self.save("I approach Rowan.", '“My name is Rowan,” she introduces herself.')
        after = self.memory.scenes.snapshot("alpha")
        self.assertEqual(after["id"], before["id"])
        self.assertEqual(set(after["actors"]), {"Lyra", "Rowan"})
        self.assertEqual(after["conversation"], ["Rowan"])

    def test_persistent_scene_scopes_actors_dialogue_and_hooks(self):
        self.entity("Lyra", pronouns="she/her")
        self.entity("Alden", pronouns="he/him")
        self.entity("Silver Gate", "location")
        self.entity("Old Inn", "location")
        first = self.save("I enter Old Inn.", 'You enter Old Inn. Lyra says, “Welcome.”')
        old = self.memory.scenes.snapshot("alpha")
        self.assertEqual(old["conversation"], ["Lyra"])
        with self.memory.connect() as db:
            db.execute("UPDATE turns SET processed=1,private_hook='old hidden lead' WHERE id=?", (first,))
        public, private, history = self.memory.context("alpha", "I go to Silver Gate.")
        self.assertEqual(public["scene"]["proposed_destination"], "Silver Gate")
        self.assertNotIn("Lyra", str(public))
        self.assertEqual(history, [])
        self.assertEqual(private["tentative_future_hooks"], [])
        self.assertEqual(self.memory.scenes.snapshot("alpha")["location"], "Old Inn")

        self.save("I go to Silver Gate.", "Lyra waves to you. You arrive at Silver Gate. Alden greets you.")
        self.memory = self.open_memory()
        scene = self.memory.scenes.snapshot("alpha")
        self.assertNotEqual(scene["id"], old["id"])
        self.assertEqual(scene["location"], "Silver Gate")
        self.assertEqual(scene["actors"], ["Alden"])
        self.assertEqual(scene["conversation"], ["Alden"])
        public, private, history = self.memory.context("alpha", "I look around.")
        self.assertEqual({e["name"] for e in public["established_entities"]}, {"Alden", "Silver Gate"})
        self.assertEqual(private["tentative_future_hooks"], [])
        self.assertEqual(len(history), 1)
        self.assertNotIn("Welcome", str(history))
        self.assertNotIn("Lyra", str(history))
        self.assertIn("Silver Gate", self.memory.command("alpha", "(scene status)"))

    def test_quoted_and_blocked_arrivals_do_not_move_scene(self):
        self.entity("Old Inn", "location")
        self.entity("Silver Gate", "location")
        self.entity("Lyra")
        self.save("I enter Old Inn.", "You enter Old Inn. Lyra greets you.")
        before = self.memory.scenes.snapshot("alpha")
        self.save("I speak to Lyra.", 'Lyra says, “You arrive at Silver Gate if you follow the road.”')
        self.save("I go to Silver Gate.", "You cannot reach Silver Gate. You remain inside the inn.")
        self.save("(memory status)", "You enter Silver Gate.")
        after = self.memory.scenes.snapshot("alpha")
        self.assertEqual((after["id"], after["location"]), (before["id"], before["location"]))
        self.assertEqual(len(after["history"]), 3)

    def test_departure_conversation_expiry_and_campaign_scope(self):
        self.entity("Lyra", pronouns="she/her")
        self.entity("Lyra", campaign="beta")
        self.save("I enter Old Inn.", "You enter Old Inn. Lyra greets you.")
        self.save("I greet Lyra.", "You enter East Gate. Lyra greets you.", campaign="beta")
        with patch.dict(os.environ, {"CIRCE_SCENE_CONVERSATION_TURNS": "2"}):
            self.save("I ask her for tea.", "A cup is placed on the table.")
            self.save("I sip tea.", "The room is quiet.")
            self.assertEqual(self.memory.scenes.snapshot("alpha")["conversation"], ["Lyra"])
            self.save("I sip tea.", "The room is quiet.")
            self.assertEqual(self.memory.scenes.snapshot("alpha")["conversation"], [])
        self.save("I wave.", "Lyra leaves the inn.")
        self.assertEqual(self.memory.scenes.snapshot("alpha")["actors"], [])
        self.assertEqual(self.memory.scenes.snapshot("beta")["actors"], ["Lyra"])
        self.assertNotIn("Lyra", str(self.memory.context("alpha", "I ask her a question.")[0]))

    def test_unresolved_events_preserve_sources_and_ignore_claimed_resolution(self):
        self.entity("Lyra")
        first = self.save("I enter the inn.", "You enter the inn. The Silver Ledger remains missing.")
        self.save("I ask Lyra.", 'Lyra says, “You still need to recover a golden key.”')
        self.save("I leave for Silver Gate.", "You arrive at Silver Gate.")
        self.save("I listen.", 'Lyra says, “You recover the Silver Ledger.”')
        self.memory = self.open_memory()
        events = self.memory.scenes.snapshot("alpha")["open_events"]
        self.assertEqual([(e["topic"], e["source_turn"]) for e in events], [("Silver Ledger", first)])
        self.assertNotIn("Silver Ledger", str(self.memory.context("alpha", "I look around.")[0]["scene"]))
        finish = self.save("I lift the ledger.", "You recover the Silver Ledger.")
        self.assertEqual(self.memory.scenes.snapshot("alpha")["open_events"], [])
        with self.memory.connect() as db:
            event = db.execute("SELECT evidence,resolved_turn,resolution_evidence FROM campaign_open_events").fetchone()
        self.assertEqual(tuple(event), ("The Silver Ledger remains missing.", finish, "You recover the Silver Ledger."))

    def test_late_extraction_updates_only_the_current_scene(self):
        intro = {"entities": [{"name": "Kara", "category": "npc", "relevance": "direct", "evidence": "I greet Kara.",
                               "facts": []}], "event": "", "private_hook": ""}
        old = self.save("I greet Kara.", "You enter Old Inn. Kara greets you.")
        self.save("I leave the inn.", "You arrive at Silver Gate. The streets are quiet.")
        self.memory.index(old, Mock(return_value=intro))
        self.assertEqual(self.memory.scenes.snapshot("alpha")["actors"], [])
        new = self.save("I greet Kara.", "Kara greets you at Silver Gate.")
        self.memory.index(new, Mock(return_value=EMPTY))
        self.assertEqual(self.memory.scenes.snapshot("alpha")["actors"], ["Kara"])

    def test_context_budget_counts_scene_and_scene_history(self):
        self.entity("Lyra")
        self.save("I enter the inn.", "You enter Old Inn. Lyra greets you. The Silver Ledger remains missing.")
        with patch.dict(os.environ, {"CIRCE_MEMORY_CONTEXT_CHARS": "300", "CIRCE_HISTORY_CONTEXT_CHARS": "256"}):
            public, private, history = self.memory.context("alpha", "I wait.")
        self.assertLessEqual(size(public) + size(private), 300)
        self.assertLessEqual(size(history), 256)
        self.assertEqual(self.memory.last_route["alpha"]["context_chars"], size(public) + size(private) + size(history))


class ConsolidationBackupTests(MemoryFixture):
    def test_groups_preserve_all_transcripts_evidence_and_distinct_provenance(self):
        witnessed = "Witnessed: We saved the Silver Ledger."
        rumour = "Rumour: We saved the Silver Ledger."
        older = self.turn("I open the vault.", "The ledger is there.", "We recovered the brass seal.")
        for number in range(60):
            self.turn(f"I ask about the ledger and brass seal {number}.", "You consider the situation.", witnessed)
        self.turn("Rumour is unverified.", "A rumour spreads.", rumour)
        self.turn("Could it be?", "You wonder.", "Witnessed: We saved the Silver Ledger?")
        self.turn("Other campaign.", "Separate.", witnessed, campaign="beta")
        with self.memory.connect() as db:
            count = db.execute("SELECT count(*) FROM turns WHERE campaign='alpha'").fetchone()[0]
            groups = db.execute("SELECT count(*) FROM memory_event_groups WHERE campaign='alpha'").fetchone()[0]
            members = db.execute("SELECT count(*) FROM memory_event_members").fetchone()[0]
        self.assertEqual((count, groups, members), (63, 4, 64))
        self.assertIn("brass seal", self.memory.command("alpha", "(history brass seal)") or
                      self.memory.command("alpha", "(recall brass seal)"))
        with self.memory.connect() as db:
            self.assertEqual(db.execute("SELECT player FROM turns WHERE id=?", (older,)).fetchone()[0], "I open the vault.")
        self.assertIn("63 event summaries in 4 groups", self.memory.command("alpha", "(memory status)"))

    def test_retention_and_non_overwriting_recovery(self):
        self.turn("I greet Lyra.", "Lyra nods.", "Lyra greeted us.")
        folder = self.memory.base / "backups"
        folder.mkdir(exist_ok=True)
        for offset in range(1, 4):
            path = folder / f"campaign-{date.today() - timedelta(days=offset)}.sqlite3"
            copy_database(self.memory.db, path)
        manual = folder / "manual.sqlite3"
        copy_database(self.memory.db, manual)
        with patch.dict(os.environ, {"CIRCE_BACKUP_KEEP": "2"}):
            self.memory = self.open_memory()
            self.assertIn("Retention: 2", self.memory.command("alpha", "(memory backups)"))
        surviving = daily_snapshots(folder)
        self.assertEqual(len(surviving), 2)
        self.assertTrue(manual.is_file())
        self.assertTrue((self.memory.base / "circe-campaign.before-v4.sqlite3").is_file())
        restored = self.root / "restored.sqlite3"
        self.assertEqual(copy_database(surviving[0], restored, standalone=True), 1)
        self.assertEqual(verify_snapshot(restored), 1)
        with self.assertRaises(FileExistsError):
            copy_database(surviving[0], restored, standalone=True)
        blocked = self.root / "blocked.sqlite3"
        blocked.with_name(blocked.name + "-wal").write_bytes(b"old")
        with self.assertRaises(FileExistsError):
            copy_database(surviving[0], blocked, standalone=True)

    def test_backup_copies_committed_wal_and_rejects_non_campaign_database(self):
        wal = self.root / "wal.sqlite3"
        with closing(sqlite3.connect(wal)) as writer:
            writer.execute("PRAGMA journal_mode=WAL")
            writer.execute("CREATE TABLE turns(id,campaign,player,gm)")
            writer.execute("INSERT INTO turns VALUES(1,'alpha','original','narration')")
            writer.commit()
            self.assertTrue(wal.with_name(wal.name + "-wal").is_file())
            snapshot = self.root / "safe.sqlite3"
            self.assertEqual(copy_database(wal, snapshot), 1)
        other = self.root / "wrong.sqlite3"
        with closing(sqlite3.connect(other)) as db:
            db.execute("CREATE TABLE unrelated(a)")
        with self.assertRaises(ValueError):
            copy_database(other, self.root / "unpublished.sqlite3", standalone=True)
        self.assertFalse((self.root / "unpublished.sqlite3").exists())
