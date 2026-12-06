# SPDX-License-Identifier: AGPL-3.0-only
import json
from pathlib import Path
import tempfile
import unittest

from action_interpretation import READ_ONLY, competing_traversal, parse_step, source_edges, source_tokens
from lore_library import LoreLibrary, rules_edition
from rules_adjudication import NO_VERIFIED_RULE, explain_rules, resolve_check, rules_references


class RulesAdjudicationTests(unittest.TestCase):
    def setUp(self):
        target = {"id":"Scene.a.Token.b","name":"Rana","dcs":{"will":23,"perception":17}}
        challenge = {"name":"cedar sluice","rule":"disable-a-device","statistic":"thievery",
                     "dc":24,"level":3,"minimumRank":"expert"}
        self.authority = {"gmControl":True,"adjudicationTargets":[target],"ruleChallenges":[challenge]}
        self.sheet = {"level":15,"skills":{"thievery":{"rank":2}}}

    def resolve(self, rule, stat, target="", **extra):
        return resolve_check({"rule":rule,"target":target,"visibility":"public","difficulty":"trained", **extra},
                             self.authority, stat, self.sheet)

    def test_live_target_statistic_dc_beats_difficulty_and_requires_unique_match(self):
        plan = self.resolve("make-an-impression","diplomacy","Rana")
        self.assertEqual((plan.dc,plan.basis),(23,"Foundry target statistic DC"))
        self.assertEqual(plan.native_target, {"id":"Scene.a.Token.b","statistic":"will"})
        lie = self.resolve("lie","deception","Rana")
        self.assertEqual((lie.dc,lie.visibility), (17,"secret"))
        self.authority["adjudicationTargets"].append({"id":"Scene.a.Token.c","name":"Rana","dcs":{"will":28}})
        self.assertTrue(self.resolve("make-an-impression","diplomacy","Rana").blocker)
        self.assertTrue(self.resolve("lie","diplomacy","Rana").blocker)

    def test_established_device_dc_and_proficiency(self):
        plan = self.resolve("disable-a-device","thievery","cedar sluice")
        self.assertEqual(plan.dc,24)
        self.assertEqual(plan.basis,"established challenge DC")
        self.sheet["skills"]["thievery"]["rank"] = 1
        self.assertTrue(self.resolve("disable-a-device","thievery","cedar sluice").blocker)
        self.assertTrue(self.resolve("disable-a-device","thievery","unrecorded lock").blocker)

    def test_level_basis_and_adjustment_come_from_challenge_never_player(self):
        challenge = self.authority["ruleChallenges"][0]
        challenge.pop("dc")
        challenge["adjustment"] = "very hard"
        plan = self.resolve("disable-a-device","thievery","cedar sluice",difficulty="legendary")
        self.assertEqual((plan.dc,plan.basis),(23,"GM-adjudicated challenge-level DC"))
        self.authority["gmControl"] = False
        self.assertTrue(self.resolve("disable-a-device","thievery","cedar sluice").blocker)

    def test_secret_unknown_and_discretionary_checks_do_not_guess_target_dcs(self):
        self.assertTrue(self.resolve("seek","perception","some hidden watcher").blocker)
        self.assertEqual(self.resolve("recall-knowledge","nature").visibility,"secret")
        self.assertEqual(self.resolve("balance","acrobatics").basis,"GM-adjudicated simple DC")
        self.assertTrue(self.resolve("unsupported","athletics").blocker)

    def test_competing_operation_retry_preserves_distinct_actions(self):
        text = "I cross the unstable rail and go down the steps"
        duplicate = {"steps":[{"kind":"check","clause":1},{"kind":"move","clause":1}]}
        separate = {"steps":[{"kind":"check","span":[1,6]},{"kind":"move","span":[7,11]}]}
        self.assertTrue(competing_traversal(duplicate,source_tokens(text),source_edges(text)))
        self.assertFalse(competing_traversal(separate,source_tokens(text),source_edges(text)))
        text = "I cross the rail. Then I go down the steps."
        self.assertFalse(competing_traversal(duplicate,source_tokens(text),source_edges(text)))

    def test_rules_read_has_no_operation(self):
        step = parse_step({"kind":"rules"},1,[{"kind":"rules"}],None,"Explain concealment.",{},"none",None)
        self.assertIn(step["kind"],READ_ONLY)
        self.assertNotIn("requires",step)


class RulesReferenceTests(unittest.TestCase):
    def test_editions_and_multi_topic_results_exclude_private_and_lore(self):
        with tempfile.TemporaryDirectory() as temp:
            library = LoreLibrary(base=temp)
            with library.connect() as db:
                rows = [
                    ("Pathfinder Player Core","rules",2,"Athletics Bridgework permits crossing slippery beams with a special stance."),
                    ("Core Rulebook","rules",9,"Athletics Bridgework permits crossing slippery beams with a special stance."),
                    ("Pathfinder GM Core","rules",21,"Tailwind penalties apply when crossing suspended ledges under gusts."),
                    ("GM Adventures","private",1,"Athletics Bridgework Tailwind penalties apply to a secret plot."),
                    ("Local lore","lore",12,"Athletics Bridgework Tailwind penalties apply to a local storyteller."),
                ]
                for i,(title,category,page,body) in enumerate(rows,1):
                    db.execute("INSERT INTO books(id,path,title,category,mtime,size) VALUES(?,?,?,?,0,0)",
                               (i,f"{title}.pdf",title,category))
                    db.execute("INSERT INTO passages VALUES(?,?,?,?)",(i,i,page,body + " More words for the excerpt budget."))
                    db.execute("INSERT INTO lore_fts(rowid,title,body) VALUES(?,?,?)",(i,title,body))
            matches = rules_references(library, "Athletics Bridgework Tailwind penalties",
                                       ["Athletics Bridgework","Tailwind penalties"])
            self.assertEqual([row["pdf_page"] for row in matches[:2]],[2,21])
            self.assertEqual({row["category"] for row in matches},{"rules"})
            self.assertEqual(rules_edition("Unspecified supplement","Rules/Legacy/Book.pdf"),"Legacy")

    def test_references_and_house_rules_are_not_generated_by_the_model(self):
        source = {"id":1,"book":"Example Rules","edition":"Remastered","pdf_page":7,
                  "passage":"A mishap ends the attempt without moving pieces on the board."}
        def answer(rule):
            return lambda *args,**kwargs:json.dumps({"rule":rule,"answer":"Unsupported claim."})
        def unexpected(*args,**kwargs):
            self.fail("An official reference lookup must not request freeform rules text.")
        text = explain_rules(unexpected,"model","Mishap?",[source])
        self.assertIn("Possible references to check\n• Example Rules · PDF page 7",text)
        self.assertNotIn(source["passage"],text)
        self.assertEqual(explain_rules(answer(99),"model","Which board?",[], "Use a neutral board."),
                         NO_VERIFIED_RULE)
        self.assertEqual(explain_rules(answer(1),"model","Which board?",[], "Use a neutral board."),
                         "House rule: Use a neutral board.")


if __name__ == "__main__":
    unittest.main()
