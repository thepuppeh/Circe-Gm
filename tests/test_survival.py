# SPDX-License-Identifier: AGPL-3.0-only
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"Python"))
from survival import public_survival, supply_answer
from action_interpretation import READ_ONLY, OPERATIONS, response_schema


class SurvivalTests(unittest.TestCase):
    def test_supply_projection_omits_private_and_unverified_values(self):
        clock={"date":"3 Abadius 4726","time":"06:25","period":"dawn","tick":3,"elapsed":3,
               "supplies":{"mode":"standard","totals":{"food":7,"water":1},"provisionDays":1,
                           "people":[{"name":"Iona","thirsty":True,"npc_id":"private"}],
                           "lastCheck":{"actor":"Iona","degree":3,"people":2,"skill":"survival","tick":4}}}
        context=public_survival(clock)
        self.assertNotIn("lastCheck",context)
        self.assertNotIn("npc_id",context["people"][0])
        self.assertIn("Iona is thirsty",supply_answer(context))
        clock["supplies"]["totals"]["water"]=-1
        self.assertEqual(public_survival(clock),{})

    def test_supply_report_is_read_only(self):
        schema=response_schema({"supplies":{"totals":{"food":2,"water":3}}})
        kinds=[kind for branch in schema["properties"]["steps"]["items"]["anyOf"]
               for kind in branch["properties"]["kind"]["enum"]]
        self.assertIn("supplies",kinds)
        self.assertIn("supplies",READ_ONLY)
        self.assertNotIn("supplies",OPERATIONS)
