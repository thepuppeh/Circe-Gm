# SPDX-License-Identifier: AGPL-3.0-only
"""Isolated optional LanceDB benchmark. Requires numpy, psutil, pyarrow and LanceDB."""
import argparse
import hashlib
import json
import statistics
import sys
import threading
import time
from pathlib import Path

import numpy as np
import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Python"))
from campaign_memory import CampaignMemory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backend", choices=("sqlite", "lance"))
    parser.add_argument("exchanges", type=int, choices=(10000, 100000))
    parser.add_argument("work_dir", type=Path)
    args = parser.parse_args()
    root = args.work_dir
    root.mkdir(parents=True, exist_ok=False)
    process = psutil.Process()
    peaks = {"build": 0, "search": 0}
    phase = "build"
    stop = threading.Event()

    def monitor():
        while not stop.is_set():
            peaks[phase] = max(peaks[phase], process.memory_info().rss)
            stop.wait(0.01)

    threading.Thread(target=monitor, daemon=True).start()
    rng = np.random.default_rng(42)
    vectors = rng.standard_normal((args.exchanges, 64), dtype=np.float32)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    ids = np.arange(1, args.exchanges + 1)
    chosen = np.r_[rng.choice(ids[::2][:-256], 20, replace=False), ids[::2][-20:]]
    queries = vectors[chosen - 1]
    same = ids[::2]
    oracle = [set(same[np.argsort(-(vectors[::2] @ vector))[:10]]) for vector in queries]
    summaries = [f"Recorded exchange number {i} about the campaign archive." for i in ids]
    digest = lambda event: hashlib.sha256(event.encode()).hexdigest()

    class WarmQuery:
        model = "synthetic-64"

        def __call__(self, _texts):
            raise AssertionError("This benchmark preloads all vectors and query embeddings.")

    started = time.perf_counter()
    memory = CampaignMemory(root / "db", root / "player", root / "gm", embedder=WarmQuery())
    with memory.connect() as db:
        db.executemany("INSERT INTO turns(id,campaign,player,gm,event,processed) VALUES(?,?,?,?,?,1)",
                       ((int(i), "test" if i % 2 else "other", "I review the notes.", event, event)
                        for i, event in zip(ids, summaries)))
    base_seconds = time.perf_counter() - started
    started = time.perf_counter()
    if args.backend == "sqlite":
        with memory.connect() as db:
            db.executemany("INSERT INTO event_embeddings VALUES(?,?,?)",
                           ((int(i), WarmQuery.model, json.dumps(vector.tolist(), separators=(",", ":")))
                            for i, vector in zip(ids, vectors)))
        vector_path = memory.db

        def search(index):
            query = f"syntheticprobe{index}"
            memory.event_search.query_cache["test", query] = queries[index].tolist()
            grouped = memory.event_search.candidates("test", query, [])
            candidates = {row["id"]: row["event"] for rows in grouped for row in rows}
            scores, _ = memory.event_search.semantic_scores("test", query, candidates, grouped[-1])
            return sorted(scores, key=scores.get, reverse=True)[:10]
    else:
        import lancedb
        import pyarrow as pa
        from lancedb.index import IvfFlat

        vector_path = root / "vectors"
        store = lancedb.connect(vector_path)
        table = store.create_table("events", pa.table({
            "id": ids, "campaign": ["test" if i % 2 else "other" for i in ids],
            "digest": [digest(event) for event in summaries],
            "vector": pa.FixedSizeListArray.from_arrays(pa.array(vectors.ravel()), 64),
        }))
        table.create_index("vector", config=IvfFlat(distance_type="cosine", num_partitions=32 if len(ids) == 10000 else 128))

        def matches(vector):
            return (table.search(vector).where("campaign = 'test'", prefilter=True).nprobes(16 if len(ids) == 10000 else 64)
                    .select(["id", "digest"]).limit(32).to_list())

        def validated(rows):
            placeholders = ",".join("?" for _ in rows)
            with memory.connect() as db:
                values = {row["id"]: digest(row["event"]) for row in db.execute(
                    f"SELECT id,event FROM turns WHERE campaign='test' AND processed=1 AND event<>'' AND id IN ({placeholders})",
                    tuple(row["id"] for row in rows))}
            return [row["id"] for row in rows if values.get(row["id"]) == row["digest"]]

        def search(index):
            return validated(matches(queries[index]))[:10]

    vector_seconds = time.perf_counter() - started
    size_before = memory.db.stat().st_size
    sidecar_bytes = sum(p.stat().st_size for p in vector_path.rglob("*") if p.is_file()) if vector_path.is_dir() else 0
    phase = "search"
    times, recall, hit = [], [], []
    for i, expected in enumerate(oracle):
        started = time.perf_counter()
        found = search(i)
        times.append((time.perf_counter() - started) * 1000)
        recall.append(len(set(found) & expected) / 10)
        hit.append(int(chosen[i] in found))
    target, deleted = map(int, chosen[-2:])
    if args.backend == "lance":
        stale = matches(queries[-2]) + matches(queries[-1])
        assert {target, deleted} <= {item["id"] for item in stale}
    started = time.perf_counter()
    with memory.connect() as db:
        db.execute("UPDATE turns SET gm='Corrected.',event='Corrected authoritative event.' WHERE id=?", (target,))
        db.execute("DELETE FROM turns WHERE id=?", (deleted,))
    mutation_ms = (time.perf_counter() - started) * 1000
    sync_ms = None
    if args.backend == "lance":
        assert not {target, deleted} & set(validated(stale))
        assert not {target, deleted} & set(search(len(queries) - 2) + search(len(queries) - 1))
        started = time.perf_counter()
        table.delete(f"id IN ({target},{deleted})")
        table.add(pa.Table.from_pylist([{
            "id":target, "campaign":"test", "digest":digest("Corrected authoritative event."),
            "vector":vectors[target - 1].tolist(),
        }], schema=table.schema))
        sync_ms = (time.perf_counter() - started) * 1000
        table = lancedb.connect(vector_path).open_table("events")
        assert target in search(len(queries) - 2)
        assert deleted not in search(len(queries) - 1)
    else:
        with memory.connect() as db:
            assert not db.execute("SELECT 1 FROM event_embeddings WHERE turn_id IN (?,?)", (target, deleted)).fetchone()
            assert not db.execute("SELECT 1 FROM memory_events_fts WHERE rowid=?", (deleted,)).fetchone()
    stop.set()
    memory.worker.shutdown()
    print(json.dumps({
        "backend":args.backend, "exchanges":args.exchanges, "queries":len(queries),
        "sqlite_seed_s":base_seconds, "vector_build_s":vector_seconds,
        "sqlite_bytes":size_before, "sidecar_bytes":sidecar_bytes, "peak_rss_bytes":peaks,
        "p50_ms":statistics.median(times), "p95_ms":sorted(times)[37],
        "recall_at_10":statistics.mean(recall), "older_target_hits":sum(hit[:20]),
        "recent_target_hits":sum(hit[20:]), "correction_and_deletion_passed":True,
        "sqlite_mutation_ms":mutation_ms, "sidecar_sync_ms":sync_ms,
    }))


if __name__ == "__main__":
    main()
