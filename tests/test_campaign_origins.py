# SPDX-License-Identifier: AGPL-3.0-only
from campaign_origins import ORIGINS, ORIGIN_LOCATIONS, approve, preview
from test_retrieval import MemoryFixture


class CampaignOriginTests(MemoryFixture):
    def choices(self, **fields):
        return {"template":"governor","seed":"abcd0123456789ef","settlement":"Copper Ford",
                "region":"West Reach","starting_date":"4726-04-04 10:00","tone":"balanced",
                "difficulty":"standard","hooks":True,**fields}

    def test_preview_random_custom_and_approval_preserve_private_hooks(self):
        data = self.choices()
        draft = preview(data)
        self.assertEqual(preview(data),draft)
        self.assertEqual(len(ORIGINS)-1,10)
        self.assertNotEqual(preview(self.choices(template="random"))["template"],"custom")
        self.assertIn("A sealed letter.",preview(self.choices(template="custom",opening="A sealed letter."))["opening"])
        self.assertNotIn(draft["hook"],draft["opening"])
        self.assertIsNone(self.memory.scenes.snapshot("origin-test"))
        approved = approve(self.memory,"origin-test",{**data,"fingerprint":draft["fingerprint"]})
        place = self.memory.scenes.snapshot("origin-test")["place"]
        self.assertEqual((place["region"], place["settlement"]), ORIGIN_LOCATIONS["governor"])
        self.assertEqual(len(self.memory.entities("origin-test")),1)
        self.assertFalse(approved["already_saved"])
        self.assertTrue(approve(self.memory,"origin-test",{**data,"fingerprint":draft["fingerprint"]})["already_saved"])
        with self.memory.connect() as db:
            row = db.execute("SELECT gm,private_hook FROM turns WHERE id=?",(approved["turn"],)).fetchone()
        self.assertNotIn(draft["hook"],row["gm"])
        self.assertIn(draft["hook"],row["private_hook"])

    def test_presets_and_random_need_no_location_and_ignore_overrides(self):
        self.assertEqual(set(ORIGIN_LOCATIONS), set(ORIGINS) - {"custom"})
        for template in (*ORIGIN_LOCATIONS, "random"):
            with self.subTest(template=template):
                choices = {"template":template, "seed":"abcd0123456789ef"}
                draft = preview(choices)
                region, settlement = ORIGIN_LOCATIONS[draft["template"]]
                self.assertEqual((draft["region"], draft["settlement"]), (region, settlement))
                self.assertIn(f"{settlement}, {region}", draft["opening"])
                self.assertEqual(preview({**choices,"region":"West Reach","settlement":"Copper Ford"}), draft)

    def test_custom_opening_requires_a_settlement_and_saves_chosen_location(self):
        custom = self.choices(template="custom", opening="A sealed letter.")
        with self.assertRaisesRegex(ValueError, "valid settlement"):
            preview({**custom, "settlement":""})
        without_region = preview({**custom, "region":""})
        self.assertIn("begins in Copper Ford.", without_region["opening"])
        draft = preview(custom)
        approve(self.memory, "custom-test", {**custom, "fingerprint":draft["fingerprint"]})
        place = self.memory.scenes.snapshot("custom-test")["place"]
        self.assertEqual((place["region"], place["settlement"]), ("West Reach", "Copper Ford"))

    def test_existing_campaign_and_changed_preview_are_rejected(self):
        self.memory.scenes.set_settlement("already-started","Clover Harbour")
        data = self.choices(template="custom",opening="A sealed letter.")
        draft = preview(data)
        with self.assertRaisesRegex(ValueError,"already has"):
            approve(self.memory,"already-started",{**data,"fingerprint":draft["fingerprint"]})
        with self.assertRaisesRegex(ValueError,"Preview the current choices"):
            approve(self.memory,"fresh",{**data,"settlement":"Somewhere else","fingerprint":draft["fingerprint"]})
        self.assertIsNone(self.memory.scenes.snapshot("fresh"))
