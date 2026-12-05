import contextlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "Python"))
from creature_tactics import CHOICES, NUMBERS, prepare_tactics, verify_profile


def example():
    return {**dict.fromkeys(NUMBERS, "moderate"), **{key: values[0] for key, values in CHOICES.items()}}


class CreatureTacticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.calls = 0
        self.payload = {"campaign": "forest", "identity": "Actor.local", "name": "Bark Hunter",
                        "source": {"reference": "Actor.local", "text": "They hunt in small bands."}}

    @contextlib.contextmanager
    def connect(self):
        with contextlib.closing(sqlite3.connect(Path(self.temp.name) / "test.sqlite")) as db, db:
            yield db

    def sources(self, name, limit):
        return [{"book": "Neither skill nor quarry", "pdf_page": 17, "passage": "This page discusses fruit."}]

    def model(self, system, prompt, schema):
        self.calls += 1
        self.assertNotIn("This page discusses fruit", prompt)
        return json.dumps(example())

    def request(self, **changes):
        return prepare_tactics(self.connect, {**self.payload, **changes}, self.sources, self.model, "model")

    def test_inference_is_reused_per_campaign_and_keeps_citations_separate(self):
        first = self.request()
        self.assertEqual(self.request(), first)
        self.assertEqual(first["origin"], "inferred")
        self.assertEqual(first["sources"], [{"id": "F1", "kind": "actor notes", "reference": "Actor.local"}])
        self.assertNotIn("evidence", first["profile"])
        self.assertEqual(self.calls, 1)
        self.request(campaign="river")
        self.assertEqual(self.calls, 2)
        self.request(source={"reference": "Actor.local", "text": "They hunt in small bands. They are found in the hills."})
        self.assertEqual(self.calls, 3)

    def test_fallback_does_not_invent_sources_and_retries_invalid_schema_at_most_twice(self):
        self.assertEqual(self.request(source=None)["origin"], "fallback")
        self.assertEqual(self.calls, 0)
        def invalid(*_args):
            self.calls += 1
            result = example()
            result["evidence"] = [{"source": "unretrieved", "quote": "invented"}]
            return json.dumps(result)
        result = prepare_tactics(self.connect, self.payload, self.sources, invalid, "model")
        self.assertEqual(result["origin"], "fallback")
        self.assertEqual(self.calls, 2)

    def test_profile_cannot_assign_mechanics(self):
        with self.assertRaises(ValueError):
            verify_profile({**example(), "damageBonus": 6}, [])
