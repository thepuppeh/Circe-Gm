# SPDX-License-Identifier: AGPL-3.0-only
import importlib.util
import builtins
import json
import sys
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Python"))
import circe_bridge
from campaign_memory import CampaignMemory


class TestVectors:
    model = "test"
    batch_limit = 64

    def __init__(self):
        self.docs = []

    def __call__(self, texts):
        self.docs.extend(texts)
        return [[1., 0.] if any(word in text.lower() for word in ("sailor", "nautical", "skipper")) else [0., 1.]
                for text in texts]


@unittest.skipUnless(importlib.util.find_spec("lancedb"), "optional LanceDB runtime unavailable")
class LanceMemoryTests(unittest.TestCase):
    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name)
        self.embedder = TestVectors()
        self.memory = self.open_memory()
        self.index = self.memory.event_search.lance

    def open_memory(self):
        memory = CampaignMemory(self.root/"db", self.root/"player", self.root/"gm", embedder=self.embedder)
        self.addCleanup(memory.worker.shutdown)
        self.addCleanup(memory.event_search.lance.jobs.shutdown)
        return memory

    def seed(self, campaign, event, private=""):
        with self.memory.connect() as db:
            return db.execute("INSERT INTO turns(campaign,player,gm,event,private_hook,processed) VALUES(?,?,?,?,?,1)",
                              (campaign, "I listen.", "The storyteller talks.", event, private)).lastrowid

    def test_old_semantic_hit_is_discovered_without_keyword_or_recent_candidate(self):
        old = self.seed("a", "Alden was once a sailor aboard a merchant ship.")
        self.seed("b", "The private campaign's sailor won a gold medal.")
        # Expand beyond the SQLite cache window with individually searchable summaries.
        with self.memory.connect() as db:
            db.executemany("INSERT INTO turns(campaign,player,gm,event,processed) VALUES('a','I listen.','The storyteller talks.',?,1)",
                           [(f"Orchard register {i} identifies a seed variety.",) for i in range(540)])
            db.execute("INSERT INTO event_embeddings SELECT id,'test','[0,1]' FROM turns WHERE id>? AND campaign='a'", (old,))
            db.execute("INSERT INTO event_embeddings VALUES(?,'test','[1,0]')", (old,))
        self.assertTrue(self.index.refresh("a"))
        self.assertTrue(self.index.refresh("b"))
        with patch.object(self.index, "ensure"):
            baseline, _ = self.memory.event_search.search("a", "nautical career", [])
            augmented, mode = self.memory.event_search.search("a", "nautical career", [], backend="lancedb")
        self.assertFalse(baseline)
        self.assertEqual([score["turn"] for _, score in augmented], [old])
        self.assertEqual(mode, "hybrid+lancedb")

    def test_mutation_restart_and_missing_sidecar_rebuild(self):
        changed = self.seed("a", "A sailor found the genuine chart.")
        deleted = self.seed("a", "A sailor traded for the broken chart.")
        self.seed("a", "Secret sailor rendezvous.", "Secret sailor rendezvous.")
        self.assertTrue(self.index.refresh("a"))
        with self.memory.connect() as db:
            db.execute("UPDATE turns SET event='The skipper found the corrected chart.' WHERE id=?", (changed,))
            db.execute("DELETE FROM turns WHERE id=?", (deleted,))
        self.assertEqual(self.index.nearest("a", [1., 0.])[0], {})
        restarted = self.open_memory().event_search.lance
        restarted.ensure("a")
        restarted.jobs.submit(lambda: None).result(timeout=15)
        self.assertEqual(restarted.nearest("a", [1., 0.])[0], {changed:"The skipper found the corrected chart."})
        self.embedder.docs.clear()
        self.assertTrue(restarted.refresh("a"))
        self.assertEqual(self.embedder.docs, [])
        restarted.database().drop_table(restarted.table_name("a"))
        self.assertEqual(restarted.nearest("a", [1., 0.])[0], {})
        restarted.ensure("a")
        restarted.jobs.submit(lambda: None).result(timeout=15)
        self.assertIn(changed, restarted.nearest("a", [1., 0.])[0])

    def test_lance_errors_preserve_sqlite_retrieval(self):
        self.seed("a", "Alden was a sailor.")
        with patch.object(self.index, "database", side_effect=OSError("invalid index")):
            found, mode = self.memory.event_search.search("a", "sailor", [], backend="lancedb")
        self.assertEqual(found[0][0], "Alden was a sailor.")
        self.assertEqual(mode, "hybrid")

    def test_native_dependencies_load_before_worker_starts(self):
        self.seed("a","A sailor found an ocean chart.")
        real_import = builtins.__import__
        native_threads = []
        def capture(name,*args,**kwargs):
            if name in {"lancedb","pyarrow"}:
                native_threads.append(threading.get_ident())
            return real_import(name,*args,**kwargs)
        with patch("builtins.__import__",side_effect=capture):
            index = self.open_memory().event_search.lance
        self.assertTrue(native_threads)
        self.assertTrue(all(thread == threading.get_ident() for thread in native_threads))
        with patch("builtins.__import__",side_effect=capture):
            index.ensure("a")
            index.jobs.submit(lambda:None).result(timeout=15)
        self.assertTrue(all(thread == threading.get_ident() for thread in native_threads))
        self.assertEqual(index.health("a")["status"],"up to date")

    def test_native_dependency_failure_keeps_sqlite_available(self):
        self.seed("a","A sailor found an ocean chart.")
        real_import = builtins.__import__
        def unavailable(name,*args,**kwargs):
            if name == "lancedb":
                raise OSError("DLL load failed")
            return real_import(name,*args,**kwargs)
        with patch("builtins.__import__",side_effect=unavailable):
            memory = self.open_memory()
        index = memory.event_search.lance
        self.assertIn("DLL load failed",index.health(None)["error"])
        found,mode = memory.event_search.search("a","sailor",[],backend="lancedb")
        self.assertEqual(mode,"hybrid")
        self.assertIn("ocean chart",found[0][0])
        self.assertFalse(index.pending)

    def test_correction_audit_stays_private_and_undo_restores_current_event(self):
        with self.memory.connect() as db:
            turn = self.memory.store_turn(db, "a", "I listen.", "A sailor found the silver chart.")
            db.execute("UPDATE turns SET event=?,processed=1 WHERE id=?", ("A sailor found the silver chart.", turn))
        self.assertTrue(self.index.refresh("a"))
        self.assertIn("Correction #1", self.memory.command("a", f"(correct #{turn} | A sailor found a clay tablet.)"))
        self.assertEqual(self.index.nearest("a", [1., 0.])[0], {})
        self.assertTrue(self.index.refresh("a"))
        self.assertIn("clay tablet", self.index.nearest("a", [1., 0.])[0][turn])
        self.assertIn("Undid correction", self.memory.command("a", "(undo correction 1)"))
        self.assertEqual(self.index.nearest("a", [1., 0.])[0], {})
        self.assertTrue(self.index.refresh("a"))
        self.assertIn("silver chart", self.index.nearest("a", [1., 0.])[0][turn])


class NarrationReviewTests(unittest.TestCase):
    def test_reviewer_revises_contradiction_and_keeps_expressive_reply(self):
        with patch.object(circe_bridge, "chat", side_effect=[
            json.dumps({"consistent":False, "issue":"Iona is a physician, not a captain."}),
            json.dumps({"consistent":True, "issue":""}),
        ]):
            reply = circe_bridge.review_narration({"planner":"test"}, "How are you?", [], {}, "The captain salutes.",
                                                 lambda issue: "Iona sets down her mortar. ‘Ask me after the next patient.’")
        self.assertIn("next patient", reply)
