import io
import json
import sqlite3
import threading
import time
from email.message import Message
from unittest.mock import Mock, patch

from test_retrieval import MemoryFixture
import circe_art
import circe_bridge


PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(40))


def decision(kind, name, species=""):
    return Mock(return_value=json.dumps({
        "kind": kind, "name": name, "species": species,
        "appearance": "wears a weathered coat" if kind == "individual" else "",
        "scene": "",
    }))


class PortraitTests(MemoryFixture):
    def setUp(self):
        super().setUp()
        self.auto = self.root / "art-settings.json"

    def encounter(self, label, player=None, reply=None):
        player = player or f"I greet {label}."
        reply = reply or f"{label} approaches you in a weathered coat."
        with self.memory.connect() as db:
            turn_id = db.execute("INSERT INTO turns(campaign,player,gm) VALUES('alpha',?,?)",
                                 (player, reply)).lastrowid
        extracted = {"name": label, "category": "npc", "relevance": "direct", "evidence": player,
                     "facts": [{"key": "appearance", "value": "weathered coat"}]}
        self.memory.index(turn_id, Mock(return_value={"entities": [extracted], "event": "", "private_hook": ""}))
        return turn_id, player, reply

    def test_only_first_meaningful_encounter_posts_and_uses_id_across_restart(self):
        qualifier = decision("individual", "Alden")
        with patch.object(circe_art, "AUTO_SETTINGS", self.auto), patch.object(circe_art, "render_image", return_value=PNG) as render:
            first = self.encounter("Alden")
            initial = circe_art.auto_art(self.memory, "alpha", *first, [], qualifier)
            entity = circe_art.select_entity(self.memory, "alpha", "Alden")
            self.assertIn(f"npc-{entity['id']}-", initial["image"])
            self.assertNotIn("alden", initial["image"])
            self.memory.command("alpha", "(rename npc Alden to Alden Flintbrook)")
            later = self.encounter("Alden Flintbrook", "I ask him a question.", "Alden Flintbrook answers your question.")
            self.assertNotIn("image", circe_art.auto_art(self.memory, "alpha", *later, [], qualifier))
            self.memory = self.open_memory()
            self.assertNotIn("image", circe_art.auto_art(self.memory, "alpha", *first, [], qualifier))
            reused = circe_art.command(self.memory, "alpha", "(render Alden)")
            self.assertEqual(reused["image"], initial["image"])
            qualifier.assert_called_once()
            render.assert_called_once()

    def test_requested_description_waits_for_real_encounter(self):
        self.index_exchange("(Describe Alden.)", "Alden usually wears a blue coat.", entities=[{
            "name": "Alden", "category": "npc", "relevance": "requested", "evidence": "Describe Alden.",
            "facts": [{"key": "appearance", "value": "blue coat"}],
        }])
        first = self.encounter("Alden")
        with patch.object(circe_art, "AUTO_SETTINGS", self.auto), patch.object(circe_art, "render_image", return_value=PNG):
            prior = [{"player": "(Describe Alden.)", "gm": "Alden usually wears a blue coat."}]
            self.assertIn("image", circe_art.auto_art(self.memory, "alpha", *first, prior, decision("individual", "Alden")))

    def test_existing_campaign_npc_does_not_get_a_retroactive_portrait(self):
        base = self.root / "previous"
        base.mkdir()
        db = sqlite3.connect(base / "circe-campaign.sqlite3")
        try:
            db.executescript("""
                CREATE TABLE entities(id INTEGER PRIMARY KEY,campaign TEXT,category TEXT,
                    name TEXT COLLATE NOCASE,updated INTEGER,UNIQUE(campaign,category,name));
                INSERT INTO entities VALUES(12,'alpha','npc','Alden',1);
            """)
        finally:
            db.close()
        self.memory = self.open_memory(base)
        turn = self.encounter("Alden", "I ask him a question.", "Alden answers.")
        with patch.object(circe_art, "AUTO_SETTINGS", self.auto):
            qualifier = Mock(side_effect=AssertionError("ordinary dialogue should skip classification"))
            self.assertNotIn("image", circe_art.auto_art(self.memory, "alpha", *turn, [], qualifier))
        with self.memory.connect() as db:
            self.assertEqual(db.execute("SELECT first_encounter FROM entities WHERE id=12").fetchone()[0], 0)

    def test_adopts_legacy_alias_art_and_preserves_every_version_after_merge(self):
        self.entity("Alden", appearance="blue coat")
        target = self.entity("Alden Flintbrook", appearance="blue coat")
        legacy, file, _ = circe_art.art_paths(self.memory, "alpha", "individual", "Alden")
        circe_art.save_new(file, PNG)
        old = circe_art.command(self.memory, "alpha", "(render Alden)")
        self.assertEqual(old["image"], legacy)
        self.index_exchange("What is your full name?", "Alden confirms that he is **Alden Flintbrook**.", entities=[
            {"name": "Alden", "category": "npc", "facts": []},
        ])
        self.assertEqual([e["id"] for e in self.memory.entities("alpha")], [target])
        self.assertEqual(circe_art.command(self.memory, "alpha", "(render Alden Flintbrook)")["image"], legacy)
        with patch.object(circe_art, "render_image", return_value=PNG) as render:
            regenerated = circe_art.command(self.memory, "alpha", "(render again Alden)")
        self.assertIn(f"npc-{target}-", regenerated["image"])
        self.assertNotEqual(regenerated["image"], legacy)
        self.assertEqual(file.read_bytes(), PNG)
        self.assertTrue(circe_art.image_path(self.memory, regenerated["image"]).is_file())
        self.memory = self.open_memory()
        self.assertEqual(circe_art.command(self.memory, "alpha", "(render Alden)")["image"], regenerated["image"])
        render.assert_called_once()

    def test_conflicting_names_stay_distinct_even_with_visual_similarity(self):
        self.entity("Alden", ancestry="human", appearance="blue coat")
        self.entity("Alden Flintbrook", ancestry="dwarf", appearance="blue coat")
        self.index_exchange("Is that their full name?", "Alden confirms that he is Alden Flintbrook.", entities=[
            {"name": "Alden", "category": "npc", "facts": []},
        ])
        self.assertEqual(len(self.memory.entities("alpha")), 2)

    def test_dialogue_naming_retains_existing_id_without_new_npc_extraction(self):
        original = self.entity("Alden", occupation="sailor")
        self.turn("I meet Alden.", "Alden waves to you.")
        self.turn("I greet the crew.", "The crew waves back.")
        self.index_exchange("What is your full name?", 'He replies, “Alden. **Alden Flintbrook**.”', entities=[
            {"name": "Alden", "category": "npc", "facts": []},
        ])
        entity = circe_art.select_entity(self.memory, "alpha", "Alden")
        self.assertEqual(entity["id"], original)
        self.assertEqual(entity["name"], "Alden Flintbrook")
        self.assertEqual(entity["facts"]["occupation"], "sailor")

    def test_generic_species_shares_art_but_named_individual_has_own_portrait(self):
        with patch.object(circe_art, "AUTO_SETTINGS", self.auto), patch.object(circe_art, "render_image", return_value=PNG) as render:
            reply = "Several goblins emerge from the shadows!"
            turn = self.turn("I walk forward.", reply)
            generic = circe_art.auto_art(self.memory, "alpha", turn, "I walk forward.", reply, [],
                                         decision("species", "goblins", "goblins"))
            self.assertTrue(generic["image"].startswith("art/species/"))
            another = self.turn("I walk forward.", reply, campaign="beta")
            self.assertNotIn("image", circe_art.auto_art(self.memory, "beta", another, "I walk forward.", reply, [],
                                                        decision("species", "goblin scouts", "goblin scouts")))
            first = self.encounter("Scar-Ear")
            individual = circe_art.auto_art(self.memory, "alpha", *first, [], decision("individual", "Scar-Ear", "goblin"))
            self.assertNotIn("/species/", individual["image"])
            self.assertEqual(circe_art.command(self.memory, "beta", "(render species goblin)")["image"], generic["image"])
            self.assertEqual(render.call_count, 2)

    def test_bridge_switch_and_timeout_keep_manual_render_available(self):
        first = self.encounter("Alden")
        classifier = decision("individual", "Alden")
        with patch.object(circe_art, "AUTO_SETTINGS", self.auto):
            circe_art.command(self.memory, "alpha", "(auto art off)")
            self.assertNotIn("image", circe_art.auto_art(self.memory, "alpha", *first, [], classifier))
            classifier.assert_not_called()
            circe_art.command(self.memory, "alpha", "(auto art on)")
            with patch.object(circe_art, "render_image", side_effect=TimeoutError("queue busy")):
                with self.assertRaises(TimeoutError):
                    circe_art.auto_art(self.memory, "alpha", *first, [], classifier)
            with patch.object(circe_art, "render_image", return_value=PNG) as render:
                self.assertNotIn("image", circe_art.auto_art(self.memory, "alpha", *first, [], classifier))
                render.assert_not_called()
                circe_art.command(self.memory, "alpha", "(auto art off)")
                self.assertIn("image", circe_art.command(self.memory, "alpha", "(render Alden)"))
                render.assert_called_once()

    def test_background_job_exposes_progress_and_delivers_at_most_once(self):
        entered, release = threading.Event(), threading.Event()

        def renderer(*args):
            entered.set()
            if not release.wait(5):
                raise TimeoutError("test release")
            return PNG

        first = self.encounter("Alden")
        jobs = circe_art.AutomaticArtwork()
        with patch.object(circe_art, "AUTO_SETTINGS", self.auto), patch.object(circe_art, "render_image", renderer):
            job = jobs.submit(self.memory, "alpha", *first, [], decision("individual", "Alden"))
            try:
                self.assertTrue(entered.wait(4))
                self.assertEqual(jobs.poll("alpha", job), {"art_state": "rendering", "portrait_name": "Alden"})
                self.assertIsNone(jobs.poll("beta", job))
            finally:
                release.set()
            until = time.monotonic() + 4
            while time.monotonic() < until:
                result = jobs.poll("alpha", job)
                if result and result["art_state"] == "ready":
                    break
                time.sleep(0.01)
            self.assertEqual(result["art_state"], "ready")
            self.assertIn("image", result)
            self.assertIsNone(jobs.poll("alpha", job))

    def test_background_timeout_is_reported_without_attaching_an_image(self):
        first = self.encounter("Alden")
        jobs = circe_art.AutomaticArtwork()
        with patch.object(circe_art, "AUTO_SETTINGS", self.auto), patch.object(circe_art, "render_image", side_effect=TimeoutError("timeout")):
            job = jobs.submit(self.memory, "alpha", *first, [], decision("individual", "Alden"))
            until = time.monotonic() + 4
            while time.monotonic() < until:
                status = jobs.poll("alpha", job)
                if status and status["art_state"] == "failed":
                    break
                time.sleep(0.01)
            self.assertEqual(status["art_state"], "failed")
            self.assertIn("render NAME", status["art_error"])
            self.assertNotIn("image", status)

    def test_status_poll_bypasses_gameplay_lock(self):
        payload = json.dumps({"actor": "Test", "hp": 1, "maxHp": 2, "potions": 0, "campaign": "alpha",
                              "action": "auto-art", "job_id": "job"}).encode()
        handler = object.__new__(circe_bridge.TesterHandler)
        handler.headers = Message()
        handler.headers["Content-Type"] = "application/json"
        handler.headers["Content-Length"] = str(len(payload))
        handler.rfile = io.BytesIO(payload)
        handler.allowed = Mock(return_value=True)
        handler.send_result = Mock()
        handler.server = Mock()
        handler.server.command_lock.acquire.side_effect = AssertionError("gameplay lock was used")
        with patch.object(circe_bridge.ARTWORK, "poll", return_value={"art_state": "pending"}):
            handler.do_POST()
        handler.send_result.assert_called_once_with({"art_state": "pending"})
