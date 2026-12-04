# SPDX-License-Identifier: AGPL-3.0-only
import io
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Python"))
import circe_bridge
from campaign_memory import CampaignMemory
from lore_library import LoreLibrary
from memory_retrieval import LocalEmbeddings, size


class SyntheticEmbeddings:
    model = "synthetic-v1"

    def __init__(self):
        self.batches = []

    def __call__(self, texts):
        self.batches.append(texts)
        return [[1.0, 0.0] if any(word in text.lower() for word in ("rescue", "saved", "liberated"))
                 else [0.0, 1.0] for text in texts]


class MemoryFixture(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ, {"CIRCE_EMBED_MODEL": ""}))
        self.memory = self.open_memory()
        stack.enter_context(redirect_stdout(io.StringIO()))

    def open_memory(self, base=None, embedder=None):
        store = CampaignMemory(base or self.root / "db", self.root / "Player", self.root / "GM", embedder=embedder)
        self.addCleanup(store.worker.shutdown)
        return store

    def entity(self, name, category="npc", campaign="alpha", alias=None, **facts):
        with self.memory.connect() as db:
            eid = db.execute("INSERT INTO entities(campaign,category,name,updated) VALUES(?,?,?,1)",
                             (campaign, category, name)).lastrowid
            db.executemany("INSERT INTO facts(entity_id,key,value,turn_id) VALUES(?,?,?,1)",
                           [(eid, key, value) for key, value in facts.items()])
            if alias:
                db.execute("INSERT INTO aliases VALUES(?,?)", (eid, alias))
        return eid

    def turn(self, player, gm, event="", campaign="alpha", hook=""):
        with self.memory.connect() as db:
            return db.execute("""
                INSERT INTO turns(campaign,player,gm,event,private_hook,processed) VALUES(?,?,?,?,?,1)
            """, (campaign, player, gm, event, hook)).lastrowid

    def context(self, text, campaign="alpha", source=None):
        return self.memory.context(campaign, text, source=source)[0]

    def names(self, text, source=None):
        return [entity["name"] for entity in self.context(text, source=source)["established_entities"]]

    def index_exchange(self, player, gm, *, entities=(), event="", evidence="", claims=()):
        with self.memory.connect() as db:
            turn_id = db.execute("INSERT INTO turns(campaign,player,gm) VALUES('alpha',?,?)",
                                 (player, gm)).lastrowid
        result = {"entities": list(entities), "event": event, "event_evidence": evidence,
                  "claims": list(claims), "private_hook": ""}
        self.memory.index(turn_id, Mock(return_value=result))
        with self.memory.connect() as db:
            row = db.execute("SELECT event,processed FROM turns WHERE id=?", (turn_id,)).fetchone()
            self.assertEqual(row["processed"], 1)
            return row["event"]


class RetrievalTests(MemoryFixture):
    def test_exact_alias_and_ranked_fact_lookup(self):
        self.entity("Thessa", alias="Glass Fox", occupation="cartographer")
        self.entity("Rolan", occupation="guardsman")
        self.turn("I approach Rolan.", "Rolan nods.")
        self.assertEqual(self.names("Ask the Glass Fox about maps")[0], "Thessa")
        self.assertEqual(self.names("cartographer", source="npc"), ["Thessa"])
        self.assertEqual(self.memory.last_route["alpha"]["scores"][0]["reason"], "matching facts")
        self.assertEqual(self.names("Rolander", source="npc"), [])

    def test_pronouns_locations_and_current_relationships(self):
        person = self.entity("Thessa", alias="Glass Fox", pronouns="she/her")
        self.entity("Rolan", gender="male")
        place = self.entity("Silver Gate", "location", alias="the Gate")
        with self.memory.connect() as db:
            db.execute("INSERT INTO connections VALUES(?,?,?,1)", (person, place, "located_at"))
        self.turn("I greet Rolan and the Glass Fox by the Gate.", "Thessa answers Rolan.")
        self.assertEqual(self.names("Ask her about the key"), ["Thessa", "Silver Gate"])
        self.assertEqual(self.memory.last_route["alpha"]["scores"][0]["reason"], "resolved reference")
        self.assertEqual(self.names("there", source="location"), ["Silver Gate"])
        self.assertEqual(self.names("Ask him about the key")[0], "Rolan")
        self.assertEqual(self.names("Ask Rolan about her key")[0], "Rolan")

    def test_ambiguous_pronouns_do_not_pick_an_npc(self):
        self.entity("Thessa", gender="female")
        self.entity("Kara", pronouns="she/her")
        self.turn("I meet Thessa and Kara.", "They greet you.")
        self.assertEqual(self.names("her", source="npc"), [])
        self.assertEqual(set(self.names("Ask her about the map")), {"Thessa", "Kara"})
        self.assertTrue(all(score["reason"] == "recent scene"
                            for score in self.memory.last_route["alpha"]["scores"]))

    def test_history_ranks_keywords_and_keeps_private_hooks_out(self):
        self.entity("Thessa", alias="Glass Fox", pronouns="she/her")
        self.turn("We escape with Thessa.", "The guards arrive.", "Thessa broke the siege at the north bridge.")
        self.turn("I look for the Glass Fox.", "Thessa waits nearby.", "We ate dinner.", hook="private ambush")
        public = self.context("What happened at the siege?")
        self.assertEqual(public["recent_events"][0], "Thessa broke the siege at the north bridge.")
        self.assertIn("Thessa broke the siege at the north bridge.",
                      self.context("When did we meet her?")["recent_events"])
        self.assertNotIn("private ambush", str(public))
        self.assertIn("north bridge", self.memory.command("alpha", "(recall Glass Fox)"))
        route = self.memory.last_route["alpha"]
        self.assertTrue(any(score.get("keyword", 0) > 0 for score in route["scores"]))

    def test_hybrid_recovers_synonyms_and_reuses_persistent_vectors(self):
        embedder = SyntheticEmbeddings()
        self.memory = self.open_memory(embedder=embedder)
        old_id = self.turn("The gates open.", "The group gets out.", "Thessa liberated the captives.")
        self.turn("I buy fruit.", "A merchant offers a discount.", "A merchant sold apples.")
        query = "rescue prisoners"
        self.assertEqual(self.context(query, source="history")["recent_events"], ["Thessa liberated the captives."])
        self.assertEqual(len(embedder.batches), 1)
        self.context(query, source="history")
        self.assertEqual(len(embedder.batches), 1)
        self.memory = self.open_memory(embedder=embedder)
        self.context(query, source="history")
        self.assertEqual(embedder.batches[-1], [query])
        with self.memory.connect() as db:
            db.execute("UPDATE turns SET event=? WHERE id=?", ("Thessa saved the travelers.", old_id))
        self.assertEqual(self.context(query, source="history")["recent_events"], ["Thessa saved the travelers."])
        self.assertEqual(embedder.batches[-1], ["Thessa saved the travelers."])

    def test_correction_during_embedding_cannot_return_old_history(self):
        vectors = SyntheticEmbeddings()
        embedder = Mock(side_effect=vectors)
        embedder.model = vectors.model
        self.memory = self.open_memory(embedder=embedder)
        turn = self.turn("I open the gates.", "Thessa liberated the captives.", "Thessa liberated the captives.")
        self.assertEqual(self.context("rescue", source="history")["recent_events"], ["Thessa liberated the captives."])

        def correct_while_embedding(texts):
            self.memory.command("alpha", f"(delete #{turn} | Incorrect event.)")
            return vectors(texts)

        embedder.side_effect = correct_while_embedding
        self.assertEqual(self.context("rescue prisoners", source="history")["recent_events"], [])
        with self.memory.connect() as db:
            self.assertFalse(db.execute("SELECT 1 FROM event_embeddings WHERE turn_id=?", (turn,)).fetchone())
            self.assertFalse(db.execute("SELECT 1 FROM memory_events_fts WHERE rowid=?", (turn,)).fetchone())

    def test_correction_during_profile_search_cannot_return_removed_facts(self):
        vectors = SyntheticEmbeddings()
        embedder = Mock()
        embedder.model = vectors.model
        self.memory = self.open_memory(embedder=embedder)
        turn = self.turn("I open the gates.", "Thessa rescued the prisoners.")
        self.entity("Thessa", description="She rescued the prisoners.")

        def correct_while_embedding(texts):
            self.memory.command("alpha", f"(delete #{turn} | Incorrect fact.)")
            return vectors(texts)

        embedder.side_effect = correct_while_embedding
        self.assertEqual(self.names("rescue prisoners", source="npc"), [])
        self.assertNotIn("Thessa", str(self.memory.entities("alpha")))

    def test_embedding_failure_after_deletion_cannot_fall_back_to_stale_fts(self):
        embedder = Mock()
        embedder.model = "offline"
        self.memory = self.open_memory(embedder=embedder)
        turn = self.turn("I open the gates.", "Thessa rescued the prisoners.", "Thessa rescued the prisoners.")

        def fail_after_deletion(_texts):
            self.memory.command("alpha", f"(delete #{turn} | Incorrect event.)")
            return None

        embedder.side_effect = fail_after_deletion
        self.assertEqual(self.context("rescued prisoners", source="history")["recent_events"], [])
        self.assertTrue(embedder.called)

    def test_scene_open_events_prefer_current_scene_and_exclude_resolved_or_other_campaigns(self):
        with self.memory.connect() as db:
            turn = self.memory.store_turn(db, "alpha", "I enter the tower.", "You arrive at the tower.")
            scene = db.execute("SELECT id FROM campaign_scenes WHERE campaign='alpha'").fetchone()[0]
            db.execute("INSERT INTO campaign_open_events(campaign,scene_id,topic,source_turn,evidence) VALUES(?,?,?,?,?)",
                       ("alpha",scene,"current",turn,"proof"))
            db.executemany("INSERT INTO campaign_open_events(campaign,scene_id,topic,source_turn,evidence,resolved_turn) VALUES(?,?,?,?,?,?)",
                           [("alpha", scene+1, f"older {idx}", idx, "proof", None) for idx in range(2, 22)]
                           + [("alpha", scene, "resolved", 50, "proof", 51), ("beta", scene, "foreign", 51, "proof", None)])
        topics = [row["topic"] for row in self.memory.scenes.snapshot("alpha")["open_events"]]
        self.assertEqual(topics, ["current"] + [f"older {idx}" for idx in range(21, 6, -1)])

    def test_campaign_isolation_in_hybrid_results_and_diagnostics(self):
        embedder = SyntheticEmbeddings()
        self.memory = self.open_memory(embedder=embedder)
        self.entity("Thessa", campaign="beta", alias="Glass Fox")
        self.turn("I meet the Glass Fox.", "Thessa appears.", "Thessa saved the prisoners.", campaign="beta")
        self.turn("I visit the market.", "You buy apples.", "Market trade.")
        self.context("rescue", campaign="beta", source="history")  # warm the other campaign's cache
        self.assertEqual(self.context("rescue", source="history")["recent_events"], [])
        self.assertEqual(self.names("Glass Fox", source="npc"), [])
        self.assertNotIn("Thessa", self.memory.command("alpha", "(memory route)"))
        self.assertNotIn("Thessa saved the prisoners.", embedder.batches[-1])

    def test_keyword_fallback_with_unavailable_embeddings(self):
        embedder = Mock(return_value=None)
        embedder.model = "offline"
        self.memory = self.open_memory(embedder=embedder)
        self.turn("I bring supplies.", "It helps.", "The siege ended.")
        self.assertEqual(self.context("siege", source="history")["recent_events"], ["The siege ended."])
        self.assertEqual(self.memory.last_route["alpha"]["ranking"], "keyword fallback")
        embedder.assert_called_once()

    def test_keyword_fallback_drops_transcript_only_and_partial_topic_matches(self):
        embedder = Mock(return_value=None)
        embedder.model = "offline"
        self.memory = self.open_memory(embedder=embedder)
        self.entity("Tailor", occupation="tailor", background="changed career twice")
        self.turn("I ask about a nautical career.", "You pause and look around.", "The party bought apples.")
        self.turn("I ask about pirate ships.", "We talk at the market.", "We repaired a ship.")
        self.assertEqual(self.context("nautical career", source="history")["recent_events"], [])
        self.assertEqual(self.names("nautical career", source="history"), [])
        self.assertEqual(self.context("pirate ships", source="history")["recent_events"], [])
        self.turn("I walk along the docks.", "You find the wreck.", "We discovered a pirate ship.")
        self.assertEqual(self.context("pirate ships", source="history")["recent_events"], ["We discovered a pirate ship."])

    def test_embedding_400_logs_body_and_retries_only_an_oversized_input(self):
        with patch("memory_retrieval.HTTPConnection") as factory, patch("builtins.print") as log:
            http = factory.return_value
            bad = Mock(status=400)
            bad.read.return_value = b'{"error":"the input length exceeds the context length"}'
            good = Mock(status=200)
            good.read.return_value = b'{"embeddings":[[3,4]]}'
            from contextlib import nullcontext
            http.getresponse.side_effect = [nullcontext(bad), nullcontext(good)]
            self.assertEqual(LocalEmbeddings("installed-model")(["long " * 300]), [[0.6, 0.8]])
            self.assertIn("the input length exceeds the context length", log.call_args.args[0])
            requests = [json.loads(call.kwargs["body"]) for call in http.request.call_args_list]
            self.assertTrue(all(request["truncate"] for request in requests))
            self.assertEqual(len(requests[1]["input"][0]), 256)

    def test_existing_database_is_indexed_and_unprocessed_events_stay_out(self):
        base = self.root / "old"
        base.mkdir()
        with sqlite3.connect(base / "circe-campaign.sqlite3") as db:
            db.executescript("""
                CREATE TABLE turns(id INTEGER PRIMARY KEY,campaign TEXT,player TEXT,gm TEXT,event TEXT,
                    private_hook TEXT,processed INTEGER,created TEXT);
                INSERT INTO turns VALUES(1,'alpha','We went in','You looked around','Found a relic','',1,'');
                INSERT INTO turns VALUES(2,'alpha','We went in','You looked around','Found another relic','',0,'');
            """)
        db.close()
        self.memory = self.open_memory(base)
        self.assertEqual(self.context("relic", source="history")["recent_events"], ["Found a relic"])
        self.memory = self.open_memory(base)
        self.assertEqual(self.context("relic", source="history")["recent_events"], ["Found a relic"])

    def test_routine_turn_bypasses_event_search_and_stays_within_budgets(self):
        embedder = SyntheticEmbeddings()
        self.memory = self.open_memory(embedder=embedder)
        self.entity("Thessa", description="a" * 150)
        self.turn("Thessa says hello.", "Thessa returns to her shop.", "A greeting.")
        start = time.perf_counter()
        with patch.object(self.memory.event_search, "search", side_effect=AssertionError("routine search")):
            with patch.dict(os.environ, {"CIRCE_MEMORY_CONTEXT_CHARS": "400", "CIRCE_HISTORY_CONTEXT_CHARS": "256"}):
                public, private, history = self.memory.context("alpha", "I smile.")
        self.assertLess(time.perf_counter() - start, 1.0)
        self.assertLessEqual(size(public) + size(private), 400)
        self.assertLessEqual(size(history), 256)
        self.assertEqual(embedder.batches, [])

    def test_local_embedding_transport_and_normalization(self):
        with patch("memory_retrieval.HTTPConnection") as connection:
            response = connection.return_value.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b'{"embeddings":[[3,4]]}'
            self.assertEqual(LocalEmbeddings("installed-model")(["query"]), [[0.6, 0.8]])
        connection.assert_called_once_with("127.0.0.1", 11434, timeout=20)
        method, endpoint = connection.return_value.request.call_args.args
        self.assertEqual((method, endpoint), ("POST", "/api/embed"))
        self.assertEqual(json.loads(connection.return_value.request.call_args.kwargs["body"])["input"], ["query"])

    def test_embedding_timeout_recovers_and_uses_warm_budget(self):
        with patch("memory_retrieval.HTTPConnection") as factory, patch("memory_retrieval.time.monotonic") as clock:
            clock.return_value = 100
            http = factory.return_value
            http.request.side_effect = [TimeoutError("cold load"), None, None, None]
            response = http.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b'{"embeddings":[[3,4]]}'
            with patch.dict(os.environ, {"CIRCE_EMBED_COLD_TIMEOUT": "24", "CIRCE_EMBED_WARM_TIMEOUT": "7"}):
                client = LocalEmbeddings("installed-model")
            self.assertIsNone(client(["query"]))
            self.assertEqual(client.last_status, "timeout")
            self.assertLess(client.batch_limit, 24)
            self.assertIsNone(client(["query"]))
            self.assertEqual(client.last_status, "cooldown after timeout")
            clock.return_value = 106
            self.assertEqual(client(["query"]), [[0.6, 0.8]])
            self.assertEqual(client.last_status, "cold batch")
            self.assertEqual(client(["another query"]), [[0.6, 0.8]])
            self.assertEqual(client.last_status, "warm batch")
            clock.return_value = 700
            self.assertEqual(client(["after idle"]), [[0.6, 0.8]])
            self.assertEqual([call.kwargs["timeout"] for call in factory.call_args_list], [24, 24, 7, 24])
            self.assertEqual(json.loads(http.request.call_args.kwargs["body"])["keep_alive"], "10m")

    def test_semantic_profile_lookup_survives_old_turns_and_no_keyword_match(self):
        embedder = Mock(side_effect=lambda texts: [
            [1.0, 0.0] if any(word in text.lower() for word in ("sails", "sailor", "nautical")) else [0.0, 1.0]
            for text in texts
        ])
        embedder.model = "profile-v1"
        self.memory = self.open_memory(embedder=embedder)
        sailor = self.entity("Alden Flintbrook", occupation="sailor", background="crossed the Inner Sea")
        self.entity("Kara", occupation="tailor", background="changed career twice")
        self.entity("Private Sailor", campaign="beta", occupation="sailor")
        with self.memory.connect() as db:
            db.executemany("INSERT INTO turns(campaign,player,gm,event,processed) VALUES('alpha','','',?,1)",
                           [("The other party shopped.",)] * 90)
        for topic in ("master of sails", "nautical career"):
            self.assertEqual(self.names(topic, source="history"), ["Alden Flintbrook"])
            self.assertEqual(self.memory.last_route["alpha"]["scores"][0]["reason"], "semantic facts")
        call_count = embedder.call_count
        self.names("nautical career", source="history")
        self.assertEqual(embedder.call_count, call_count)
        self.memory = self.open_memory(embedder=embedder)
        self.assertEqual(self.names("nautical career", source="history"), ["Alden Flintbrook"])
        self.assertEqual(embedder.call_args.args[0], ["nautical career"])
        with self.memory.connect() as db:
            db.execute("UPDATE facts SET value='sailor and first mate' WHERE entity_id=? AND key='occupation'", (sailor,))
        self.names("nautical career", source="history")
        self.assertEqual(len(embedder.call_args.args[0]), 1)
        self.assertIn("first mate", embedder.call_args.args[0][0])

    def test_nautical_profile_has_relevant_keyword_fallback(self):
        self.entity("Alden", occupation="sailor")
        self.entity("Kara", occupation="tailor", background="changed career twice")
        self.assertEqual(self.names("nautical career", source="history"), ["Alden"])

    def test_full_name_consolidates_duplicate_and_preserves_audit_and_facts(self):
        short = self.entity("Alden", occupation="sailor", ancestry="human")
        self.entity("Alden Flintbrook", background="crossed the Inner Sea")
        self.entity("Alden", campaign="beta", occupation="guard")
        place = self.entity("Silver Gate", "location")
        with self.memory.connect() as db:
            db.execute("INSERT INTO connections VALUES(?,?,?,1)", (short, place, "located_at"))
        extracted = {"name": "Alden Flintbrook", "category": "npc", "facts": []}
        self.index_exchange("What is your full name?", "Alden introduces himself as Alden Flintbrook.", entities=[extracted])
        people = [entity for entity in self.memory.entities("alpha") if entity["category"] == "npc"]
        self.assertEqual([entity["name"] for entity in people], ["Alden Flintbrook"])
        self.assertIn("Alden", people[0]["aliases"])
        self.assertEqual(people[0]["facts"]["occupation"], "sailor")
        self.assertEqual(people[0]["facts"]["background"], "crossed the Inner Sea")
        self.assertTrue(any(link["name"] == "Silver Gate" for link in people[0]["connections"]))
        self.assertEqual(self.memory.entities("beta")[0]["facts"]["occupation"], "guard")
        with self.memory.connect() as db:
            self.assertEqual(db.execute("SELECT old_name FROM merged_records WHERE campaign='alpha'").fetchone()[0], "Alden")
        short_extract = {"name": "Alden", "category": "npc", "facts": []}
        self.index_exchange("I speak to Alden.", "Alden waves.", entities=[short_extract])
        self.assertEqual(self.names("Alden", source="npc"), ["Alden Flintbrook"])

    def test_name_overlap_and_conflicting_identity_do_not_merge(self):
        self.entity("Alden", ancestry="human")
        self.entity("Alden Flintbrook", ancestry="dwarf")
        extracted = {"name": "Alden Flintbrook", "category": "npc", "aliases": ["Alden"], "facts": []}
        self.index_exchange("I greet both people.", "Alden waves at Alden Flintbrook.", entities=[extracted])
        self.index_exchange("What is their name?", "Alden introduces himself as Alden Flintbrook.", entities=[extracted])
        self.assertEqual({e["name"] for e in self.memory.entities("alpha")}, {"Alden", "Alden Flintbrook"})
        with self.memory.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM merged_records").fetchone()[0], 0)

    def test_recollection_deduplicates_distinguishes_claims_and_checks_evidence(self):
        self.entity("Alden", occupation="sailor")
        for event in ("Alden greets you and nods.", "Alden smiled and greeted you.",
                      "Alden repaired the mast during a storm at the harbor.",
                      "During a storm at the harbor, Alden repaired the mast."):
            self.turn("I meet Alden.", "Alden speaks.", event)
        gm = 'Alden repaired the sail on deck. Kara watches as Alden says, “I crossed the Inner Sea twice.”'
        event = self.index_exchange(
            "I watch Alden work.", gm, event="Alden repaired the sail on deck.",
            evidence="Alden repaired the sail on deck.",
            claims=[{"speaker": "Alden", "quote": "I crossed the Inner Sea twice."},
                    {"speaker": "Kara", "quote": "I crossed the Inner Sea twice."},
                    {"speaker": "Alden", "quote": "I discovered a lost island."}],
            entities=[{"name": "Alden", "category": "npc", "facts": [
                {"key": "background", "value": "crossed the Inner Sea twice"}]}],
        )
        self.assertIn("Witnessed: Alden repaired", event)
        self.assertIn("NPC claim (Alden):", event)
        self.assertNotIn("Kara", event)
        self.assertNotIn("lost island", event)
        self.assertNotIn("background", self.memory.entities("alpha")[0]["facts"])
        unsupported = self.index_exchange(
            "I ask where Alden has been.", 'Alden says, “I crossed the Inner Sea twice.”',
            event="Alden crossed the Inner Sea twice.", evidence="crossed the Inner Sea twice.",
            claims=[{"speaker": "Alden", "quote": "I crossed the Inner Sea twice."}])
        self.assertTrue(unsupported.startswith("NPC claim (Alden):"))
        reply = self.memory.command("alpha", "(recall Alden)")
        self.assertIn("Campaign record for Alden: occupation: sailor", reply)
        self.assertEqual(reply.lower().count("repaired the mast"), 1)
        self.assertNotIn("greet", reply)
        self.assertEqual(reply.count("NPC claim (Alden)"), 1)

    def test_similar_names_in_same_scene_are_not_automatically_aliases(self):
        self.entity("Alden", ancestry="human")
        self.entity("Alden Flintbrook", ancestry="human")
        extracted = {"name": "Alden Flintbrook", "category": "npc", "aliases": ["Alden"], "facts": []}
        self.index_exchange("I greet them.", "Alden Flintbrook called Alden from across the street.", entities=[extracted])
        self.assertEqual(len(self.memory.entities("alpha")), 2)


class BridgeRetrievalTests(MemoryFixture):
    def setUp(self):
        super().setUp()
        self.entity("Thessa", occupation="cartographer")
        self.entity("Silver Gate", "location", landmark="archway")
        self.turn("I meet Thessa at Silver Gate.", "Thessa guards the entrance.", "Thessa fought brigands there.")
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.lore = stack.enter_context(patch.object(circe_bridge, "LORE"))
        self.lore.command.return_value = None
        stack.enter_context(patch.object(circe_bridge, "MEMORY", self.memory))
        stack.enter_context(patch.object(circe_bridge, "PDF_CACHE", {}))
        stack.enter_context(patch.object(circe_bridge.circe_art, "command", return_value=None))
        stack.enter_context(patch.object(circe_bridge.circe_art, "auto_enabled", return_value=False))
        stack.enter_context(patch.object(circe_bridge, "assess_saved_scene", return_value={}))
        self.chat = stack.enter_context(patch.object(circe_bridge, "chat", return_value="The scene continues. [[SOURCES:NONE]]"))
        self.record = stack.enter_context(patch.object(self.memory, "record"))
        self.lore.search.return_value = [{"book": "Example Rules", "category": "rules", "pdf_page": 9,
                                          "passage": "A saving throw has four degrees of success.", "score": 8.5}]
        self.payload = {"campaign": "alpha", "actor": "Test Actor", "hp": 8, "maxHp": 10, "potions": 1,
                        "character": {"name": "Live Hero", "level": 1, "hp": {"current": 8, "max": 10}, "ac": 16}}

    def reply(self, text):
        return circe_bridge.gm_turn({**self.payload, "text": text})["text"]

    def test_manual_overrides_use_only_requested_sources(self):
        self.assertIn("Thessa", self.reply("(character)"))
        self.assertIn("cartographer", self.reply("(character Thessa)"))
        self.assertIn("Silver Gate", self.reply("(location)"))
        self.assertIn("brigands", self.reply("(history)"))
        self.assertIn("Live Hero", self.reply("(sheet)"))
        self.assertIn("Live Hero", self.reply("(character sheet)"))
        self.assertIn("Example Rules, p. 9", self.reply("(pdf saving throws)"))
        self.lore.search.assert_called_once_with("saving throws", limit=3)
        self.chat.assert_not_called()
        self.record.assert_not_called()
        self.assertIn('"score": 8.5', self.reply("(memory route)"))

    def test_history_subject_inside_or_after_parentheses_is_identical(self):
        inside = self.reply("(history Thessa)")
        outside = self.reply("(history) Thessa")
        self.assertEqual(inside, outside)
        self.assertIn("brigands", inside)
        self.assertIn("cartographer", inside)
        self.chat.assert_not_called()
        self.record.assert_not_called()

    def test_pdf_excerpt_word_limit_applies_to_display_and_picks_the_topic(self):
        self.lore.search.return_value[0]["passage"] = " ".join(
            ["irrelevant"] * 30 + "A saving throw has four degrees of success".split() + ["trailing"] * 20
        )
        with patch.dict(os.environ, {"CIRCE_PDF_EXCERPT_WORDS": "8"}):
            short = self.reply("(pdf saving throw)").split(": ", 1)[1]
        with patch.dict(os.environ, {"CIRCE_PDF_EXCERPT_WORDS": "15"}):
            long = self.reply("(pdf saving throw)").split(": ", 1)[1]
        self.assertIn("saving throw", short)
        self.assertEqual(len(short.replace("…", "").split()), 8)
        self.assertEqual(len(long.replace("…", "").split()), 15)

    def test_pdf_ranking_prefers_phrase_and_excludes_partial_or_private_pages(self):
        library = LoreLibrary(base=self.root / "library")
        with library.connect() as db:
            for category in ("rules", "private"):
                book = db.execute("INSERT INTO books(path,title,category,mtime,size) VALUES(?,?,?,1,1)",
                                  (category, category, category)).lastrowid
                passages = ["A saving throw determines the outcome."] if category == "private" else [
                    "Throw throw throw a weapon at the target.",
                    "Saving money matters. " + "Market information. " * 22 + "Then throw dice.",
                    "The saving throw determines the degree of success.",
                ]
                for page, text in enumerate(passages, 1):
                    passage = db.execute("INSERT INTO passages(book_id,page,body) VALUES(?,?,?)",
                                         (book, page, text)).lastrowid
                    db.execute("INSERT INTO lore_fts(rowid,title,body) VALUES(?,?,?)", (passage, category, text))
        self.assertEqual([(hit["category"], hit["pdf_page"]) for hit in library.search("saving throws")],
                         [("rules", 3)])

    def test_automatic_routing_does_not_send_routine_pdf_queries(self):
        with patch.object(circe_bridge.RULESET, "mechanical_reply", return_value=None):
            self.reply("I go to Silver Gate")
            self.reply("I ask her how I can open this door")
            self.reply("I ask an official for directions")
        self.lore.search.assert_not_called()
        self.assertEqual(self.memory.last_route["alpha"]["pdf"], "skipped")
        self.assertEqual(self.chat.call_count, 3)
        self.reply("(What is the official rule for saving throws?)")
        self.lore.search.assert_called_once()
        route = self.memory.last_route["alpha"]
        self.assertIn("public PDFs", route["sources"])
        self.assertIn("Foundry sheet", route["sources"])
        self.assertGreater(route["context_chars"], 0)
        self.assertGreaterEqual(route["ms"], 0)

    def test_limited_live_sheet_prioritizes_matching_entries(self):
        sheet = {**self.payload["character"], "inventory": [{"name": "Bundle " + str(i)} for i in range(100)],
                 "spells": [{"name": "Spell " + str(i)} for i in range(100)] + [{"name": "Fireball"}]}
        state = circe_bridge.RULESET.character_state({**self.payload, "character": sheet}, "Can I cast Fireball?", 380)
        self.assertLessEqual(size(state), 380)
        self.assertIn({"name": "Fireball"}, state["live_foundry_sheet"]["spells"])
