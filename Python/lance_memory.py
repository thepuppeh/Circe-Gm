# SPDX-License-Identifier: AGPL-3.0-only
"""Disposable semantic event index. Only SQLite can authorize and supply text."""
import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


ELIGIBLE = "processed=1 AND event!='' AND (coalesce(private_hook,'')='' OR instr(lower(event),lower(private_hook))=0)"


def fingerprint(text):
    return hashlib.sha256(text.encode()).hexdigest()


class LanceMemory:
    def __init__(self, path, search):
        self.path = Path(path)
        self.search = search
        self.initialization_error = None
        # CampaignMemory starts on the bridge's main thread before it serves HTTP.
        # Loading Windows native extensions in the index worker can stall the server.
        try:
            import pyarrow
            import lancedb
        except Exception as error:
            self.initialization_error = f"{type(error).__name__}: {error}"
            print(f"LanceDB initialization failed; using SQLite retrieval: {self.initialization_error}",flush=True)
        else:
            self.arrow = pyarrow
            self.client = lancedb
        self.jobs = ThreadPoolExecutor(max_workers=1, thread_name_prefix="circe-lance")
        self.lock = threading.Lock()
        self.pending = set()
        self.active = set()
        self.tables = set()
        self.ready = {}
        self.retry_after = {}
        self.rebuild = set()

    def database(self):
        return self.client.connect(str(self.path))

    def table_name(self, campaign):
        return "events_v1_" + fingerprint(json.dumps([campaign, self.search.embedder.model]))[:40]

    def revision(self, campaign):
        with self.search.connect() as db:
            row = db.execute("SELECT revision FROM lance_event_revisions WHERE campaign=?", (campaign,)).fetchone()
        return row[0] if row else 0

    def ensure(self, campaign):
        if self.initialization_error or not self.search.embedder:
            return
        revision = self.revision(campaign)
        with self.lock:
            self.active.add(campaign)
            if (campaign in self.pending or time.monotonic() < self.retry_after.get(campaign, 0)
                    or (self.ready.get(campaign) == revision and campaign not in self.rebuild)):
                return
            self.pending.add(campaign)
            self.jobs.submit(self.sync, campaign, revision)

    def refresh_if_active(self, campaign):
        with self.lock:
            active = campaign in self.active
        if active:
            self.ensure(campaign)

    def deactivate(self, campaign):
        with self.lock:
            self.active.discard(campaign)

    def health(self, campaign):
        if self.initialization_error:
            return {"status":"optional dependencies unavailable","error":self.initialization_error}
        if not campaign:
            return {"status":"awaiting a campaign request"}
        revision = self.revision(campaign)
        with self.lock:
            indexed = self.ready.get(campaign)
            if campaign in self.pending:
                state = "indexing"
            elif time.monotonic() < self.retry_after.get(campaign, 0):
                state = "retry cooldown"
            elif campaign in self.rebuild:
                state = "rebuild pending"
            elif indexed == revision:
                state = "up to date"
            else:
                state = "catch-up pending" if indexed is not None else "not verified this session"
        return {"status":state, "sqlite_revision":revision, "indexed_revision":indexed}

    def sync(self, campaign, revision):
        complete = False
        try:
            complete = self.refresh(campaign)
            with self.lock:
                if complete:
                    self.ready[campaign] = revision
                    self.rebuild.discard(campaign)
                else:
                    self.retry_after[campaign] = time.monotonic() + 15
        except Exception as error:
            print(f"LanceDB index unavailable ({campaign}): {type(error).__name__}: {error}", flush=True)
            with self.lock:
                self.retry_after[campaign] = time.monotonic() + 30
                self.rebuild.add(campaign)
        finally:
            with self.lock:
                self.pending.discard(campaign)
        if complete and self.revision(campaign) != revision:
            self.refresh_if_active(campaign)

    def refresh(self, campaign):
        pa = self.arrow
        db = self.database()
        name = self.table_name(campaign)
        with self.lock:
            rebuild = campaign in self.rebuild
        if rebuild:
            db.drop_table(name, ignore_missing=True)
        table = db.open_table(name) if name in db.table_names() else None
        indexed = {row["id"]:row["digest"] for row in table.search().select(["id", "digest"]).limit(None).to_list()} if table is not None else {}
        removed = set(indexed)
        model = self.search.embedder.model
        limit = getattr(self.search.embedder, "batch_limit", 24)
        cursor = 0
        while True:
            with self.search.connect() as sqlite:
                rows = sqlite.execute(f"""
                    SELECT t.id,t.event FROM turns t
                    WHERE t.campaign=? AND t.id>? AND {ELIGIBLE}
                    ORDER BY t.id LIMIT ?
                """, (campaign, cursor, limit)).fetchall()
            if not rows:
                break
            cursor = rows[-1]["id"]
            removed.difference_update(row["id"] for row in rows)
            changed = [(row["id"], row["event"], fingerprint(row["event"])) for row in rows
                       if row["id"] not in indexed or indexed[row["id"]] != fingerprint(row["event"])]
            if not changed:
                continue
            ids = [row[0] for row in changed]
            with self.search.connect() as sqlite:
                vectors = {row["turn_id"]:json.loads(row["vector"]) for row in sqlite.execute(
                    f"SELECT turn_id,vector FROM event_embeddings WHERE model=? AND turn_id IN ({','.join('?' for _ in ids)})",
                    (model, *ids))}
            # The cache and the event must be read from the same authoritative version.
            current = self.authorize(campaign, {ident:digest for ident, _, digest in changed})
            changed = [row for row in changed if row[0] in current]
            missing = [(ident, text) for ident, text, _ in changed if ident not in vectors]
            if missing:
                fresh = self.search.embedder([text[:1200] for _, text in missing])
                if not fresh or len(fresh) != len(missing):
                    return False
                vectors.update((ident, vector) for (ident, _), vector in zip(missing, fresh))
            entries = [{"id":ident, "digest":digest, "vector":vectors[ident]} for ident, _, digest in changed]
            if not entries:
                continue
            if table is None:
                schema = pa.schema([("id", pa.int64()), ("digest", pa.string()),
                                    ("vector", pa.list_(pa.float32(), len(entries[0]["vector"])))])
                table = db.create_table(name, schema=schema)
            (table.merge_insert("id").when_matched_update_all().when_not_matched_insert_all().execute(entries))
        if table is not None:
            stale = sorted(removed)
            for start in range(0, len(stale), 256):
                table.delete("id IN (" + ",".join(str(ident) for ident in stale[start:start + 256]) + ")")
            with self.lock:
                self.tables.add(campaign)
        return True

    def authorize(self, campaign, fingerprints):
        if not fingerprints:
            return {}
        ids = tuple(fingerprints)
        with self.search.connect() as sqlite:
            rows = sqlite.execute(f"""
                SELECT id,event FROM turns WHERE campaign=? AND {ELIGIBLE}
                AND id IN ({','.join('?' for _ in ids)})
            """, (campaign, *ids)).fetchall()
        return {row["id"]:row["event"] for row in rows if fingerprint(row["event"]) == fingerprints[row["id"]]}

    def nearest(self, campaign, query_vector):
        if self.initialization_error:
            return {}, {}
        try:
            db = self.database()
            name = self.table_name(campaign)
            if name not in db.table_names():
                with self.lock:
                    if campaign in self.tables:
                        self.ready.pop(campaign, None)
                        self.tables.discard(campaign)
                return {}, {}
            table = db.open_table(name)
            hits = (table.search(query_vector).distance_type("cosine").select(["id", "digest", "_distance"])
                    .limit(96).to_list())
        except Exception:
            with self.lock:
                self.rebuild.add(campaign)
            return {}, {}
        current = self.authorize(campaign, {row["id"]:row["digest"] for row in hits})
        return current, {row["id"]:max(-1, min(1, 1 - row["_distance"])) for row in hits if row["id"] in current}
