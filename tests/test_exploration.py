# SPDX-License-Identifier: AGPL-3.0-only
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"Python"))
from exploration import public_exploration, recall_discoveries, sync_discoveries
from action_interpretation import OPERATIONS, READ_ONLY, response_schema


class ExplorationTests(unittest.TestCase):
    def test_only_public_projection_reaches_ai(self):
        context=public_exploration({
            "site":"Quays", "actors":[{"name":"Ada","activity":"Scout","secret":12},{"name":"Ben","activity":[]}],
            "discoveries":[{"private":"not a verified snapshot"}],
            "encounter":{"kind":"patrol","title":"The watch","participants":["Corin"],"source":"secret"},
        })
        self.assertEqual(context,{"site":"Quays","activities":[{"name":"Ada","activity":"Scout"}],
                                  "encounter":{"kind":"patrol","title":"The watch","participants":["Corin"]}})
        self.assertEqual(public_exploration({"encounter":{"kind":{},"title":"Malformed"}}),{})

    def test_mirror_is_scoped_idempotent_and_validates_before_replacing(self):
        row=dict(id="find-1",site="Quays",siteId="port",title="Carved key",evidence="Star mark",tick=12345)
        with sqlite3.connect(":memory:") as db:
            sync_discoveries(db,"first",[row])
            sync_discoveries(db,"first",[row])
            self.assertEqual(len(recall_discoveries(db,"first",{},"Look for the carved key")),1)
            self.assertEqual(recall_discoveries(db,"second",{"site":"Quays"},"carved key"),[])
            self.assertEqual(recall_discoveries(db,"first",{"site":"Market"},"search"),[])
            with self.assertRaises(ValueError):
                sync_discoveries(db,"first",[{**row,"dc":17}])
            self.assertEqual(len(recall_discoveries(db,"first",{"site":"Quays"},"")),1)
            sync_discoveries(db,"first",[])
            self.assertEqual(recall_discoveries(db,"first",{"site":"Quays"},"carved key"),[])

    def test_confirmed_exploration_read_is_independent_of_mechanical_operations(self):
        branches=response_schema({"exploration":{"site":"Quays"}})["properties"]["steps"]["items"]["anyOf"]
        kinds=[kind for branch in branches for kind in branch["properties"]["kind"]["enum"]]
        self.assertIn("exploration",kinds)
        self.assertIn("exploration",READ_ONLY)
        self.assertNotIn("exploration",OPERATIONS)
