# SPDX-License-Identifier: AGPL-3.0-only
import json
import sqlite3
import threading
from contextlib import closing
from unittest.mock import Mock, patch

from test_retrieval import MemoryFixture
import circe_bridge
from campaign_memory import FACT_SCHEMA
from memory_evidence import decode_extraction


def observation(key, value, evidence="", *, scope="stable", kind="observed"):
    return {"key": key, "value": value, "evidence": evidence, "scope": scope, "kind": kind}


def npc(name, facts=(), *, evidence="", relevance="direct", **extra):
    return {"name": name, "category": "npc", "facts": list(facts), "relevance": relevance,
            "evidence": evidence, "importance": "significant", **extra}


def result(entities=(), **extra):
    return {"entities": list(entities), "event": "", "private_hook": "", **extra}


class ExtractionTests(MemoryFixture):
    def pending(self, player, gm):
        with self.memory.connect() as db:
            return db.execute("INSERT INTO turns(campaign,player,gm) VALUES('alpha',?,?)",
                              (player, gm)).lastrowid

    def index(self, player, gm, entities=(), **extra):
        turn_id = self.pending(player, gm)
        self.memory.index(turn_id, Mock(return_value=result(entities, **extra)))
        with self.memory.connect() as db:
            self.assertEqual(db.execute("SELECT processed FROM turns WHERE id=?", (turn_id,)).fetchone()[0], 1)
        return turn_id

    def rows(self, sql, *args):
        with self.memory.connect() as db:
            return [dict(row) for row in db.execute(sql, args)]

    def test_scopes_and_evidence_preserve_stable_facts_and_track_changing_values(self):
        greeting = "I greet Alden."
        first = self.index(greeting, "Alden has black hair. Alden works as a sailor. Alden is well. Alden is friendly.",
                           [npc("Alden", [
                               observation("hair", "black", "Alden has black hair", scope="current"),
                               observation("occupation", "sailor"),
                               observation("health", "well"),
                               observation("relationship", "friendly"),
                           ], evidence=greeting)])
        second = self.index("We speak again.", ("Alden has blond hair. Alden works as a pilot. Alden is injured. "
                                                "Alden plans to travel. Alden is hostile."),
                            [npc("Alden", [
                                observation("hair", "blond"),
                                observation("profession", "pilot"),
                                observation("health_status", "injured"),
                                observation("current_intention", "travel"),
                                observation("relationship", "hostile"),
                            ])])
        entity = self.memory.entities("alpha")[0]
        self.assertEqual(entity["facts"]["hair"], "black")
        self.assertEqual(entity["current"], {"health": "injured", "intentions": "travel", "occupation": "pilot",
                                            "relationship": "hostile"})
        conflict = self.rows("""
            SELECT c.established_turn,c.disposition,e.source,e.quote,e.turn_id
            FROM memory_conflicts c JOIN memory_evidence e ON e.id=c.incoming_evidence
        """)
        self.assertEqual(conflict, [{"established_turn": first, "disposition": "stable conflict", "source": "gm",
                                     "quote": "Alden has blond hair", "turn_id": second}])
        history = self.memory.command("alpha", "(recall Alden occupation)")
        self.assertIn("pilot", history)
        self.assertIn("Earlier observation", history)
        self.assertIn("sailor", history)

    def test_only_explicit_named_property_correction_can_replace_stable_fact(self):
        eid = self.entity("Alden", hair="black")
        self.index("(remember Alden has red hair)", "Alden has red hair.", [npc("Alden", [observation("hair", "red")])])
        self.assertEqual(self.memory.entities("alpha")[0]["facts"]["hair"], "black")
        corrected = self.index("(correct Alden: hair is auburn)", "Correction recorded.", [npc("Alden", [
            observation("hair", "auburn"), observation("eyes", "auburn"),
        ])])
        self.assertEqual(self.memory.entities("alpha")[0]["facts"], {"hair": "auburn"})
        row = self.rows("SELECT kind,source,accepted FROM memory_evidence WHERE entity_id=? AND turn_id=?", eid, corrected)
        self.assertEqual(row, [{"kind": "correction", "source": "player", "accepted": 1}])
        self.assertIn("corrected", self.memory.command("alpha", "(memory conflicts)"))
        self.assertIn("No recorded", self.memory.command("beta", "(memory conflicts)"))

    def test_claims_rumours_assumptions_and_confirmed_events_keep_separate_sources(self):
        self.entity("Alden", health="well")
        player = "Maybe Alden is a wizard."
        gm = ("Alden unbolts the vault. Rumour has it that Alden captained a pirate ship. "
              "Alden says, “I am grievously injured.”")
        turn = self.index(player, gm, [npc("Alden", [
            observation("health", "grievously injured"),
            observation("occupation", "pirate"),
            observation("ancestry", "wizard"),
        ])], event="Alden unbolts the vault and finds gold", event_evidence="Alden unbolts the vault.",
            claims=[{"speaker": "Alden", "quote": "I am grievously injured."}],
            rumours=[{"quote": "Rumour has it that Alden captained a pirate ship."}],
            assumptions=[{"quote": player}])
        entries = self.rows("SELECT kind,source,accepted FROM memory_evidence WHERE turn_id=? AND entity_id=0 ORDER BY id", turn)
        self.assertEqual(entries, [
            {"kind": "event", "source": "gm", "accepted": 1}, {"kind": "npc_claim", "source": "gm", "accepted": 0},
            {"kind": "rumour", "source": "gm", "accepted": 0}, {"kind": "assumption", "source": "player", "accepted": 0},
        ])
        self.assertEqual(self.memory.entities("alpha")[0]["facts"], {"health": "well"})
        conflict = self.memory.command("alpha", "(memory conflicts)")
        self.assertIn("npc_claim", conflict)
        self.assertIn("grievously injured", conflict)
        reply = self.memory.command("alpha", "(recall Alden)")
        for label in ("Witnessed:", "NPC claim (Alden):", "Rumour:", "Assumption:"):
            self.assertIn(label, reply)
        self.assertNotIn("gold", reply)

    def test_negated_historical_and_unsupported_values_never_replace_current_state(self):
        self.entity("Alden", occupation="sailor", location="Silver Gate")
        self.index("I look around.", "Alden formerly worked as a pilot. Alden is not in Highhelm. Alden's father is a fishmonger.",
                   [npc("Alden", [
                       observation("occupation", "pilot"),
                       observation("occupation", "fishmonger"),
                       observation("location", "Highhelm"),
                       observation("occupation", "wizard", "invented evidence"),
                   ])])
        self.assertEqual(self.memory.entities("alpha")[0]["facts"], {"location":"Silver Gate", "occupation":"sailor"})
        self.assertEqual({r["kind"] for r in self.rows("SELECT kind FROM memory_evidence")}, {"historical", "negated"})

    def test_recovered_old_turn_cannot_roll_back_location_or_relationship(self):
        eid = self.entity("Alden")
        old_place = self.entity("East Gate", "location")
        new_place = self.entity("West Gate", "location")
        old = self.pending("I call Alden.", "Alden waits at East Gate.")
        self.index("I find Alden.", "Alden now waits at West Gate.", [npc("Alden", [
            observation("location", "West Gate"),
        ])])
        self.memory.index(old, Mock(return_value=result([npc("Alden", [observation("location", "East Gate")])])))
        self.assertEqual(self.memory.entities("alpha", [eid])[0]["current"]["location"], "West Gate")
        links = self.rows("SELECT target FROM connections WHERE source=? AND kind='located_at'", eid)
        self.assertEqual(links, [{"target": new_place}])
        self.index("I ask about Alden.", "A rumour says Alden waits at East Gate.", [npc("Alden", connections=[
            {"kind": "located_at", "name": "East Gate", "category": "location", "evidence": "Alden waits at East Gate"},
        ])])
        self.assertEqual(self.rows("SELECT target FROM connections WHERE source=?", eid), [{"target": new_place}])
        self.assertNotEqual(old_place, new_place)

    def test_incidental_mentions_and_unrelated_names_do_not_mutate_identity(self):
        self.entity("Alden", occupation="sailor")
        player = "I ask Kara about Finn."
        self.index(player, "Kara answers you. Finn passes the window. Another Alden appears, working as a cook.",
                   [npc("Kara", evidence=player), npc("Finn", evidence=player),
                    npc("Alden", [observation("occupation", "cook")], evidence="Another Alden appears")])
        self.assertEqual({e["name"] for e in self.memory.entities("alpha")}, {"Alden", "Kara"})
        self.assertEqual(next(e for e in self.memory.entities("alpha") if e["name"] == "Alden")["facts"]["occupation"], "sailor")
        self.assertEqual(self.rows("SELECT kind FROM memory_evidence WHERE property='identity'"),
                         [{"kind": "ambiguous_identity"}])
        self.assertIn("ambiguous identity", self.memory.command("alpha", "(memory conflicts)"))
        self.index("I greet Alden again.", "Alden works as a cook.", [npc("Alden", [
            observation("occupation", "cook"),
        ], evidence="I greet Alden again.")])
        self.assertEqual(next(e for e in self.memory.entities("alpha") if e["name"] == "Alden")["facts"]["occupation"], "sailor")
        self.index("(Describe Orla.)", "Orla has purple eyes.", [npc("Orla", evidence="Orla has purple eyes", relevance="requested")])
        self.assertNotIn("Orla", {e["name"] for e in self.memory.entities("alpha")})

    def test_short_name_does_not_absorb_facts_from_a_distinct_full_name(self):
        self.entity("Alden", occupation="sailor")
        self.entity("Alden Flintbrook", occupation="guard")
        self.index("I watch both men.", "Alden Flintbrook works as a baker now.", [npc("Alden", [
            observation("occupation", "baker"),
        ])])
        self.assertEqual({e["name"]: e["facts"]["occupation"] for e in self.memory.entities("alpha")},
                         {"Alden": "sailor", "Alden Flintbrook": "guard"})

    def test_alias_rumour_does_not_merge_established_characters(self):
        self.entity("Alden", ancestry="human")
        self.entity("Alden Flintbrook", ancestry="human")
        self.index("I ask who they are.", "Rumour has it Alden and Alden Flintbrook are the same person.",
                   [npc("Alden Flintbrook", aliases=["Alden"])])
        self.assertEqual({e["name"] for e in self.memory.entities("alpha")}, {"Alden", "Alden Flintbrook"})
        self.assertEqual(self.rows("SELECT id FROM memory_evidence"), [])

    def test_failed_json_saves_exact_transcript_and_recovery_commits_once(self):
        player, gm = "I greet Kara.\n\nWhat happened?", "Kara unbolts the vault.\n\nThe door swings open."
        turn = self.pending(player, gm)
        with patch.object(circe_bridge, "chat", return_value='{"entities":[') as chat:
            self.memory.index(turn, circe_bridge.extract_memory)
        self.assertEqual(chat.call_count, 3)
        self.assertEqual(self.rows("SELECT player,gm,processed FROM turns WHERE id=?", turn),
                         [{"player": player, "gm": gm, "processed": 0}])
        self.assertEqual(self.rows("SELECT id FROM memory_evidence"), [])
        self.assertIn("1 awaiting retry", self.memory.command("alpha", "(memory status)"))
        good = Mock(return_value=result(event="Kara unbolts the vault.", event_evidence="Kara unbolts the vault."))
        self.memory.recover(good)
        self.memory.worker.submit(lambda: None).result(timeout=5)
        self.memory.index(turn, good)
        good.assert_called_once()
        self.assertEqual(self.rows("SELECT player,gm,processed FROM turns WHERE id=?", turn),
                         [{"player": player, "gm": gm, "processed": 1}])
        self.assertEqual(self.rows("SELECT kind FROM memory_evidence"), [{"kind": "event"}])
        self.assertEqual(self.rows("SELECT turn_id FROM memory_extraction_failures"), [])

    def test_manual_retry_is_campaign_scoped_and_deduplicates_an_active_turn(self):
        turn = self.pending("I open the vault.", "The vault opens.")
        with self.memory.connect() as db:
            db.execute("INSERT INTO turns(campaign,player,gm) VALUES('beta','other input','other response')")
        started = threading.Event()
        release = threading.Event()

        def delayed(*_):
            started.set()
            if not release.wait(5):
                raise TimeoutError("test release")
            return result(event="The vault opens.", event_evidence="The vault opens.")

        payload = {"campaign": "alpha", "text": "(memory retry)"}
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(
            circe_bridge, "extract_memory", side_effect=delayed
        ) as extractor:
            self.assertIn("Queued 1", circe_bridge.gm_turn(payload)["text"])
            try:
                self.assertTrue(started.wait(5))
                self.assertIn("1 already queued", circe_bridge.gm_turn(payload)["text"])
            finally:
                release.set()
            self.memory.worker.submit(lambda: None).result(timeout=5)
            self.assertIn("No pending", circe_bridge.gm_turn(payload)["text"])
            extractor.assert_called_once()
        self.assertEqual(self.rows("SELECT campaign,processed FROM turns ORDER BY id"),
                         [{"campaign": "alpha", "processed": 1}, {"campaign": "beta", "processed": 0}])
        self.assertEqual(self.rows("SELECT kind FROM memory_evidence WHERE turn_id=?", turn), [{"kind": "event"}])

    def test_old_schema_migrates_additively_and_old_columns_still_read(self):
        base = self.root / "legacy"
        base.mkdir()
        original_path = base / "circe-campaign.sqlite3"
        with closing(sqlite3.connect(original_path)) as db:
            db.executescript("""
                CREATE TABLE turns(id INTEGER PRIMARY KEY,campaign TEXT,player TEXT,gm TEXT,event TEXT,
                    private_hook TEXT,processed INTEGER,created TEXT);
                CREATE TABLE entities(id INTEGER PRIMARY KEY,campaign TEXT,category TEXT,
                    name TEXT COLLATE NOCASE,updated INTEGER,UNIQUE(campaign,category,name));
                CREATE TABLE facts(entity_id INTEGER,key TEXT,value TEXT,turn_id INTEGER,scope TEXT,
                    PRIMARY KEY(entity_id,key));
                INSERT INTO turns VALUES(1,'alpha','I greet Alden.','Alden nods.','Alden greeted us.','secret',1,'');
                INSERT INTO entities VALUES(2,'alpha','npc','Alden',1);
                INSERT INTO facts VALUES(2,'occupation','sailor',1,'stable');
            """)
        self.memory = self.open_memory(base)
        self.assertEqual(self.memory.entities("alpha")[0]["current"], {"occupation": "sailor"})
        self.assertEqual(self.rows("SELECT id,campaign,player,gm,event,private_hook FROM turns"), [
            {"id": 1, "campaign": "alpha", "player": "I greet Alden.", "gm": "Alden nods.",
             "event": "Alden greeted us.", "private_hook": "secret"},
        ])
        self.assertEqual(self.rows("SELECT * FROM facts")[0]["scope"], "stable")
        self.assertEqual(self.rows("SELECT * FROM memory_evidence"), [])
        self.memory = self.open_memory(base)
        self.assertIn("Recorded summary:", self.memory.command("alpha", "(recap)"))
        self.assertTrue(list((base / "backups").glob("campaign-*.sqlite3")))

    def test_interrupted_write_rolls_back_facts_and_evidence_together(self):
        greeting = "I greet Alden."
        turn = self.pending(greeting, "Alden is human. Alden has black hair.")
        expected = result([npc("Alden", [
            observation("ancestry", "human"), observation("hair", "black"),
        ], evidence=greeting)])
        real_apply = self.memory.apply_fact

        def fail_second(*args, **kwargs):
            if args[4]["key"] == "hair":
                raise sqlite3.OperationalError("simulated write failure")
            return real_apply(*args, **kwargs)

        with patch.object(self.memory, "apply_fact", side_effect=fail_second):
            self.memory.index(turn, Mock(return_value=expected))
        self.assertEqual(self.memory.entities("alpha"), [])
        self.assertEqual(self.rows("SELECT id FROM memory_evidence"), [])
        self.assertEqual(self.rows("SELECT processed FROM turns WHERE id=?", turn), [{"processed": 0}])
        self.memory.index(turn, Mock(return_value=expected))
        self.assertEqual(self.memory.entities("alpha")[0]["facts"], {"ancestry": "human", "hair": "black"})
        self.assertEqual(len(self.rows("SELECT id FROM memory_evidence")), 2)


class ExtractionJsonTests(MemoryFixture):
    def test_qwen_legacy_account_fields_use_literal_evidence(self):
        raw = result(
            claims=[{"speaker":"Alden", "claim":"A paraphrase", "evidence":"Alden says, “The cargo is lost.”"}],
            rumours=[{"rumour":"A paraphrase", "source":"gossip", "evidence":"Rumour has it the gate is open."}],
        )
        decoded = circe_bridge.convert_compact_memory(raw)
        self.assertEqual(decoded["claims"], [{"speaker":"Alden", "quote":"Alden says, “The cargo is lost.”"}])
        self.assertEqual(decoded["rumours"], [{"quote":"Rumour has it the gate is open."}])
        from campaign_memory import public_event
        _, entries = public_event(decoded, "Alden says, “The cargo is lost.” Rumour has it the gate is open.", "", True)
        self.assertEqual([(entry.kind, entry.quote) for entry in entries],
                         [("npc_claim", "The cargo is lost."), ("rumour", "Rumour has it the gate is open.")])

    def test_safe_json_repairs_keep_string_contents_and_accept_first_attempt(self):
        noisy = '<think>plan</think>\n```json\n{"entities":[],"event":"Keep ,] inside text","private_hook":"",}\n```'
        with patch.object(circe_bridge, "chat", return_value=noisy) as chat:
            decoded = circe_bridge.extract_memory("archive", "original transcript", FACT_SCHEMA)
        chat.assert_called_once()
        self.assertEqual(decoded["event"], "Keep ,] inside text")

    def test_json_retry_uses_compact_shape_and_original_transcript(self):
        compact = {"entities": [{"name": "Alden", "category": "npc", "stable": {"hair": "brown"}}],
                   "event": "", "private_hook": ""}
        with patch.object(circe_bridge, "chat", side_effect=['{"entities":[', json.dumps(compact)]) as chat:
            value = circe_bridge.extract_memory("archivist", "original transcript", FACT_SCHEMA)
        self.assertEqual(value["entities"][0]["facts"], [{"key": "hair", "scope": "stable", "value": "brown"}])
        self.assertEqual([call.args[2] for call in chat.call_args_list], ["original transcript"] * 2)
        self.assertEqual(chat.call_args_list[1].kwargs["format"], "json")
        structured = chat.call_args_list[0].kwargs["format"]
        self.assertEqual(structured["properties"]["entities"]["maxItems"], 2)
        self.assertFalse(structured["additionalProperties"])

    def test_rejects_duplicate_partial_and_multiple_json_documents(self):
        for bad in ('{"entities":[],"entities":[]}', '{"entities":[{"name":"Kara"}]',
                    '{"entities":[]} {"entities":[]}', '{"entities":[],"score":NaN}'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                decode_extraction(bad)
