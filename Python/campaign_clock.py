# SPDX-License-Identifier: AGPL-3.0-only
"""Foundry clock snapshots and public deadline history. This module cannot advance time."""
import json
import re

TIME = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]\Z")
PERIOD = {"night", "dawn", "morning", "afternoon", "dusk", "evening"}
STATES = {"pending", "due", "done", "skipped"}
ACTIVITIES = {"conversation", "exploration", "wait", "travel", "downtime"}
ID = re.compile(r"[A-Za-z0-9_-]{1,120}\Z")
SCHEMA = """
CREATE TABLE IF NOT EXISTS campaign_clock_turns(
    turn_id INTEGER PRIMARY KEY REFERENCES turns(id) ON DELETE CASCADE,
    world_tick INTEGER NOT NULL, stamp TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS campaign_clock_schedules(
    campaign TEXT PRIMARY KEY, revision INTEGER NOT NULL, events TEXT NOT NULL);
"""


def tick(value):
    return type(value) is int and abs(value) <= 9_000_000_000_000_000


def clock_reading(value):
    if not isinstance(value, dict) or not tick(value.get("tick")) or not tick(value.get("elapsed")):
        return None
    date, time, period = (value.get(key) for key in ("date", "time", "period"))
    if (not isinstance(date, str) or not 1 <= len(date) <= 120 or any(ord(char) < 32 for char in date)
            or not isinstance(time, str) or not TIME.fullmatch(time)
            or not isinstance(period, str) or period not in PERIOD):
        return None
    return {"tick": value["tick"], "elapsed": value["elapsed"], "date": date, "time": time, "period": period}


def schedule_snapshot(value):
    if not isinstance(value, dict) or not tick(value.get("revision")) or value["revision"] < 0:
        raise ValueError("Invalid calendar revision.")
    rows = value.get("events")
    if not isinstance(rows, list) or len(rows) > 150:
        raise ValueError("Invalid public event list.")
    events = {}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"id", "title", "tick", "status"}:
            raise ValueError("Only public calendar fields can be mirrored.")
        identifier, title, status = row["id"], row["title"], row["status"]
        if (not isinstance(identifier, str) or not ID.fullmatch(identifier) or identifier in events
                or not isinstance(title, str) or not 1 <= len(title) <= 120 or not tick(row["tick"])
                or not isinstance(status, str) or status not in STATES):
            raise ValueError("Invalid public event.")
        events[identifier] = row
    return value["revision"], list(events.values())


def mirror_schedule(db, campaign, value):
    if not isinstance(campaign, str) or not ID.fullmatch(campaign):
        raise ValueError("Invalid calendar campaign.")
    revision, events = schedule_snapshot(value)
    db.execute("""
        INSERT INTO campaign_clock_schedules(campaign,revision,events) VALUES(?,?,?)
        ON CONFLICT(campaign) DO UPDATE SET revision=excluded.revision,events=excluded.events
        WHERE excluded.revision>campaign_clock_schedules.revision
    """, (campaign, revision, json.dumps(events, ensure_ascii=False)))


def active_deadlines(value, current=None):
    try:
        _, events = schedule_snapshot(value)
    except ValueError:
        return []
    active = [event for event in events if event["status"] in {"pending", "due"}]
    return [
        {"title": event["title"], "status": event["status"],
         **({"seconds_remaining": max(0, event["tick"] - current)} if tick(current) else {})}
        for event in sorted(active, key=lambda event: event["tick"])[:8]
    ]


def stamp_turn(db, turn_id, value):
    reading = clock_reading(value)
    if reading:
        db.execute("INSERT INTO campaign_clock_turns VALUES(?,?,?)",
                   (turn_id, reading["tick"], json.dumps(reading, ensure_ascii=False)))


def annotate_history(db, campaign, historical):
    ids = {score.get("turn") for _, score in historical if type(score.get("turn")) is int}
    if not ids:
        return historical
    records = db.execute(
        f"""SELECT s.turn_id,s.stamp FROM campaign_clock_turns s JOIN turns t ON t.id=s.turn_id
            WHERE t.campaign=? AND s.turn_id IN ({','.join('?' for _ in ids)})""", (campaign, *ids))
    stamps = {turn_id: json.loads(stamp) for turn_id, stamp in records}
    def labelled(event, score):
        reading = stamps.get(score.get("turn"))
        return f"{event} (Recorded on {reading['date']} at {reading['time']}.)" if reading else event

    return [(labelled(event, score), score) for event, score in historical]


def duration_suggestion(data, ask):
    kind, details, maximum, default = (data.get(key) for key in ("kind", "details", "ceiling", "suggested"))
    if (not isinstance(kind, str) or kind not in ACTIVITIES or not isinstance(details, str) or not 1 <= len(details) <= 500
            or type(maximum) is not int or type(default) is not int or not 1 <= default <= maximum <= 10080):
        raise ValueError("Invalid activity or duration limits.")
    schema = {"type": "object", "properties": {"minutes": {"type": "integer", "minimum": 1, "maximum": maximum}},
              "required": ["minutes"], "additionalProperties": False}
    result = json.loads(ask(json.dumps({"activity": kind, "description": details, "default": default,
                                       "clock": clock_reading(data.get("clock"))}, ensure_ascii=False), schema))
    minutes = result.get("minutes") if isinstance(result, dict) else None
    if type(minutes) is not int or not 1 <= minutes <= maximum:
        raise ValueError("The estimated duration is outside the configured limit.")
    return {"minutes": minutes}
