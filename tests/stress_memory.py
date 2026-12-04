# SPDX-License-Identifier: AGPL-3.0-only
"""Run an isolated 10,000-exchange scene/retrieval benchmark without model calls."""
import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Python"))
from campaign_memory import CampaignMemory
from memory_evidence import Evidence, save_evidence
from memory_retrieval import size

WORLDS = 4
SCENES = 20
EXCHANGES_PER_SCENE = 125
MEMORY_LIMIT = 1800
HISTORY_LIMIT = 1300


def names(world, scene):
    return f"Courier{world}N{scene}", f"Station{world}N{scene}"


def seed(memory):
    started = time.perf_counter()
    with memory.connect() as db:
        for world in range(WORLDS):
            campaign = f"synthetic-{world}"
            for scene in range(SCENES):
                npc, place = names(world, scene)
                for category, name in (("npc", npc), ("location", place)):
                    eid = db.execute("INSERT INTO entities(campaign,category,name,updated) VALUES(?,?,?,0)",
                                     (campaign, category, name)).lastrowid
                    db.execute("INSERT INTO facts(entity_id,key,value,turn_id,scope) VALUES(?,?,?,?,?)",
                               (eid, "description", f"{name} has a recorded map of the harbour.", 0, "stable"))
            for scene in range(SCENES):
                npc, place = names(world, scene)
                proof = f"{npc} hands you the brass seal for {place}."
                for exchange in range(EXCHANGES_PER_SCENE):
                    if exchange == 0:
                        player = f"I enter {place}."
                        gm = f"You enter {place}. {npc} greets you. {proof}"
                        if scene == SCENES - 1:
                            gm += " The final manifest remains missing."
                        event = "Witnessed: " + proof
                    else:
                        player = f"I review my notes. Exchange {world}/{scene}/{exchange}."
                        gm = "The room grows quiet as you review your notes."
                        event = "The room grows quiet."
                    turn = memory.store_turn(db, campaign, player, gm)
                    db.execute("UPDATE turns SET event=?,processed=1 WHERE id=?", (event, turn))
                    if exchange == 0:
                        save_evidence(db, campaign, turn, Evidence("event", "gm", proof), value=proof, accepted=True)
    return time.perf_counter() - started


def summary(samples):
    ordered = sorted(samples)
    return {"p50": round(statistics.median(ordered), 3),
            "p95": round(ordered[(95 * len(ordered) + 99) // 100 - 1], 3),
            "max": round(ordered[-1], 3)}


def verify(memory):
    timings = {"scene_ms": [], "recall_ms": [], "frequent_ms": [], "no_match_ms": []}
    sizes = {key: [] for key in timings}
    outcomes = {key: {"passed": 0, "total": 0} for key in timings}
    for _ in range(10):
        for world in range(WORLDS):
            campaign = f"synthetic-{world}"
            npc, place = names(world, SCENES - 1)
            old_npc, _ = names(world, 0)
            previous_npc, _ = names(world, SCENES - 2)
            for route, query, source in (
                ("scene_ms", "I look around.", None),
                ("recall_ms", old_npc, "history"),
                ("frequent_ms", "quiet", "history"),
                ("no_match_ms", "Unrecorded diamond dragon", "history"),
            ):
                start = time.perf_counter()
                public, private, history = memory.context(campaign, query, source=source)
                timings[route].append((time.perf_counter() - start) * 1000)
                data_size = size(public) + size(private)
                assert data_size <= MEMORY_LIMIT and size(history) <= HISTORY_LIMIT
                sizes[route].append(data_size + (size(history) if source is None else 0))
                roster = {entity["name"] for entity in public["established_entities"]}
                if route == "scene_ms":
                    good = (roster == {npc, place} and public["scene"]["current_location"] == place
                            and public["scene"]["open_events"] == ["final manifest"]
                            and previous_npc not in str(history) and not public["recent_events"])
                elif route == "recall_ms":
                    good = (roster == {old_npc} and len(public["recent_events"]) == 1
                            and old_npc in public["recent_events"][0] and "brass seal" in public["recent_events"][0])
                elif route == "frequent_ms":
                    good = not roster and public["recent_events"] == ["The room grows quiet."]
                else:
                    good = not roster and not public["recent_events"]
                outcomes[route]["total"] += 1
                outcomes[route]["passed"] += int(good)
    for result in outcomes.values():
        assert result["total"] == result["passed"], outcomes
    return {"latency_ms": {key.removesuffix("_ms"): summary(values) for key, values in timings.items()},
            "context_chars": {key.removesuffix("_ms"): summary(values) for key, values in sizes.items()},
            "accuracy": {key.removesuffix("_ms"): value for key, value in outcomes.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", required=True, type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    args.work_dir.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=args.work_dir.resolve()) as temp, patch.dict(os.environ, {
        "CIRCE_EMBED_MODEL": "", "CIRCE_MEMORY_CONTEXT_CHARS": str(MEMORY_LIMIT),
        "CIRCE_HISTORY_CONTEXT_CHARS": str(HISTORY_LIMIT),
    }):
        root = Path(temp)
        def new_memory():
            return CampaignMemory(root / "db", root / "Player", root / "GM")
        memory = new_memory()
        baseline = memory.db.stat().st_size
        try:
            elapsed = seed(memory)
        finally:
            memory.worker.shutdown()
        memory = new_memory()
        try:
            with memory.connect() as db:
                counts = {name: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for name, table in (
                    ("exchanges", "turns"), ("scenes", "campaign_scenes"), ("groups", "memory_event_groups"),
                    ("group_members", "memory_event_members"), ("evidence_rows", "memory_evidence"),
                )}
                assert counts["exchanges"] == counts["group_members"] == 10_000
                assert counts["scenes"] == counts["evidence_rows"] == WORLDS * SCENES
                assert db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            report = {"database_bytes_empty": baseline, "database_bytes": memory.db.stat().st_size,
                      "seed_seconds": round(elapsed, 3), **counts, **verify(memory)}
        finally:
            memory.worker.shutdown()
    rendered = json.dumps(report, indent=2)
    if args.report:
        args.report.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


if __name__ == "__main__":
    main()
