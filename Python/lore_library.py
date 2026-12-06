# SPDX-License-Identifier: AGPL-3.0-only
"""Local, incremental Pathfinder PDF retrieval index. No network or model required."""
import argparse
import json
import os
import re
import sqlite3
import threading
import unicodedata
from contextlib import contextmanager
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parent.parent / "PDFs"
STOP = set("""a an the and or for but to of on in at as by with from into out upon
i me my mine our we us you your he him his she her they them their it its
what where when who why how can could would should do does did doing done
am are is was were been be being have has had get got make made take look
see feel know tell ask describe explain go going come going want try
about around through over under again more less some any all there here
character player gm circe campaign game room woman man person people
now just next then very thing things something anything well like
pathfinder pf2e pdf rule rules rulebook lore source sources book official canon reference references""".split())

PUBLISHED_CORE = {"pzo12001": "Pathfinder Player Core", "pzo12002": "Pathfinder GM Core",
                  "pzo12003": "Pathfinder Monster Core", "pzo12004": "Pathfinder Player Core 2",
                  "pzo12007": "Pathfinder NPC Core"}


def rules_edition(title, path):
    key = normalized(title)
    parts = {normalized(part) for part in Path(path).parts[:-1]}
    if "remastered" in parts or re.search(r"\b(?:remaster(?:ed)?|player core|gm core|monster core|npc core)\b", key):
        return "Remastered"
    if "legacy" in parts or re.search(r"\b(?:core rulebook|game mastery guide|gamemastery guide|advanced player s? guide|bestiary)\b", key):
        return "Legacy"
    return "Edition unverified"


RULES = (
    "player core", "gm core", "game mastery guide", "gamemastery guide",
    "monster core", "npc core", "impossible magic", "book of the dead",
    "treasure vault", "guns gears", "guns and gears", "dark archive",
    "dark archives", "battlecry", "war of immortals", "rage of elements",
    "howl of the wild", "feybound", "bestiary", "secrets of magic",
    "core rulebook", "advanced player", "beginner box"
)
LORE = (
    "lost omens", "world guide", "character guide", "travel guide",
    "impossible lands", "divine mysteries", "mwangi expanse", "legends",
    "grand bazaar", "pathfinder society guide", "knights of lastwall",
    "firebrands", "rival academies", "highhelm", "high seas",
    "hellfire dispatches", "chel iax", "cheliax", "draconic codex",
    "shining kingdoms", "monsters of myth", "absalom", "gods magic",
    "gods and magic", "saga lands", "tian xia"
)


def normalized(v):
    v = unicodedata.normalize("NFKC", str(v)).casefold()
    return " ".join(re.findall(r"[^\W_]+", v))


def classify(path):
    parts = [normalized(p) for p in path.parts[:-1]]
    if any(p in {"gm adventures", "gm", "private", "adventures", "adventure paths"} for p in parts):
        return "private"
    name = normalized(path.stem)
    if re.search(r"\b(?:adventure path|society scenario|bounty|quest scenario)\b", name) or re.search(r"\b(?:pzo(?:95|15|90|16|10)[0-9]{2,}|pathfinder\s+\d{3})\b", name):
        return "private"
    if any(p in {"rules", "rulebooks"} for p in parts):
        return "rules"
    if any(p in {"lore", "lost omens"} for p in parts):
        return "lore"
    if any(t in name for t in LORE) or re.search(r"\bpzo93\d{2}\b", name):
        return "lore"
    if any(t in name for t in RULES):
        return "rules"
    if "errata" in name:
        return "rules"
    return "unclassified"  # fail closed; don't accidentally expose an adventure PDF


def terms(text, limit=16):
    tokens = re.findall(r"[^\W_]+", normalized(text))
    result = []
    for token in tokens:
        if len(token) > 2 and not token.isnumeric() and token not in STOP and token not in result:
            result.append(token)
    return result[:limit]


def matching_term(word):
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def passage_match(text, query_terms):
    """Score direct coverage and contiguous phrases in the actual passage."""
    focus = [matching_term(word) for word in query_terms]
    wanted = set(focus)
    tokens = [matching_term(word) for word in normalized(text).split() if word not in STOP]
    found = set(tokens) & wanted
    phrase_hits = 0
    if len(focus) > 1:
        pairs = set(zip(focus, focus[1:]))
        phrase_hits = len(pairs.intersection(zip(tokens, tokens[1:])))
    nearest = {word: -len(tokens) for word in wanted}
    narrowest = len(tokens) + 1
    for pos, word in enumerate(tokens):
        if word in found:
            nearest[word] = pos
            if len(found) > 1:
                narrowest = min(narrowest, pos - min(nearest[key] for key in found) + 1)
    proximity = len(found) / narrowest if len(found) > 1 else 0
    return len(found), phrase_hits, proximity


def rule_excerpt(body, topic):
    """Keep the text near the query match when the chapter block is long."""
    words = body.split()
    if len(body) <= 1250:
        return body
    wanted = tuple(dict.fromkeys(matching_term(word) for word in terms(topic)))
    focus = [index for index,word in enumerate(words) if any(matching_term(token) in wanted for token in normalized(word).split())]
    windows = [" ".join(words[max(0,index-30):index+95]) for index in focus]
    return max(windows,key=lambda window:passage_match(window,wanted),default=body)[:1250]


def chunks(text):
    # PDF text is retained per physical page, with overlap across long sections.
    # Remove common personalized PDF watermarks from passages before retrieval.
    text = re.sub(r"(?im)^.*paizo\.com\s*#\s*\d+.*$", "", text)
    text = re.sub(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "[redacted]", text)
    text = re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    words = text.split()
    if len(words) < 18:
        return []
    return [" ".join(words[i:i+260]) for i in range(0, len(words), 210) if len(words[i:i+260]) >= 18]


class LoreLibrary:
    def __init__(self, root=None, base=None):
        self.root = Path(root or os.environ.get("CIRCE_PDF_FOLDER", "").strip() or DEFAULT_ROOT).expanduser().resolve()
        self.base = Path(base or Path(__file__).resolve().parent)
        self.base.mkdir(parents=True, exist_ok=True)
        self.db = self.base / "circe-lore.sqlite3"
        self.lock = threading.Lock()
        self.scanning = False
        self.last_message = ""
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS books(
                    id INTEGER PRIMARY KEY, path TEXT UNIQUE, title TEXT,
                    category TEXT NOT NULL, mtime INTEGER NOT NULL, size INTEGER NOT NULL,
                    pages INTEGER DEFAULT 0, chunks INTEGER DEFAULT 0,
                    empty_pages INTEGER DEFAULT 0, active INTEGER DEFAULT 1,
                    error TEXT DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS passages(
                    id INTEGER PRIMARY KEY, book_id INTEGER NOT NULL REFERENCES books(id),
                    page INTEGER NOT NULL, body TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS passage_book ON passages(book_id);
                CREATE TABLE IF NOT EXISTS pdf_scan_versions(
                    path TEXT PRIMARY KEY, version INTEGER NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS lore_fts USING fts5(
                    title, body, tokenize='porter unicode61 remove_diacritics 2'
                );
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def start(self):
        with self.lock:
            if self.scanning:
                return False
            self.scanning = True
        threading.Thread(target=self._scan_safe, name="circe-pdf-index", daemon=True).start()
        return True

    def _scan_safe(self):
        try:
            self.scan()
        except Exception as exc:
            self.last_message = str(exc)
            print("PDF indexing unavailable:", exc, flush=True)
        finally:
            with self.lock:
                self.scanning = False

    def scan(self):
        if not self.root.is_dir():
            self.last_message = f"PDF folder not found: {self.root}"
            print(self.last_message, flush=True)
            return
        try:
            import pymupdf
        except ImportError as exc:
            raise RuntimeError("Install PDF extraction first: python -m pip install pymupdf") from exc
        pdfs = sorted(p for p in self.root.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf" and p.resolve().is_relative_to(self.root))
        seen = {p.relative_to(self.root).as_posix() for p in pdfs}
        with self.connect() as db:
            for row in db.execute("SELECT id,path FROM books WHERE active=1").fetchall():
                if row["path"] not in seen:
                    db.execute("UPDATE books SET active=0 WHERE id=?", (row["id"],))
        changed = skipped = errors = 0
        for i, path in enumerate(pdfs, 1):
            rel = path.relative_to(self.root)
            category = classify(rel)
            try:
                stat = path.stat()
                with self.connect() as db:
                    prior = db.execute("SELECT books.*, pdf_scan_versions.version AS scan_version FROM books LEFT JOIN pdf_scan_versions USING(path) WHERE path=?", (rel.as_posix(),)).fetchone()
                    if (prior and prior["mtime"] == stat.st_mtime_ns and prior["size"] == stat.st_size and (prior["category"] == category or
                                  (category == "unclassified" and prior["category"] == "rules"
                                   and prior["title"] in PUBLISHED_CORE.values()))
                            and not prior["error"] and (category != "unclassified" or prior["scan_version"] == 1)):
                        db.execute("UPDATE books SET active=1 WHERE id=?", (prior["id"],))
                        skipped += 1
                        continue
                self.last_message = f"Indexing {i}/{len(pdfs)} PDFs."
                print(f"{self.last_message} {path.name}", flush=True)
                title = path.stem
                entries = []
                empty = 0
                with pymupdf.open(str(path)) as doc:
                    if doc.needs_pass:
                        raise ValueError("Password-protected PDF; unlock a local copy first.")
                    metadata = normalized((doc.metadata or {}).get("title", ""))
                    product = re.match(r"^(pzo1200[1-47])e?\b", metadata)
                    if category in ("unclassified", "rules") and product and product[1] in PUBLISHED_CORE:
                        category, title = "rules", PUBLISHED_CORE[product[1]]
                    total = len(doc)
                    for page in doc:
                        parts = chunks(page.get_text("text", sort=True))
                        if not parts:
                            empty += 1
                        entries.extend((page.number + 1, part) for part in parts)
                with self.connect() as db:
                    db.execute("""INSERT INTO books(path,title,category,mtime,size,pages,chunks,empty_pages,active,error)
                        VALUES(?,?,?,?,?,?,?,?,1,'') ON CONFLICT(path) DO UPDATE SET
                        title=excluded.title,category=excluded.category,mtime=excluded.mtime,size=excluded.size,
                        pages=excluded.pages,chunks=excluded.chunks,empty_pages=excluded.empty_pages,active=1,error=''""",
                        (rel.as_posix(), title, category, stat.st_mtime_ns, stat.st_size,total,len(entries),empty))
                    db.execute("INSERT OR REPLACE INTO pdf_scan_versions(path,version) VALUES(?,1)", (rel.as_posix(),))
                    bid = db.execute("SELECT id FROM books WHERE path=?", (rel.as_posix(),)).fetchone()[0]
                    db.execute("DELETE FROM lore_fts WHERE rowid IN (SELECT id FROM passages WHERE book_id=?)", (bid,))
                    db.execute("DELETE FROM passages WHERE book_id=?", (bid,))
                    for page, body in entries:
                        pid = db.execute("INSERT INTO passages(book_id,page,body) VALUES(?,?,?)", (bid,page,body)).lastrowid
                        db.execute("INSERT INTO lore_fts(rowid,title,body) VALUES(?,?,?)", (pid,title,body))
                changed += 1
                print(f"  {category}: {total} pages, {len(entries)} passages ({empty} without extractable text).", flush=True)
            except Exception as exc:
                errors += 1
                with self.connect() as db:
                    db.execute("""INSERT INTO books(path,title,category,mtime,size,active,error)
                        VALUES(?,?,?,0,0,0,?) ON CONFLICT(path) DO UPDATE SET active=0,error=excluded.error""",
                        (rel.as_posix(),path.stem,category,str(exc)[:300]))
                print(f"  Could not index {path.name}: {exc}", flush=True)
        self.last_message = f"Scan complete: {changed} indexed, {skipped} unchanged, {errors} errors."
        print(self.last_message, flush=True)

    def status(self):
        with self.connect() as db:
            rows = db.execute("SELECT category, COUNT(*) n, SUM(pages) pages, SUM(chunks) chunks FROM books WHERE active=1 GROUP BY category").fetchall()
            errors = db.execute("SELECT COUNT(*) FROM books WHERE error!=''").fetchone()[0]
        lines = ["PDF reference library:", f"Folder: {self.root}"]
        for r in rows:
            label = "GM-only (not exposed to player search)" if r["category"] == "private" else r["category"].capitalize()
            lines.append(f"- {label}: {r['n']} PDF(s), {r['pages']} pages, {r['chunks']} searchable passages")
        if not rows:
            lines.append("No PDFs indexed yet.")
        if errors:
            lines.append(f"Indexing errors: {errors} (check the bridge window).")
        if self.scanning:
            lines.append("Indexing in progress.")
        if self.last_message:
            lines.append(self.last_message)
        if any(r["category"] == "unclassified" for r in rows):
            lines.append("Unclassified PDFs are excluded from retrieval. Place them in Rules, Lore or GM Adventures.")
        return "\n".join(lines)

    def search(self, query, context="", private=False, limit=5, adventure=None, *, rules_only=False):
        direct = terms(query,12)
        extra = [x for x in terms(context,12) if x not in direct][:6]
        all_terms = direct + extra
        if not all_terms:
            return []
        allowed = ("private",) if private else ("rules",) if rules_only else ("rules","lore")
        marks = ",".join("?" for _ in allowed)
        if private and not adventure:
            return []  # adventure sources require an explicitly selected adventure
        # Query constructed from escaped individual words; never arbitrary FTS syntax.
        expression = " OR ".join('"' + word + '"' for word in all_terms)
        sql = f"""SELECT p.id,b.title,b.category,b.path,p.page,p.body,bm25(lore_fts,0.10,1.0) AS rank
                FROM lore_fts JOIN passages p ON p.id=lore_fts.rowid
                JOIN books b ON b.id=p.book_id
                WHERE lore_fts MATCH ? AND b.active=1 AND b.category IN ({marks})
                AND (? IS NULL OR instr(lower(b.title),lower(?))>0)
                ORDER BY rank LIMIT 80"""
        with self.connect() as db:
            expressions = [expression]
            if len(direct) > 1:
                expressions.insert(0, " AND ".join('"' + word + '"' for word in direct))
            rows = {r["id"]: r for search in expressions
                    for r in db.execute(sql, (search, *allowed, adventure, adventure))}
        ranked = []
        query_count = len(set(map(matching_term, direct)))
        required = min(3, max(2, (query_count + 1) // 2)) if query_count > 1 else query_count
        for r in rows.values():
            direct_hits, phrases, proximity = passage_match(r["body"], direct)
            extra_hits, _, _ = passage_match(r["body"], extra)
            if direct_hits < required or (not direct and not extra_hits):
                continue
            if required > 1 and not phrases and proximity < 0.10:
                continue
            title_hits, _, _ = passage_match(r["title"], direct)
            rank = 4*direct_hits + 3*phrases + 3*proximity + 0.35*extra_hits + 0.2*title_hits + min(3.0 if rules_only else 1.0, -r["rank"])
            ranked.append((rank,r))
        results, seen = [], set()
        for score, r in sorted(ranked,key=lambda x:x[0],reverse=True):
            key = (r["title"],r["page"])
            if key in seen:
                continue
            seen.add(key)
            results.append({"book":r["title"], "category":r["category"], "pdf_page":r["page"],
                            "passage":rule_excerpt(r["body"],query) if rules_only else r["body"][:1700], "score":round(score, 3),
                            **({"edition": rules_edition(r["title"],r["path"])} if rules_only else {})})
            if len(results) >= limit:
                break
        return results

    def search_rules(self, query, topics=()):
        """Retrieve across focused rule sections; interleave separate rule concepts."""
        pools, seen_topics = [], set()
        for topic in (*topics[:4], query):
            key = tuple(terms(topic, 12))
            if not key or key in seen_topics:
                continue
            seen_topics.add(key)
            hits = self.search(topic, limit=12, rules_only=True)
            if hits:
                # A higher edition only wins among comparably relevant hits.
                best = hits[0]["score"]
                hits.sort(key=lambda hit: (
                    hit["score"] >= best - 1.2 and hit["edition"] == "Remastered", hit["score"]),reverse=True)
                pools.append(hits[:3])
        selected, seen = [], set()
        for rank in range(3):
            for pool in pools:
                if rank >= len(pool):
                    continue
                hit = pool[rank]
                key = hit["book"], hit["pdf_page"]
                if key not in seen:
                    seen.add(key)
                    selected.append(hit)
        return selected

    def command(self,text):
        if re.fullmatch(r"\(\s*(?:lore|pdf)(?:\s+status)?\s*\)",text,re.I):
            return self.status()
        if re.fullmatch(r"\(\s*(?:index|reindex|scan)\s+(?:pdfs|lore)\s*\)",text,re.I):
            return "✓ PDF scan started in background." if self.start() else "PDF scan already running."
        m = re.fullmatch(r"\(\s*(?:lore|pdf)\s+search\s+(.+?)\s*\)",text,re.I)
        if m:
            hits = self.search(m.group(1),limit=6)
            if not hits:
                return "No matching public PDF passages found. Check (lore status)."
            return "Matching public references:\n" + "\n".join(f"- {h['book']} — PDF page {h['pdf_page']}" for h in hits)
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action",choices=["index","status","search"])
    parser.add_argument("query",nargs="*")
    parser.add_argument("--folder")
    args=parser.parse_args()
    library=LoreLibrary(args.folder)
    if args.action=="index":
        library.scan()
        print(library.status())
    elif args.action=="status":
        print(library.status())
    else:
        for hit in library.search(" ".join(args.query)):
            print(f"{hit['book']} — PDF page {hit['pdf_page']}")


if __name__=="__main__":
    main()
