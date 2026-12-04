# SPDX-License-Identifier: AGPL-3.0-only
"""Local retrieval ranking and context limits."""
import json
import hashlib
import math
import os
import re
import threading
import time
from http.client import HTTPConnection, HTTPException
from artwork_models import GPU
from lance_memory import ELIGIBLE, LanceMemory


def budget(name, default):
    return setting_int(name, default, 256, 24000)


def setting_int(name, default, minimum, maximum):
    try:
        return max(minimum, min(maximum, int(os.environ.get(name, default))))
    except ValueError:
        return default


def size(value):
    return len(json.dumps(value, ensure_ascii=False))


def fit(items, limit):
    """Keep ranked items in order, admitting only whole items that fit."""
    selected = []
    used = 2
    for item in items:
        cost = size(item) + (2 if selected else 0)
        if used + cost <= limit:
            selected.append(item)
            used += cost
    return selected


def event_terms(text, limit=16):
    ignored = {"the", "and", "for", "are", "not", "but", "did", "can", "our", "you",
               "any", "all", "some", "other", "only", "also", "how", "was", "get",
               "again", "about", "after", "before", "character", "could", "event",
               "happened", "happens", "history", "last", "miss", "recall", "remember",
               "scene", "tell", "that", "their", "them", "then", "there", "they",
               "this", "think", "what", "when", "where", "which", "with", "would",
               "have", "does", "campaign", "reminisce", "week", "month", "year",
               "back", "previously", "earlier", "already", "been", "ever", "from",
               "were", "your", "meet", "met", "see", "seen", "her", "him", "his", "hers", "here"}
    return list(dict.fromkeys(
        token for token in re.findall(r"[^\W_]+", text.casefold())
        if len(token) > 2 and token not in ignored
    ))[:limit]


def history_topics(query):
    general = {"career", "occupation", "profession", "background", "job", "details", "information", "memory"}
    return [word for word in event_terms(query) if word not in general]


def keyword_root(word):
    for ending in ("ing", "ed", "s", "e"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[:-len(ending)]
    return word


def concise_events(scored, labels):
    """Keep distinct developments and prefer them to repeated social beats."""
    social = set("witnessed asks asked question questions answers answered replies replied greeted greeting greets nod nods nodded smiles smiled chat chats talked spoke talk conversation discusses discussed meets thanks thanked welcomes welcomed player group".split())
    names = {word for label in labels for word in event_terms(label)}
    significant, routine = [], []
    for score, eid, event in sorted(scored, reverse=True):
        tokens = set(event_terms(event, limit=None)) - names
        item = (score, eid, event, tokens)
        if re.search(r"(?:NPC claim \(|Rumour[ :(]|Assumption[ :(])", event) or len(tokens - social) >= 2:
            significant.append(item)
        else:
            routine.append(item)
    chosen = []
    def evidence_type(text):
        return (tuple(re.findall(r"(?:Witnessed:|NPC claim \(|Rumour[ :(]|Assumption[ :(])", text)),
                bool(re.search(r"\b(?:never|not|failed)\b", text, re.I)))

    for score, eid, event, tokens in significant or routine:
        detail = set(re.findall(r"\b\d+\b", event))
        if any(event.casefold() == old.casefold() or (
            tokens and tokens & other and len(tokens & other) / len(tokens | other) >= 0.72
            and evidence_type(event) == evidence_type(old)
            and detail == set(re.findall(r"\b\d+\b", old))
        ) for _, _, old, other in chosen):
            continue
        chosen.append((score, eid, event, tokens))
        if len(chosen) == 6:
            break
    return [(score, eid, event) for score, eid, event, _ in chosen]


def unit(vector):
    if not isinstance(vector, list) or not 1 <= len(vector) <= 8192:
        raise ValueError("Invalid embedding dimensions")
    length = math.hypot(*vector)
    if not length or not math.isfinite(length):
        raise ValueError("Invalid embedding values")
    return [value / length for value in vector]


class LocalEmbeddings:
    """Optional Ollama embeddings. A failed service falls back to keywords."""
    def __init__(self, model):
        self.model = model.strip()
        self.retry_after = 0
        self.lock = threading.Lock()
        self.last_success = None
        self.last_status = "idle"
        self.failure = None
        self.requests = 0
        self.cold_timeout = setting_int("CIRCE_EMBED_COLD_TIMEOUT", 20, 1, 120)
        self.warm_timeout = setting_int("CIRCE_EMBED_WARM_TIMEOUT", 8, 1, 120)
        self.batch_limit = setting_int("CIRCE_EMBED_BATCH_SIZE", 24, 4, 64)

    def request_vectors(self, texts, timeout):
        connection = HTTPConnection("127.0.0.1", 11434, timeout=timeout)
        self.requests += 1
        try:
            with GPU.gameplay():
                connection.request(
                    "POST", "/api/embed",
                    body=json.dumps({"model": self.model, "input": texts, "keep_alive": "10m", "truncate": True}),
                    headers={"Content-Type": "application/json"},
                )
                with connection.getresponse() as response:
                    if response.status != 200:
                        body = response.read(4096).decode("utf-8", errors="replace")
                        print(f"Ollama /api/embed model={self.model!r} HTTP {response.status}: {body!r}", flush=True)
                        return response.status, body
                    return 200, json.load(response)["embeddings"]
        finally:
            connection.close()

    def __call__(self, texts):
        with self.lock:
            now = time.monotonic()
            if self.model.casefold().endswith((":cloud", "-cloud")):
                self.last_status = "local model required"
                return None
            if now < self.retry_after:
                self.last_status = f"cooldown after {self.failure}"
                return None
            cold = self.last_success is None or now - self.last_success >= 540
            timeout = self.cold_timeout if cold else self.warm_timeout
            try:
                status, vectors = self.request_vectors(texts, timeout)
                if status == 400 and re.search(r"context length|too (?:long|many tokens)", vectors, re.I):
                    shortened = [text[:256] for text in texts]
                    if shortened != texts:
                        status, vectors = self.request_vectors(shortened, timeout)
                if status != 200:
                    raise ValueError(f"Ollama returned HTTP {status}; see response body above")
                if len(vectors) != len(texts):
                    raise ValueError("Unexpected embedding count")
                vectors = [unit(vector) for vector in vectors]
                if len({len(vector) for vector in vectors}) != 1:
                    raise ValueError("Inconsistent embedding dimensions")
                self.last_success = time.monotonic()
                self.failure = None
                self.last_status = "cold batch" if cold else "warm batch"
                return vectors
            except (OSError, HTTPException, ValueError, TypeError, KeyError) as error:
                self.last_success = None
                self.last_status = "timeout" if isinstance(error, TimeoutError) else "unavailable"
                self.failure = self.last_status
                if isinstance(error, TimeoutError):
                    self.batch_limit = max(4, self.batch_limit // 2)
                self.retry_after = time.monotonic() + (5 if isinstance(error, TimeoutError) else 20)
                print(f"Memory embeddings {self.last_status} ({'cold' if cold else 'warm'} budget {timeout}s): {error}", flush=True)
                return None


class EventSearch:
    """Derived event index and embeddings stored alongside the campaign database."""
    def __init__(self, connect, embedder, lance_path=None):
        self.connect = connect
        self.embedder = embedder
        self.query_cache = {}
        self.lock = threading.Lock()
        self.lance = LanceMemory(lance_path, self) if lance_path is not None and embedder else None
        with connect() as db:
            db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS event_embeddings(
                    turn_id INTEGER NOT NULL, model TEXT NOT NULL, vector TEXT NOT NULL,
                    PRIMARY KEY(turn_id, model));
                CREATE INDEX IF NOT EXISTS event_embedding_model ON event_embeddings(model,turn_id DESC);
                CREATE TABLE IF NOT EXISTS lance_event_revisions(campaign TEXT PRIMARY KEY, revision INTEGER NOT NULL);
                CREATE TRIGGER IF NOT EXISTS lance_turn_insert AFTER INSERT ON turns
                WHEN new.processed=1 AND new.event!='' BEGIN
                    INSERT INTO lance_event_revisions VALUES(new.campaign,1)
                    ON CONFLICT(campaign) DO UPDATE SET revision=revision+1;
                END;
                CREATE TRIGGER IF NOT EXISTS lance_turn_update AFTER UPDATE OF event,processed,private_hook,campaign ON turns
                WHEN old.event IS NOT new.event OR old.processed IS NOT new.processed
                OR old.private_hook IS NOT new.private_hook OR old.campaign IS NOT new.campaign BEGIN
                    INSERT INTO lance_event_revisions VALUES(old.campaign,1)
                    ON CONFLICT(campaign) DO UPDATE SET revision=revision+1;
                    INSERT INTO lance_event_revisions SELECT new.campaign,1 WHERE old.campaign!=new.campaign
                    ON CONFLICT(campaign) DO UPDATE SET revision=revision+1;
                END;
                CREATE TRIGGER IF NOT EXISTS lance_turn_delete AFTER DELETE ON turns
                WHEN old.processed=1 AND old.event!='' BEGIN
                    INSERT INTO lance_event_revisions VALUES(old.campaign,1)
                    ON CONFLICT(campaign) DO UPDATE SET revision=revision+1;
                END;
                CREATE TABLE IF NOT EXISTS entity_embeddings(
                    entity_id INTEGER NOT NULL, model TEXT NOT NULL, digest TEXT NOT NULL, vector TEXT NOT NULL,
                    PRIMARY KEY(entity_id, model));
                CREATE TRIGGER IF NOT EXISTS entity_embeddings_delete AFTER DELETE ON entities BEGIN
                    DELETE FROM entity_embeddings WHERE entity_id=old.id;
                END;
                CREATE TABLE IF NOT EXISTS event_index_state(version INTEGER PRIMARY KEY);
                CREATE VIRTUAL TABLE IF NOT EXISTS memory_events_fts USING fts5(
                    summary, transcript, tokenize='porter unicode61');
                INSERT INTO memory_events_fts(rowid,summary,transcript)
                    SELECT id,event,player || ' ' || gm
                    FROM (SELECT 1 WHERE NOT EXISTS(SELECT 1 FROM event_index_state WHERE version=1))
                    CROSS JOIN turns WHERE processed=1 AND event!='';
                INSERT OR IGNORE INTO event_index_state VALUES(1);
                CREATE TRIGGER IF NOT EXISTS memory_events_insert AFTER INSERT ON turns
                WHEN new.processed=1 AND new.event!='' BEGIN
                    INSERT INTO memory_events_fts(rowid,summary,transcript)
                    VALUES(new.id,new.event,new.player || ' ' || new.gm);
                END;
                CREATE TRIGGER IF NOT EXISTS memory_events_update
                AFTER UPDATE OF event,processed,player,gm ON turns
                WHEN old.event IS NOT new.event OR old.processed IS NOT new.processed
                     OR old.player IS NOT new.player OR old.gm IS NOT new.gm BEGIN
                    DELETE FROM memory_events_fts WHERE rowid=old.id;
                    INSERT INTO memory_events_fts(rowid,summary,transcript)
                    SELECT new.id,new.event,new.player || ' ' || new.gm
                    WHERE new.processed=1 AND new.event!='';
                    DELETE FROM event_embeddings WHERE turn_id=old.id
                    AND (old.event IS NOT new.event OR new.processed!=1);
                END;
                CREATE TRIGGER IF NOT EXISTS memory_events_delete AFTER DELETE ON turns BEGIN
                    DELETE FROM memory_events_fts WHERE rowid=old.id;
                    DELETE FROM event_embeddings WHERE turn_id=old.id;
                END;
            """)
        # A separate derived index keeps older bridge/database readers compatible.
        signature = "lower(trim(replace(replace(replace({}.event,char(10),' '),char(13),' '),'  ',' '),' .'))"
        with connect() as db:
            db.executescript(f"""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS memory_event_groups(
                    id INTEGER PRIMARY KEY, campaign TEXT NOT NULL, signature TEXT NOT NULL,
                    UNIQUE(campaign,signature));
                CREATE TABLE IF NOT EXISTS memory_event_members(
                    turn_id INTEGER PRIMARY KEY, group_id INTEGER NOT NULL);
                CREATE INDEX IF NOT EXISTS memory_event_members_group ON memory_event_members(group_id,turn_id);
                INSERT OR IGNORE INTO memory_event_groups(campaign,signature)
                    SELECT t.campaign,{signature.format("t")}
                    FROM (SELECT 1 WHERE NOT EXISTS(SELECT 1 FROM event_index_state WHERE version=2))
                    CROSS JOIN turns t WHERE t.processed=1 AND t.event!='';
                INSERT OR IGNORE INTO memory_event_members
                    SELECT t.id,g.id
                    FROM (SELECT 1 WHERE NOT EXISTS(SELECT 1 FROM event_index_state WHERE version=2))
                    CROSS JOIN turns t JOIN memory_event_groups g
                    ON g.campaign=t.campaign AND g.signature={signature.format("t")}
                    WHERE t.processed=1 AND t.event!='';
                INSERT OR IGNORE INTO event_index_state VALUES(2);
                CREATE TRIGGER IF NOT EXISTS memory_group_insert AFTER INSERT ON turns
                WHEN new.processed=1 AND new.event!='' BEGIN
                    INSERT OR IGNORE INTO memory_event_groups(campaign,signature)
                    VALUES(new.campaign,{signature.format("new")});
                    INSERT INTO memory_event_members
                    SELECT new.id,id FROM memory_event_groups
                    WHERE campaign=new.campaign AND signature={signature.format("new")};
                END;
                CREATE TRIGGER IF NOT EXISTS memory_group_update AFTER UPDATE OF event,processed,campaign ON turns
                WHEN old.event IS NOT new.event OR old.processed IS NOT new.processed
                     OR old.campaign IS NOT new.campaign BEGIN
                    DELETE FROM memory_event_members WHERE turn_id=old.id;
                    INSERT OR IGNORE INTO memory_event_groups(campaign,signature)
                    SELECT new.campaign,{signature.format("new")} WHERE new.processed=1 AND new.event!='';
                    INSERT INTO memory_event_members
                    SELECT new.id,id FROM memory_event_groups WHERE campaign=new.campaign
                    AND signature={signature.format("new")} AND new.processed=1 AND new.event!='';
                    DELETE FROM memory_event_groups WHERE campaign=old.campaign AND signature={signature.format("old")}
                    AND NOT EXISTS(SELECT 1 FROM memory_event_members m WHERE m.group_id=memory_event_groups.id);
                END;
                CREATE TRIGGER IF NOT EXISTS memory_group_delete AFTER DELETE ON turns BEGIN
                    DELETE FROM memory_event_members WHERE turn_id=old.id;
                    DELETE FROM memory_event_groups WHERE campaign=old.campaign AND signature={signature.format("old")}
                    AND NOT EXISTS(SELECT 1 FROM memory_event_members m WHERE m.group_id=memory_event_groups.id);
                END;
            """)

    def candidates(self, campaign, query, labels):
        terms = history_topics(query)
        phrases = ['"' + token + '"' for token in terms]
        for label in labels:
            tokens = re.findall(r"[^\W_]+", label.casefold())
            if tokens:
                phrases.append('"' + " ".join(tokens) + '"')
        expression = " OR ".join(dict.fromkeys(phrases))
        with self.connect() as db:
            db.execute("BEGIN")
            lexical = db.execute("""
                WITH matches AS MATERIALIZED (
                    SELECT t.id,m.group_id,bm25(memory_events_fts,5,1) AS rank
                    FROM memory_events_fts f JOIN turns t ON t.id=f.rowid
                    JOIN memory_event_members m ON m.turn_id=t.id
                    WHERE memory_events_fts MATCH ? AND t.campaign=?
                ), ranked AS (
                    SELECT id,rank,row_number() OVER(PARTITION BY group_id ORDER BY rank,id DESC) AS position
                    FROM matches
                )
                SELECT t.id,t.event,t.player,t.gm FROM ranked r JOIN turns t ON t.id=r.id
                WHERE r.position=1 ORDER BY r.rank,t.id DESC LIMIT 48
            """, (expression, campaign)).fetchall() if expression else []
            recent = db.execute("""
                SELECT t.id,t.event FROM (
                    SELECT max(m.turn_id) AS id FROM memory_event_groups g
                    JOIN memory_event_members m ON m.group_id=g.id WHERE g.campaign=?
                    GROUP BY g.id ORDER BY id DESC LIMIT ?
                ) r JOIN turns t ON t.id=r.id ORDER BY t.id DESC
            """, (campaign, 64 if expression and self.embedder else 6)).fetchall() if self.embedder or not expression else []
            cached = db.execute("""
                SELECT t.id,t.event,e.vector FROM (
                    SELECT max(e.turn_id) AS id FROM event_embeddings e
                    JOIN memory_event_members m ON m.turn_id=e.turn_id
                    JOIN memory_event_groups g ON g.id=m.group_id
                    WHERE g.campaign=? AND e.model=? GROUP BY g.id ORDER BY id DESC LIMIT 512
                ) c JOIN turns t ON t.id=c.id
                JOIN event_embeddings e ON e.turn_id=t.id AND e.model=?
                ORDER BY t.id DESC LIMIT 512
            """, (campaign, self.embedder.model, self.embedder.model)).fetchall() if expression and self.embedder else []
        return lexical, recent, cached

    def semantic_scores(self, campaign, query, candidates, cached):
        vectors = {row["id"]: json.loads(row["vector"]) for row in cached}
        by_summary = {row["event"][:1200]: vectors[row["id"]] for row in cached}
        missing = {eid: event for eid, event in candidates.items() if eid not in vectors}
        limit = self.embedder.batch_limit if isinstance(self.embedder, LocalEmbeddings) else 24
        summaries = [summary for summary in dict.fromkeys(event[:1200] for event in missing.values())
                     if summary not in by_summary][:limit]
        with self.lock:
            query_vector, result = self.embed_batch(campaign, query, summaries)
            if query_vector is None:
                return {}, "keyword fallback"
            by_summary.update(zip(summaries, result))
            additions = [(eid, event, by_summary[event[:1200]]) for eid, event in missing.items()
                         if event[:1200] in by_summary and len(by_summary[event[:1200]]) == len(query_vector)]
            if additions:
                with self.connect() as db:
                    db.executemany("""
                        INSERT OR REPLACE INTO event_embeddings(turn_id,model,vector)
                        SELECT id,?,? FROM turns
                        WHERE id=? AND campaign=? AND processed=1 AND event=?
                    """, [(self.embedder.model, json.dumps(vector, separators=(",", ":")), eid, campaign, event)
                          for eid, event, vector in additions])
                vectors.update((eid, vector) for eid, _, vector in additions)
        scores = {eid: max(-1, min(1, sum(x*y for x, y in zip(query_vector, vector))))
                  for eid, vector in vectors.items() if len(vector) == len(query_vector)}
        return scores, "hybrid" if scores else "keyword fallback"

    def embed_batch(self, campaign, query, documents):
        query = query[:1200]
        key = (campaign, query)
        query_vector = self.query_cache.get(key)
        inputs = ([] if query_vector is not None else [query]) + documents
        if not inputs:
            return query_vector, []
        result = self.embedder(inputs)
        if result is None:
            return query_vector, []
        if query_vector is None:
            query_vector, *result = result
            if len(self.query_cache) >= 64:
                self.query_cache.pop(next(iter(self.query_cache)))
            self.query_cache[key] = query_vector
        elif result and len(result[0]) != len(query_vector):
            self.query_cache.pop(key, None)
            return self.embed_batch(campaign, query, documents)
        return query_vector, result

    def profile_scores(self, campaign, query, profiles):
        if not profiles or not self.embedder:
            return {}
        fingerprints = {eid: hashlib.sha256(text.encode()).hexdigest() for eid, text in profiles.items()}
        marks = ",".join("?" for _ in fingerprints)
        with self.lock, self.connect() as db:
            cached = db.execute(f"""
                SELECT c.entity_id,c.digest,c.vector FROM entity_embeddings c
                JOIN entities e ON e.id=c.entity_id WHERE e.campaign=? AND c.model=?
                AND c.entity_id IN ({marks})
            """, (campaign, self.embedder.model, *fingerprints)).fetchall()
            vectors = {r["entity_id"]: json.loads(r["vector"]) for r in cached
                       if fingerprints.get(r["entity_id"]) == r["digest"]}
        with self.lock:
            limit = self.embedder.batch_limit if isinstance(self.embedder, LocalEmbeddings) else 64
            needed = [eid for eid in profiles if eid not in vectors][:limit]
            query_vector, additions = self.embed_batch(campaign, query, [profiles[eid] for eid in needed])
            if query_vector is None:
                return {}
            if additions:
                with self.connect() as db:
                    db.executemany("""
                        INSERT OR REPLACE INTO entity_embeddings(entity_id,model,digest,vector)
                        SELECT id,?,?,? FROM entities WHERE id=? AND campaign=?
                    """, [(self.embedder.model, fingerprints[eid], json.dumps(vector, separators=(",", ":")), eid, campaign)
                          for eid, vector in zip(needed, additions)])
                vectors.update(zip(needed, additions))
        return {eid: min(1.0, sum(x*y for x, y in zip(query_vector, vector)))
                for eid, vector in vectors.items() if len(vector) == len(query_vector)}

    def search(self, campaign, query, labels, *, backend="sqlite", scene_labels=(), contextual=False):
        lexical, recent, cached = self.candidates(campaign, query, labels)
        label_terms = {keyword_root(word) for label in labels for word in event_terms(label)}
        terms = {keyword_root(word) for word in history_topics(query)} - label_terms
        recent_only = not terms and not labels and (
            not query.strip() or re.search(r"\b(?:what happened|campaign recap|last (?:week|month|year))\b", query, re.I)
        )
        candidates = {row["id"]: row["event"] for row in (*lexical, *recent, *cached)}
        patterns = [re.compile(r"(?<!\w)" + re.escape(label) + r"(?!\w)", re.I) for label in labels]
        keyword = {}
        anchored = set()
        for rank, row in enumerate(lexical):
            summary = {keyword_root(word) for word in event_terms(row["event"], limit=None)}
            document = row["event"] + " " + row["player"] + " " + row["gm"]
            summary_anchor = any(pattern.search(row["event"]) for pattern in patterns)
            if summary_anchor or any(pattern.search(document) for pattern in patterns):
                anchored.add(row["id"])
            hits = len(summary & terms)
            if terms and hits < min(len(terms), max(2, (len(terms) + 1) // 2)):
                continue
            if not terms and not summary_anchor:
                continue
            keyword[row["id"]] = 0.30 + 0.30 / (1 + rank / 8) + 0.18 * hits / max(1, len(terms))
            if summary_anchor:
                keyword[row["id"]] += 0.28
        mode = "keyword"
        similarities = {}
        supplement = {}
        semantic_floor = 0.62
        if self.embedder and (terms or labels):
            similarities, mode = self.semantic_scores(campaign, query, candidates, cached)
            if backend == "lancedb" and self.lance:
                self.lance.ensure(campaign)
                with self.lock:
                    query_vector, _ = self.embed_batch(campaign, query, [])
                if query_vector is not None:
                    events, supplement = self.lance.nearest(campaign, query_vector)
                    if events:
                        candidates.update(events)
                        similarities.update(supplement)
                        mode = "hybrid+lancedb"
                        if self.embedder.model.split(":", 1)[0].casefold() == "embeddinggemma":
                            # Calibrated against the saved campaign paraphrase and negative probes.
                            semantic_floor = max(0.48 if contextual else 0.34, max(supplement.values()) - 0.08)
        scored = []
        for eid, event in candidates.items():
            if patterns and eid not in anchored and not any(pattern.search(event) for pattern in patterns):
                continue
            score = keyword.get(eid, 0)
            similarity = similarities.get(eid, 0)
            if similarity >= (min(0.62, semantic_floor) if eid in supplement else 0.62):
                score += 0.62 * similarity
            if recent_only:
                score = 0.20
            if score:
                if any(re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", event, re.I) for label in scene_labels):
                    score += 0.08
                scored.append((score, eid, event[:600]))
        results = []
        if scored:
            # Embedding calls release the read snapshot. Recheck candidates against
            # SQLite before exposing any history selected with those vectors.
            with self.connect() as db:
                ids = tuple(eid for _, eid, _ in scored)
                marks = ",".join("?" for _ in ids)
                current = {row["id"]:row for row in db.execute(
                    f"SELECT id,event,player,gm FROM turns WHERE campaign=? AND {ELIGIBLE} AND id IN ({marks})",
                    (campaign, *ids))}
            lexical_source = {row["id"]:(row["player"], row["gm"]) for row in lexical}
            scored = [hit for hit in scored if hit[1] in current and current[hit[1]]["event"] == candidates[hit[1]]
                      and (hit[1] not in lexical_source or
                           lexical_source[hit[1]] == (current[hit[1]]["player"], current[hit[1]]["gm"]))]
        for score, eid, event in concise_events(scored, labels):
            results.append((event, {"source": "campaign history", "turn": eid, "score": round(score, 3),
                                    "keyword": round(keyword.get(eid, 0), 3),
                                    "semantic": round(similarities[eid], 3) if eid in similarities else None}))
        return results, mode
