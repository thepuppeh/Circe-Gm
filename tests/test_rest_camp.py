# SPDX-License-Identifier: AGPL-3.0-only
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"Python"))
from action_interpretation import OPERATIONS, READ_ONLY, STATUS_REVIEW_PROMPT, interpret, response_schema
from rest_camp import camp_answer, public_camp


class RestCampTests(unittest.TestCase):
    def test_only_confirmed_public_camp_fields_reach_narration(self):
        clock={"date":"3 Abadius 4726","time":"06:25","period":"dawn","tick":3,"elapsed":3,
               "camp":{"status":"paused","kind":"Wilderness campsite","minutes":30,"plannedMinutes":480,
                       "watch":"Ada","unconfirmed":"hidden map point",
                       "participants":[{"name":"Ada","sleepMinutes":-2,"pending":"private"}]}}
        result=public_camp(clock)
        self.assertNotIn("unconfirmed",result)
        self.assertEqual(result["participants"],[{"name":"Ada","prepared":False}])
        self.assertIn("30 of 480",camp_answer(result))
        self.assertNotIn("recovered",camp_answer(result))

    def test_camp_routes_through_read_only_contract(self):
        branches=response_schema({"camp":{"status":"planned"}})["properties"]["steps"]["items"]["anyOf"]
        kinds=[kind for branch in branches for kind in branch["properties"]["kind"]["enum"]]
        self.assertIn("camp",kinds)
        self.assertIn("camp",READ_ONLY)
        self.assertNotIn("camp",OPERATIONS)

    def test_retrospective_recovery_query_uses_status_review_and_keeps_independent_read(self):
        model = Mock(side_effect=[
            '{"steps":[{"kind":"camp","clause":1},{"kind":"supplies","clause":1}]}',
            '{"invalid_steps":[2],"reason":"The question asks about the recorded recovery only."}',
        ])
        plan = interpret(model,"test","Did the last sleep count, or are we still waiting for the healing?",
                         {"camp":{"status":"resting"},"supplies":{"totals":{"water":1,"food":5}}})
        self.assertEqual([step["kind"] for step in plan["steps"]],["camp"])
        self.assertTrue(model.call_args_list[1].args[1].startswith(STATUS_REVIEW_PROMPT))
