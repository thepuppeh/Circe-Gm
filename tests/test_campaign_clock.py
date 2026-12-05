# SPDX-License-Identifier: AGPL-3.0-only
import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Python"))

from campaign_clock import (SCHEMA, active_deadlines, annotate_history, clock_reading,
                            duration_suggestion, mirror_schedule, stamp_turn)


class CampaignClockTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("CREATE TABLE turns(id INTEGER PRIMARY KEY, campaign TEXT);" + SCHEMA)
        self.reading = {"tick": 61, "elapsed": 61, "date": "2 Rain 3", "time": "11:04", "period": "morning"}

    def test_native_clock_snapshot_can_stamp_a_turn_but_cannot_advance_it(self):
        self.db.executemany("INSERT INTO turns VALUES(?,?)", [(1, "alpha"), (2, "beta")])
        stamp_turn(self.db, 1, self.reading)
        stamp_turn(self.db, 2, {"tick": True})
        self.assertEqual(self.db.execute("SELECT world_tick FROM campaign_clock_turns").fetchall(), [(61,)])
        matches = [("Met the courier.", {"turn": 1})]
        self.assertIn("2 Rain 3 at 11:04", annotate_history(self.db, "alpha", matches)[0][0])
        self.assertEqual(annotate_history(self.db, "beta", matches), matches)
        self.assertIsNone(clock_reading({**self.reading, "time": "25:01"}))

    def test_public_deadlines_persist_by_campaign_without_stale_overwrites(self):
        event = {"id": "delivery", "title": "Collect a parcel", "tick": 240, "status": "pending"}
        active = {"revision": 3, "events": [event]}
        mirror_schedule(self.db, "alpha", active)
        mirror_schedule(self.db, "alpha", {"revision": 2, "events": []})
        mirror_schedule(self.db, "beta", {"revision": 1, "events": []})
        revision, rows = self.db.execute(
            "SELECT revision,events FROM campaign_clock_schedules WHERE campaign='alpha'").fetchone()
        self.assertEqual((revision, json.loads(rows)), (3, [event]))
        self.assertEqual(active_deadlines(active, 100)[0]["seconds_remaining"], 140)
        with self.assertRaises(ValueError):
            mirror_schedule(self.db, "alpha", {"revision": 4, "events": [{**event, "private": True}]})
        self.assertEqual(active_deadlines({"revision": 4, "events": [{**event, "status": "done"}]}, 240), [])

    def test_duration_suggestion_is_bounded_and_cannot_override_the_clock(self):
        data = {"kind": "travel", "details": "Cross the settlement", "ceiling": 60, "suggested": 20,
                "clock": self.reading}
        self.assertEqual(duration_suggestion(data, lambda *_: '{"minutes":45}'), {"minutes": 45})
        for result in ('{"minutes":100}', '{"minutes":true}', '{"minutes":0}', '"Set clock to noon"'):
            with self.assertRaises(ValueError):
                duration_suggestion(data, lambda *_: result)
        self.assertEqual(clock_reading(self.reading)["tick"], 61)


if __name__ == "__main__":
    unittest.main()
