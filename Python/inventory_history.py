# SPDX-License-Identifier: AGPL-3.0-only
"""Audit Foundry-confirmed inventory changes without maintaining a second inventory."""
import json
import re
from pf2e_currency import format_currency


TRADE = {"buy", "sell"}
TRANSFER = TRADE | {"loot", "gift", "drop"}
OPERATIONS = TRANSFER | {"equip", "unequip", "switch", "use", "ammo"}
UNVERIFIED_TRANSACTION = re.compile(
    r"\byou\s+(?:(?:have|successfully)\s+)?(?:buy|bought|purchase\w*|sell|sold|pay|paid|"
    r"loot\w*)\b|\b(?:added to|removed from) your inventory\b|"
    r"\byou\s+(?:(?:have|successfully)\s+)?(?:drink|drank|quaff\w*|consum\w*|swallow\w*|activat\w*|us(?:e|ed))\s+"
    r"[^.!?;]{0,80}\b(?:potion|elixir|antidote|mutagen|scroll|wand|consumable|ammunition)\b|"
    r"\b(?:deduct\w*|subtract\w*)\s+[^.!?]{0,40}\bfrom your (?:purse|balance|coins)\b", re.I)


def claims_unverified_transaction(narration):
    for clause in re.split(r"(?<=[.!?;])\s+|\n", narration):
        if clause.rstrip().endswith("?"):
            continue
        for match in UNVERIFIED_TRANSACTION.finditer(clause):
            if not re.search(r"\b(?:if|unless|when|before|once|after)\b", clause[:match.start()], re.I):
                return True
    return False


def receipt_text(receipt):
    kind, item = receipt["kind"], receipt["item"]
    source, target = receipt["source"], receipt["target"]
    amount = f'{receipt["quantity"]} × {item}'
    if kind in TRADE:
        price = format_currency(receipt["price_cp"])
        return (f"{target} bought {amount} from {source} for {price}." if kind == "buy" else
                f"{source} sold {amount} to {target} for {price}.")
    if kind in TRANSFER:
        return f'{amount} moved from {source} to {target}.'
    if kind == "switch":
        return f'{source} unequipped {receipt["replaced"]} and equipped {item}.'
    if kind in {"equip", "unequip"}:
        return f"{source} {kind}ped {item}."
    if kind == "ammo":
        return f'{source} spent {receipt["quantity"]} use(s) of {item} for {target}.'
    if hp := receipt.get("healing"):
        return (f'{source} consumed {amount}. PF2e rolled {hp["rolled"]} healing and restored '
                f'{hp["after"] - hp["before"]} HP. HP is now {hp["after"]}/{hp["max"]}.')
    return f"{source} consumed {amount}."


class InventoryHistory:
    def __init__(self, memory):
        self.memory = memory
        with memory.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS verified_inventory_transactions(
                    campaign TEXT NOT NULL, transaction_id TEXT NOT NULL, actor_uuid TEXT NOT NULL,
                    receipt TEXT NOT NULL, turn_id INTEGER NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (campaign, transaction_id));
                CREATE TABLE IF NOT EXISTS inventory_transaction_claims(
                    campaign TEXT PRIMARY KEY, transaction_id TEXT NOT NULL, actor_uuid TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS retired_inventory_transactions(
                    campaign TEXT NOT NULL, transaction_id TEXT NOT NULL, actor_uuid TEXT NOT NULL,
                    PRIMARY KEY (campaign, transaction_id));
                CREATE UNIQUE INDEX IF NOT EXISTS inventory_healing_roll_once ON verified_inventory_transactions(
                    campaign, json_extract(receipt,'$.healing.message_id'))
                    WHERE json_type(receipt,'$.healing')='object';
            """)

    @staticmethod
    def key(payload):
        campaign = str(payload.get("campaign") or "default")[:120]
        ident, actor = (payload.get(key) for key in ("transaction_id", "actor_uuid"))
        if (not isinstance(ident, str) or not re.fullmatch(r"[A-Za-z0-9-]{16,64}", ident)
                or not isinstance(actor, str) or not 1 <= len(actor) <= 150):
            raise ValueError("Invalid Foundry inventory transaction ID.")
        return campaign, ident, actor

    def begin(self, payload):
        campaign, ident, actor = self.key(payload)
        with self.memory.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT 1 FROM verified_inventory_transactions WHERE campaign=? AND transaction_id=?",
                               (campaign, ident)).fetchone()
            if prior:
                return {"error":"This transaction ID is already complete."}
            retired = db.execute("SELECT 1 FROM retired_inventory_transactions WHERE campaign=? AND transaction_id=?",
                                 (campaign, ident)).fetchone()
            if retired:
                return {"error":"This transaction ID was closed after review."}
            claim = db.execute("SELECT transaction_id FROM inventory_transaction_claims WHERE campaign=?", (campaign,)).fetchone()
            if claim:
                return {"error":f"An earlier transaction is open. Check Foundry and use (inventory-resolve {claim['transaction_id']}) if interrupted."}
            db.execute("INSERT INTO inventory_transaction_claims VALUES(?,?,?)", (campaign, ident, actor))
        return {"claimed":True}

    def status(self, payload):
        campaign, _, actor = self.key({**payload, "transaction_id":"inventory-status"})
        with self.memory.connect() as db:
            row = db.execute("SELECT transaction_id FROM inventory_transaction_claims WHERE campaign=? AND actor_uuid=?",
                             (campaign, actor)).fetchone()
        return {"open_id":row["transaction_id"] if row else None}

    def close(self, payload):
        key = self.key(payload)
        with self.memory.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            for table in ("inventory_transaction_claims", "verified_inventory_transactions",
                          "retired_inventory_transactions"):
                row = db.execute(f"SELECT actor_uuid FROM {table} WHERE campaign=? AND transaction_id=?", key[:2]).fetchone()
                if row and row["actor_uuid"] != key[2]:
                    return {"closed":False}
            db.execute("INSERT OR IGNORE INTO retired_inventory_transactions VALUES(?,?,?)", key)
            db.execute("DELETE FROM inventory_transaction_claims WHERE campaign=? AND transaction_id=? AND actor_uuid=?", key)
        return {"closed":True}

    def record(self, payload):
        campaign, ident, actor = self.key(payload)
        raw = payload.get("receipt")
        if not isinstance(raw, dict) or not isinstance(raw.get("kind"), str) or raw["kind"] not in OPERATIONS:
            raise ValueError("Invalid Foundry inventory receipt.")
        receipt = {"kind":raw["kind"]}
        for field in ("item", "source", "target", "replaced"):
            value = raw.get(field)
            if not isinstance(value, str) or len(value) > 160 or (field in {"item", "source"} and not value.strip()):
                raise ValueError("Invalid Foundry item or actor name.")
            receipt[field] = " ".join(value.split())
        quantity, price = raw.get("quantity"), raw.get("price_cp")
        if (type(quantity) is not int or not 1 <= quantity <= 9999 or type(price) is not int
                or not 0 <= price <= 10**12 or (price > 0) != (receipt["kind"] in TRADE)
                or (receipt["kind"] in TRANSFER | {"ammo"} and not receipt["target"])
                or (receipt["kind"] == "switch" and not receipt["replaced"])):
            raise ValueError("Invalid Foundry inventory quantity or price.")
        receipt.update(quantity=quantity, price_cp=price)
        if "healing" in raw:
            healing = raw["healing"]
            if (receipt["kind"] != "use" or not isinstance(healing, dict)
                    or any(type(healing.get(key)) is not int for key in ("rolled", "before", "after", "max"))
                    or not 0 <= healing["before"] <= healing["after"] <= healing["max"] <= 10**6
                    or not 1 <= healing["rolled"] <= 10**6 or healing["max"] < 1
                    or not isinstance(healing.get("message_id"), str)
                    or not re.fullmatch(r"[A-Za-z0-9]{16}", healing["message_id"])):
                raise ValueError("Invalid Foundry healing verification.")
            receipt["healing"] = {key:healing[key] for key in ("rolled", "before", "after", "max", "message_id")}
        encoded = json.dumps(receipt, sort_keys=True, ensure_ascii=False)
        summary = receipt_text(receipt)
        with self.memory.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("""
                SELECT actor_uuid,receipt FROM verified_inventory_transactions WHERE campaign=? AND transaction_id=?
            """, (campaign, ident)).fetchone()
            if old:
                if (old["actor_uuid"], old["receipt"]) != (actor, encoded):
                    raise ValueError("This transaction ID already belongs to a different receipt.")
            else:
                claim = db.execute("SELECT 1 FROM inventory_transaction_claims WHERE campaign=? AND transaction_id=? AND actor_uuid=?",
                                   (campaign, ident, actor)).fetchone()
                if not claim:
                    raise ValueError("No matching Foundry inventory transaction was claimed.")
                if receipt.get("healing") and db.execute("""
                    SELECT 1 FROM verified_inventory_transactions WHERE campaign=?
                    AND json_type(receipt,'$.healing')='object' AND json_extract(receipt,'$.healing.message_id')=?
                """, (campaign, receipt["healing"]["message_id"])).fetchone():
                    raise ValueError("That native healing roll is already recorded.")
                turn_id = self.memory.store_turn(db, campaign, f'Inventory action: {receipt["kind"]} {receipt["item"]}.', summary)
                db.execute("UPDATE turns SET processed=1,event=? WHERE id=?", ("Verified Foundry transaction: " + summary, turn_id))
                db.execute("INSERT INTO verified_inventory_transactions(campaign,transaction_id,actor_uuid,receipt,turn_id) VALUES(?,?,?,?,?)",
                           (campaign, ident, actor, encoded, turn_id))
                db.execute("DELETE FROM inventory_transaction_claims WHERE campaign=? AND transaction_id=? AND actor_uuid=?",
                           (campaign, ident, actor))
        if not old:
            if self.memory.event_search.lance:
                self.memory.event_search.lance.refresh_if_active(campaign)
            self.memory.worker.submit(self.memory.export, campaign)
        return {"recorded":True, "duplicate":bool(old), "text":summary}
