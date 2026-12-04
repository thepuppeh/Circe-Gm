# SPDX-License-Identifier: AGPL-3.0-only
"""Reversible transcript corrections and invalidation of turn-derived memory."""
import json
import re


SCHEMA = """
CREATE TABLE IF NOT EXISTS campaign_corrections (
    id INTEGER PRIMARY KEY, campaign TEXT NOT NULL, turn_id INTEGER NOT NULL,
    reason TEXT NOT NULL, original TEXT NOT NULL, replacement TEXT NOT NULL,
    snapshot TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    undone TEXT, retired_text TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS campaign_correction_turn ON campaign_corrections(campaign,turn_id,id);
CREATE TABLE IF NOT EXISTS campaign_exchanges (
    turn_id INTEGER PRIMARY KEY REFERENCES turns(id), exchange_id TEXT NOT NULL,
    actor_uuid TEXT NOT NULL, player_input TEXT NOT NULL, mechanical INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS campaign_exchange_group ON campaign_exchanges(exchange_id,turn_id);
"""

DERIVED = {
    "facts": "turn_id=?",
    "connections": "turn_id=?",
    "memory_conflicts": "established_turn=? OR incoming_evidence IN (SELECT id FROM memory_evidence WHERE turn_id=?)",
    "memory_evidence": "turn_id=?",
    "memory_extraction_failures": "turn_id=?",
    "campaign_scene_signals": "turn_id=?",
    "campaign_scene_updates": "turn_id=?",
}


class CampaignCorrections:
    def __init__(self, memory):
        self.memory = memory
        with memory.connect() as db:
            db.executescript(SCHEMA)
            if "retired_text" not in {row["name"] for row in db.execute("PRAGMA table_info(campaign_corrections)")}:
                db.execute("ALTER TABLE campaign_corrections ADD COLUMN retired_text TEXT NOT NULL DEFAULT ''")

    def previous_exchange(self, campaign, actor, *, cancel=False):
        with self.memory.lock:
            with self.memory.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                db.create_function("circe_fold", 1, str.casefold, deterministic=True)
                latest = db.execute("""
                    SELECT t.id,t.gm,x.* FROM turns t LEFT JOIN campaign_exchanges x ON x.turn_id=t.id
                    WHERE t.campaign=? AND (t.player<>'' OR t.gm<>'') ORDER BY t.id DESC LIMIT 1
                """, (campaign,)).fetchone()
                if not latest or not actor or latest["actor_uuid"] != actor:
                    return None, "There is no latest tracked exchange for this character. Earlier turns can be reviewed by turn ID."
                rows = db.execute("""
                    SELECT t.id,t.gm,x.mechanical FROM turns t JOIN campaign_exchanges x ON x.turn_id=t.id
                    WHERE t.campaign=? AND x.exchange_id=? AND t.gm<>'' ORDER BY t.id
                """, (campaign, latest["exchange_id"])).fetchall()
                original = {"player":latest["player_input"],"gm":"\n\n".join(row["gm"] for row in rows),
                            "exchange":latest["exchange_id"]}
                if not cancel:
                    return original, ""
                intervening = db.execute("""
                    SELECT 1 FROM turns t LEFT JOIN campaign_exchanges x ON t.id=x.turn_id
                    WHERE t.campaign=? AND t.id>=? AND (t.player<>'' OR t.gm<>'')
                      AND x.exchange_id IS NOT ? LIMIT 1
                """, (campaign,rows[0]["id"],latest["exchange_id"])).fetchone()
                claim = db.execute("SELECT 1 FROM inventory_transaction_claims WHERE campaign=?", (campaign,)).fetchone()
                if any(row["mechanical"] for row in rows) or intervening or claim:
                    return None, "This exchange includes mechanics or intervening changes. Review it in Foundry before changing the campaign record."
                original["corrections"] = []
                for row in reversed(rows):
                    self.edit(db, campaign, "delete", f"#{row['id']}", "Player exchange cancellation")
                    original["corrections"].append(db.execute(
                        "SELECT max(id) FROM campaign_corrections WHERE campaign=? AND turn_id=?",
                        (campaign,row["id"])).fetchone()[0])
                self.rebuild_scene(db, campaign)
            self.memory.last_route.pop(campaign, None)
            try:
                self.memory.export(campaign)
            except OSError as error:
                return original, f"The exchange was cancelled. Obsidian export is pending: {error}"
        return original, "The exchange was cancelled and the preceding scene restored."

    def restore_failed_retry(self, campaign, corrections):
        with self.memory.lock:
            with self.memory.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                latest = db.execute("SELECT turn_id FROM campaign_corrections WHERE campaign=? AND id=?",
                                    (campaign,corrections[0])).fetchone()
                if not latest or db.execute("""
                    SELECT 1 FROM turns WHERE campaign=? AND id>? AND (player<>'' OR gm<>'') LIMIT 1
                """, (campaign,latest["turn_id"])).fetchone():
                    raise ValueError("A newer exchange has changed the campaign.")
                for correction in reversed(corrections):
                    restored, message = self.undo(db, campaign, correction)
                    if not restored:
                        raise ValueError(message)
                self.rebuild_scene(db, campaign)
            self.memory.last_route.pop(campaign, None)
            self.memory.export(campaign)

    def retired_passages(self, campaign):
        with self.memory.connect() as db:
            rows = db.execute("""
                SELECT c.retired_text,c.original,t.player,t.gm FROM campaign_corrections c
                JOIN turns t ON t.id=c.turn_id WHERE c.campaign=? AND c.undone IS NULL
            """, (campaign,)).fetchall()
        retired = []
        for row in rows:
            passage = row["retired_text"] or json.loads(row["original"])["gm"]
            words = re.findall(r"\w+", passage)
            if len(words) < 2:
                continue
            pattern = re.compile(r"(?<!\w)" + r"\W+".join(map(re.escape, words)) + r"(?!\w)", re.I)
            if not any(pattern.search(row[key]) for key in ("player", "gm")):
                retired.append(pattern)
        return retired

    def apply_command(self, campaign, text):
        command = re.fullmatch(r"\(\s*(delete|correct)\s+(.+?)\s*\|\s*(.+?)\s*\)", text, re.I | re.S)
        undo = re.fullmatch(r"\(\s*undo correction\s+#?(\d+)\s*\)", text, re.I)
        if not (command or undo):
            return None
        with self.memory.lock:
            with self.memory.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                db.create_function("circe_fold", 1, str.casefold, deterministic=True)
                if undo:
                    changed, message = self.undo(db, campaign, int(undo[1]))
                else:
                    changed, message = self.edit(db, campaign, command[1].casefold(), command[2].strip(), command[3].strip())
                if changed:
                    self.rebuild_scene(db, campaign)
            if changed:
                self.memory.last_route.pop(campaign, None)
                try:
                    self.memory.export(campaign)
                except OSError as error:
                    return message + f" SQLite was updated. Obsidian export is pending: {error}"
        return message

    def edit(self, db, campaign, verb, selector, detail):
        if not detail:
            return False, "Supply the replacement text or deletion reason."
        target = re.fullmatch(r"#(\d+)(?:\s+(.+))?", selector, re.S)
        turn_id, phrase = (int(target[1]), target[2] or "") if target else (None, selector)
        if turn_id is not None and not 0 < turn_id < 2**63:
            return False, "Use a valid saved turn ID."
        if not target and not phrase:
            return False, "Supply text to find or a saved turn ID such as #42."
        rows = db.execute("""
            SELECT * FROM turns WHERE campaign=? AND (? IS NULL OR id=?)
              AND (player<>'' OR gm<>'')
              AND (?='' OR instr(circe_fold(gm),circe_fold(?)) OR instr(circe_fold(player),circe_fold(?)))
            ORDER BY id DESC LIMIT 11
        """, (campaign, turn_id, turn_id, phrase, phrase, phrase)).fetchall()
        if not rows:
            return False, "No matching saved turn in this campaign."
        if len(rows) > 1:
            previews = []
            for row in rows[:10]:
                source = row["gm"] if phrase.casefold() in row["gm"].casefold() else row["player"]
                start = max(0, source.casefold().find(phrase.casefold()) - 25)
                previews.append(f"- #{row['id']}  {source[start:start + 125]}")
            return False, "Multiple saved turns match. Review these and prefix the text with the chosen #ID.\n" + "\n".join(previews)
        row = rows[0]
        player, gm = row["player"], row["gm"]
        if phrase:
            pattern = re.compile(re.escape(phrase), re.I)
            if len(pattern.findall(player)) + len(pattern.findall(gm)) != 1:
                return False, "The text occurs more than once in this turn. Use a longer excerpt."
            replacement = detail if verb == "correct" else ""
            player, gm = (pattern.sub(lambda _: replacement, source).strip() for source in (player, gm))
        elif verb == "correct":
            gm = detail
        else:
            player = gm = ""
        if (player, gm) == (row["player"], row["gm"]):
            return False, "The replacement leaves the saved turn as it was."

        snapshot = self.invalidate(db, campaign, row["id"], (player, gm))
        audit_id = db.execute("""
            INSERT INTO campaign_corrections(campaign,turn_id,reason,original,replacement,snapshot,retired_text)
            VALUES(?,?,?,?,?,?,?)
        """, (campaign, row["id"], detail if verb == "delete" else "GM transcript correction",
              json.dumps(dict(row)), json.dumps({"player":player,"gm":gm}), json.dumps(snapshot),
              phrase or row["gm"])).lastrowid
        event = "GM correction: " + detail[:600] if verb == "correct" else ""
        db.execute("UPDATE turns SET player=?,gm=?,event=?,private_hook='',processed=1 WHERE id=?", (player, gm, event, row["id"]))
        return True, f"Updated turn #{row['id']}. Correction #{audit_id} can be undone with (undo correction {audit_id})."

    def invalidate(self, db, campaign, turn_id, updated):
        snapshot = {"hidden": [], "aliases": []}
        for table, clause in DERIVED.items():
            arguments = (turn_id,) * clause.count("?")
            snapshot[table] = [dict(row) for row in db.execute(f"SELECT * FROM {table} WHERE {clause}", arguments)]
            db.execute(f"DELETE FROM {table} WHERE {clause}", arguments)
        for fact in snapshot["facts"]:
            previous = db.execute("""
                SELECT value,turn_id FROM memory_evidence
                WHERE campaign=? AND entity_id=? AND property=? AND accepted=1
                AND kind IN ('observed','correction')
                ORDER BY turn_id DESC,id DESC LIMIT 1
            """, (campaign, fact["entity_id"], fact["key"])).fetchone()
            if previous:
                db.execute("INSERT INTO facts(entity_id,key,value,turn_id,scope) VALUES(?,?,?,?,?)",
                           (fact["entity_id"], fact["key"], previous["value"], previous["turn_id"], fact["scope"]))
        old = db.execute("SELECT player,gm FROM turns WHERE id=?", (turn_id,)).fetchone()
        old_text, new_text = "\n".join(old).casefold(), "\n".join(updated).casefold()
        for alias in db.execute("""
            SELECT a.entity_id,a.alias FROM aliases a JOIN entities e ON e.id=a.entity_id WHERE e.campaign=?
        """, (campaign,)).fetchall():
            label = alias["alias"].casefold()
            if label and label in old_text and label not in new_text and not db.execute("""
                SELECT 1 FROM turns WHERE campaign=? AND id<>? AND instr(circe_fold(player||' '||gm),?) LIMIT 1
            """, (campaign, turn_id, label)).fetchone():
                snapshot["aliases"].append(dict(alias))
                db.execute("DELETE FROM aliases WHERE entity_id=? AND alias=?", tuple(alias))
        for entity in db.execute("""
            SELECT id,name FROM entities e WHERE campaign=? AND (first_encounter=? OR updated=?)
              AND NOT EXISTS(SELECT 1 FROM facts f WHERE f.entity_id=e.id)
              AND NOT EXISTS(SELECT 1 FROM memory_evidence m WHERE m.entity_id=e.id)
        """, (campaign, turn_id, turn_id)).fetchall():
            name = entity["name"].casefold()
            if name in new_text or db.execute("""
                SELECT 1 FROM turns WHERE campaign=? AND id<>? AND instr(circe_fold(gm),?) LIMIT 1
            """, (campaign, turn_id, name)).fetchone():
                continue
            if db.execute("INSERT OR IGNORE INTO hidden_entities(entity_id) VALUES(?)", (entity["id"],)).rowcount:
                snapshot["hidden"].append(entity["id"])
        return snapshot

    def undo(self, db, campaign, correction_id):
        if not 0 < correction_id < 2**63:
            return False, "Use a valid correction ID."
        audit = db.execute("""
            SELECT * FROM campaign_corrections a WHERE campaign=? AND id=? AND undone IS NULL
            AND NOT EXISTS(SELECT 1 FROM campaign_corrections newer WHERE newer.turn_id=a.turn_id
                           AND newer.id>a.id AND newer.undone IS NULL)
        """, (campaign, correction_id)).fetchone()
        if not audit:
            return False, "No matching active correction. Undo newer corrections to the same turn first."
        original, snapshot = json.loads(audit["original"]), json.loads(audit["snapshot"])
        turn_id = audit["turn_id"]
        db.execute("UPDATE turns SET player=?,gm=?,event=?,private_hook=?,processed=? WHERE id=?",
                   (*(original[k] for k in ("player", "gm", "event", "private_hook", "processed")), turn_id))
        for fact in snapshot["facts"]:
            db.execute("DELETE FROM facts WHERE entity_id=? AND key=? AND turn_id<?",
                       (fact["entity_id"], fact["key"], turn_id))
        for table in (*DERIVED, "aliases"):
            for row in snapshot[table]:
                columns = ",".join(row)
                placeholders = ",".join("?" for _ in row)
                db.execute(f"INSERT OR IGNORE INTO {table} ({columns}) VALUES ({placeholders})", tuple(row.values()))
        db.executemany("DELETE FROM hidden_entities WHERE entity_id=?", [(eid,) for eid in snapshot["hidden"]])
        db.execute("UPDATE campaign_corrections SET undone=CURRENT_TIMESTAMP WHERE id=?", (correction_id,))
        return True, f"Undid correction #{correction_id} on turn #{turn_id}."

    def rebuild_scene(self, db, campaign):
        for table in ("campaign_scene_turns", "campaign_scene_focus", "campaign_scene_actors"):
            db.execute(f"DELETE FROM {table} WHERE scene_id IN (SELECT id FROM campaign_scenes WHERE campaign=?)", (campaign,))
        db.execute("DELETE FROM campaign_open_events WHERE campaign=?", (campaign,))
        db.execute("DELETE FROM campaign_scenes WHERE campaign=?", (campaign,))
        rows = db.execute("""
            SELECT id,player,gm FROM turns WHERE campaign=? AND gm<>'' AND ltrim(player) NOT LIKE '(%' ORDER BY id
        """, (campaign,)).fetchall()
        for turn, player, gm in rows:
            self.memory.scenes.record(db, campaign, turn, player, gm)
