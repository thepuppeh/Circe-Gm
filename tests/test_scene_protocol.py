# SPDX-License-Identifier: AGPL-3.0-only
import json
import sys
import threading
from urllib.request import Request, urlopen
from unittest.mock import Mock, patch

from test_retrieval import MemoryFixture
import circe_bridge
from scene_protocol import named_introduction, validate_scene


class IntroductionTests(MemoryFixture):
    def test_new_identity_keeps_evidenced_facts_and_portrait_subject_through_alias(self):
        gm = ('The grizzled innkeeper sets a kettle down. '
              '"Name\'s Alar Vale, welcome! Call me Copper."')
        with self.memory.connect() as db:
            turn = self.memory.store_turn(db, "alpha", "I request a room.", gm, scene_metadata={})
        fact = {"key": "appearance", "value": "grizzled",
                "evidence": "The grizzled innkeeper sets a kettle down."}
        self.memory.index(turn, Mock(return_value={
            "entities": [{"name": "The grizzled innkeeper", "category": "npc", "facts": [fact]}],
            "event": "", "private_hook": "",
        }))
        candidates = self.memory.portrait_candidates("alpha", turn)
        self.assertEqual(len(candidates), 1)
        entity = candidates[0]
        self.assertEqual(entity["name"], "Alar Vale")
        self.assertEqual(entity["facts"]["appearance"], "grizzled")
        self.assertEqual(self.memory.scenes.snapshot("alpha")["conversation"], ["Alar Vale"])
        with self.memory.connect() as db:
            alias = self.memory.find_entity(db, "alpha", "npc", "Copper", include_alias=True)
            self.assertEqual(alias["id"], entity["id"])
            later = self.memory.store_turn(db, "alpha", "Copper shows me my room.",
                'You step onto the balcony. "Here is your room," Alar Vale says.',
                scene_metadata=proposal("arrival", "the balcony", "You step onto the balcony."))
        self.memory.index(later, Mock(return_value={"entities": [], "event": "", "private_hook": ""}))
        self.assertEqual(self.memory.portrait_candidates("alpha", later), [])
        self.assertEqual(self.memory.scenes.snapshot("alpha")["actors"], ["Alar Vale"])

    def test_varied_introductions_and_ambiguous_evidence(self):
        examples = [
            ('The innkeeper sets down his rag. "Name\'s Torren, welcome to the inn!"', "Torren"),
            ('The watchman salutes. "My name is Captain Varro." ', None),
            ('The sailor grins. "I\'m Captain Varro, friend."', "Varro"),
            ('The healer nods at you. “I am Doctor Selene Vale.”', "Selene Vale"),
            ('The smith turns to you. “I go by Flint.”', "Flint"),
            ('The guide smiles at you. "Call me Linn."', "Linn"),
            ('The rider leans toward you. "You can call me Ash."', "Ash"),
            ('The trader looks at you. "Name\'s Miro D\'Angelo."', "Miro D'Angelo"),
            ('The librarian nods at you. “My name is Lady Oona Reed.”', "Oona Reed"),
            ('The scout steps toward you. "I am Sir Rowan."', "Rowan"),
            ('The fisher smiles. "Welcome, traveler! Name\'s Nell."', "Nell"),
            ('A cook offers you bread. "I\'m Saffron."', "Saffron"),
            ('“My name is Oren,” he says to you.', "Oren"),
            ('"Name\'s Briar, friend," she answers.', "Briar"),
            ('"Call me Moss, traveler," they reply.', "Moss"),
            ('"My name is Falka," the archivist replies to you.', "Falka"),
            ('"Name\'s Brea Ironfist," she continues, extending a hand to you.', "Brea Ironfist"),
            ('"Here is your cloak," Myra answers.', "Myra"),
            ('Juno greets you with a bow.', "Juno"),
            ('Commander Asha Venn approaches you with a ledger.', "Asha Venn"),
            ('Orin Vale speaks to the party about the route.', "Orin Vale"),
            ('The host introduces Elowen to you before taking a seat.', "Elowen"),
            ('The steward introduces Dame Tess Ward to the party.', "Tess Ward"),
            ('"This is Roan," says your guide. Roan greets you.', "Roan"),
            ('The merchant nods at you. "My name is Tessa Renn. Call me Tess."', "Tessa Renn"),
            ('The huntsman grins at you. "I am Ulf. I go by Wolf."', "Ulf"),
            ('The potter smiles at you. "My name is Iona-Lou."', "Iona-Lou"),
            ('You see Mara milling about near the bar.', None),
            ('The host explains that Leif lives across town.', None),
            ('"This is Vela," he says about a portrait.', None),
            ('You remember someone saying, "My name is Soren."', None),
            ('If she were here, the guide might say, "My name is Cora."', None),
            ('The rumour is that Bram greets travelers at the gate.', None),
            ('"I am Daro," you say to the guard.', None),
            ('The smith nods at you. "I am Sten." The courier smiles at you. "Name\'s Ivo."', None),
            ('The smith smiles at you. "Name\'s Kim." The scout nods at you. "Name\'s Kim."', None),
            ('A sign over the well reads "My name is Puck."', None),
            ('"I am ready," she says to you.', None),
            ('The guard turns to you. "Her name is Bela."', None),
        ]
        for gm, expected in examples:
            with self.subTest(gm=gm):
                result = named_introduction("I wait at the counter.", gm)
                self.assertEqual(result.name if result else None, expected)
                if result:
                    self.assertIn(result.evidence, gm)
        alias = named_introduction("I wait.", 'The merchant nods at you. "My name is Tessa Renn. Call me Tess."')
        self.assertIn("Tess", alias.aliases)


def proposal(kind="none", destination="", evidence="", *, conversation="keep", speaker="", contact=""):
    return {"movement": kind, "destination": destination, "movement_evidence": evidence,
            "conversation": conversation, "speaker": speaker, "conversation_evidence": contact}


class SceneHTTPTests(MemoryFixture):
    def test_nested_location_names_survive_projection_and_restart(self):
        labels = [
            "Dunmar",
            "the Bell District of Dunmar",
            "Copper Street in the Bell District of Dunmar",
            "the Lantern and Oak Inn on Copper Street in Dunmar",
            "the second floor of the Lantern and Oak Inn",
            "the Lantern Room, on the second floor of the Lantern and Oak Inn",
        ]
        for label in labels:
            with self.subTest(label=label), self.memory.connect() as db:
                self.memory.store_turn(db, "alpha", "I go on.", f"You enter {label}.", scene_metadata={})
                self.assertEqual(self.memory.scenes.active(db, "alpha")["location"], label)
        self.memory = self.open_memory()
        self.assertEqual(self.memory.scenes.snapshot("alpha")["location"], labels[-1])

    def test_entry_order_is_not_a_location_and_uses_narrated_room(self):
        before = "You enter the Lantern Inn."
        instruction = "He unlocks the door and steps aside to let you enter first."
        with self.memory.connect() as db:
            self.memory.store_turn(db, "alpha", "I enter the inn.", before, scene_metadata={})
            self.memory.store_turn(db, "alpha", "I ask where I am staying.", instruction,
                scene_metadata=proposal("arrival", "first", instruction))
            self.assertEqual(self.memory.scenes.active(db, "alpha")["location"], "the Lantern Inn")
            room = "The guest room on the second floor of the Lantern Inn is small and clean."
            self.memory.store_turn(db, "alpha", "I go in.", instruction + " You step inside.\n\n" + room,
                scene_metadata=proposal("arrival", "first", instruction))
            self.assertEqual(self.memory.scenes.active(db, "alpha")["location"],
                             "The guest room on the second floor of the Lantern Inn")

    def test_structured_short_label_expands_from_literal_evidence(self):
        gm = "You reach the second floor of the Lantern Inn."
        result = validate_scene(gm, proposal("arrival", "floor", gm))
        self.assertEqual(result["destination"], "second floor of the Lantern Inn")

    def test_entered_room_takes_precedence_over_intermediate_floor(self):
        floor = "You climb the wooden stairs to the second floor of the inn."
        gm = floor + " Finding room 203, you turn the handle and step inside."
        with self.memory.connect() as db:
            self.memory.store_turn(db, "alpha", "I go upstairs to my room.", gm,
                scene_metadata=proposal("arrival", "the second floor of the inn", floor))
        self.memory = self.open_memory()
        self.assertEqual(self.memory.scenes.snapshot("alpha")["location"], "room 203 on the second floor of the inn")

    def test_reaching_up_for_a_handhold_does_not_create_a_destination(self):
        with self.memory.connect() as db:
            self.memory.store_turn(db, "alpha", "I go to the yard.", "You reach the inn yard.", scene_metadata={})
            previous = self.memory.scenes.active(db, "alpha")
            self.memory.store_turn(db, "alpha", "I attempt to climb the wall.",
                                   "You reach up and grasp one of the protruding stones.", scene_metadata={})
            current = self.memory.scenes.active(db, "alpha")
        self.assertEqual((current["id"], current["location"]), (previous["id"], previous["location"]))

    def test_confirmed_crossing_uses_the_room_revealed_beforehand(self):
        gm = ("You open the door, revealing a cozy guest room. A bed stands against the wall. "
              "You step inside and set your bag down.")
        with self.memory.connect() as db:
            self.memory.store_turn(db, "alpha", "I go in.", gm, scene_metadata={})
            self.assertEqual(self.memory.scenes.active(db, "alpha")["location"], "a cozy guest room")
        observed = "You open the door, revealing a cozy guest room. You watch the innkeeper step inside."
        self.assertEqual(self.memory.scenes.interior_arrival(observed)[0], "")

    def test_duplicate_narration_for_different_action_retries_without_copied_history(self):
        repeated = "The merchant repeats the same offer."
        fresh = "The merchant falls silent and watches you cross the room."
        with patch.object(circe_bridge, "MEMORY", None), patch.object(circe_bridge, "LORE", None), \
                patch.object(circe_bridge.RULESET, "mechanical_reply", return_value=None), \
                patch.object(circe_bridge, "chat", side_effect=[repeated, fresh]) as chat:
            result = circe_bridge.gm_turn({"text": "I cross the room.", "history": [
                {"player": "I ask about the offer.", "gm": repeated},
                {"player": "I ask again.", "gm": repeated},
            ]})
        self.assertEqual(result["text"], fresh)
        self.assertEqual(chat.call_args.kwargs["history"], [])

    def test_assessment_uses_only_completed_narration_for_evidence(self):
        gm = "You emerge onto the cobblestones of the marketplace. The stalls are closing."
        with patch.object(circe_bridge, "chat", return_value=json.dumps(
            proposal("arrival", "marketplace", 1, conversation="close", contact="fabricated quote")
        )) as chat:
            result = circe_bridge.assess_saved_scene("PLAYER TEXT MUST STAY OUT", gm, "the docks")
        payload = json.loads(chat.call_args.args[2])
        self.assertEqual(payload["narration"], gm)
        self.assertNotIn("PLAYER TEXT MUST STAY OUT", chat.call_args.args[2])
        self.assertEqual(result["movement_evidence"], "You emerge onto the cobblestones of the marketplace.")
        self.assertEqual(result["conversation_evidence"], "")
        self.assertEqual(validate_scene(gm, result)["destination"], "marketplace")

    def test_titled_introduction_promotes_active_placeholder_and_survives_indexing(self):
        gm = ("The old sailor leans over the railing, peering down at you. "
              "'Name's Captain Dorian Copperwake,' he says gruffly.")
        with self.memory.connect() as db:
            first = self.memory.store_turn(db, "alpha", "I walk onto the docks.",
                "You stand on the docks. The old sailor speaks to you.",
                scene_metadata=proposal("arrival", "the docks", "You stand on the docks.",
                                        conversation="focus", speaker="The old sailor",
                                        contact="The old sailor speaks to you."))
        placeholder = self.entity("The old sailor", appearance="Scarred")
        with self.memory.connect() as db:
            db.execute("INSERT INTO campaign_scene_actors VALUES(1,?,1,?,1)", (placeholder, first))
            turn = self.memory.store_turn(db, "alpha", "I ask him his name.", gm,
                scene_metadata=proposal(conversation="close", contact="He ends the conversation."))
        self.memory.index(turn, Mock(return_value={"entities": [], "event": "", "private_hook": ""}))
        state = self.memory.scenes.snapshot("alpha")
        self.assertEqual(state["actors"], ["Dorian Copperwake"])
        self.assertEqual(state["conversation"], ["Dorian Copperwake"])
        with self.memory.connect() as db:
            for label in ("Dorian Copperwake", "Captain Dorian Copperwake"):
                self.assertEqual(self.memory.find_entity(db, "alpha", "npc", label, include_alias=True)["id"], placeholder)
            self.assertIsNone(self.memory.find_entity(db, "alpha", "npc", "The old sailor", include_alias=True))

    def test_incomplete_envelope_permission_and_rejected_proof_over_http(self):
        guard = "The half-orc guard eyes you before he shrugs. 'Name's Varek. I'm on the night watch.'"
        permission = "Varek steps aside to let you pass onto the weathered planks of the pier."
        arrival = ("You step onto the weathered wooden planks of the docks, hearing ropes creak. "
                   "Varek continues on his patrol. A grizzled old human sailor leans over the railing, "
                   "squinting down at you. 'This is a private ship, friend.'")
        replies = [guard, permission, arrival]
        proposals = [{}, proposal(), proposal("arrival", "inner harbor", "You step onto the pier",
                                            conversation="close", contact="Varek says goodbye")]
        from circe_bridge import BridgeServer, TesterHandler
        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(circe_bridge, "LORE", None), \
                patch.object(circe_bridge, "assess_saved_scene", side_effect=proposals), \
                patch.object(circe_bridge, "chat", side_effect=[
                    value for reply in replies for value in ('{"action":"reply"}', reply)
                ]), \
                patch.object(self.memory, "queue_extraction"), BridgeServer(("127.0.0.1", 0), TesterHandler) as server:
            worker = threading.Thread(target=server.serve_forever)
            worker.start()
            try:
                snapshots = []
                for text in ("I ask his name.", "I ask if I can enter the docks.", "I step onto the pier."):
                    payload = dict(action="gm", text=text, actor="Tester", hp=10, maxHp=10,
                                   potions=0, campaign="dock", autoArtwork=False)
                    request = Request(f"http://127.0.0.1:{server.server_port}/tester", json.dumps(payload).encode(),
                                      {"Content-Type": "application/json", "Origin": "http://localhost:30000"})
                    with urlopen(request, timeout=5) as response:
                        result = json.load(response)
                        self.assertEqual(result["action"], "reply")
                        self.assertNotIn("could not finish", result["text"], sys.stdout.getvalue())
                    snapshots.append(self.memory.scenes.snapshot("dock"))
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual(snapshots[0]["conversation"], ["Varek"])
        self.assertEqual(snapshots[1]["location"], snapshots[0]["location"])
        self.assertEqual(snapshots[1]["conversation"], ["Varek"])
        self.assertIn("docks", snapshots[2]["location"])
        self.assertEqual(snapshots[2]["conversation"], ["A grizzled old human sailor"])


TRAVEL_CASES = [
    ("I cut through the gardens to Needle Court.", "Needle Court is all warm brick and birdsong around you.", "arrival", "Needle Court", "Needle Court"),
    ("We follow the bells uphill.", "At Bell Terrace, the sound vibrates through your boots.", "arrival", "Bell Terrace", "Bell Terrace"),
    ("I retrace yesterday's coast road.", "Coral Steps lie beneath your feet, wet with spray.", "arrival", "Coral Steps", "Coral Steps"),
    ("Having collected the key, I head toward Lantern Hall.", "The floor of Lantern Hall shines under your lantern.", "arrival", "Lantern Hall", "Lantern Hall"),
    ("We make for the quarry by the stream.", "Your voice echoes off the bare walls of Flint Quarry.", "arrival", "Flint Quarry", "Flint Quarry"),
    ("I follow the wagon tracks.", "The last tracks end at Orchid Yard, where you stand on churned earth.", "arrival", "Orchid Yard", "Orchid Yard"),
    ("After paying, I push off in the skiff.", "Your skiff rocks against the pilings of Herring Wharf.", "arrival", "Herring Wharf", "Herring Wharf"),
    ("I follow the lanterns across the ice.", "Frost Gate looms directly over your head.", "arrival", "Frost Gate", "Frost Gate"),
    ("We press on under the archway.", "Under the red ceiling of Copper Vault, the air smells of rust.", "arrival", "Copper Vault", "Copper Vault"),
    ("I take the shortcut under the bridge.", "Mist curls round you in Willow Basin.", "arrival", "Willow Basin", "Willow Basin"),
    ("I leave by the servants' passage.", "You leave the lodge behind and follow the dark passage.", "departure", "", ""),
    ("We set off after breakfast.", "The party departs from the lodge before the bell.", "departure", "", ""),
    ("I try to slip out through the back.", "You step out into the lane, but a patrol interrupts your journey.", "departure", "", ""),
    ("We start out towards Fern Bridge.", "You leave the lodge. Floodwater blocks the road to Fern Bridge.", "departure", "", ""),
    ("We pack and move on.", "The party walks away from the hearth.", "departure", "", ""),
    ("I leave for the mine.", "You depart the lodge. The mine is still miles away.", "departure", "", ""),
    ("I head out by the eastern door.", "You exit the lodge into the rain.", "departure", "", ""),
    ("We row towards the north bank.", "You set out from the lodge dock. Before the far bank, the oar snaps.", "departure", "", ""),
    ("I try the service gate.", "You cannot pass the service gate. You remain in Original Lodge.", "blocked", "", "Original Lodge"),
    ("I make for the ridge.", "A fallen beam blocks your way before you leave.", "blocked", "", "Original Lodge"),
    ("We take the tunnel route.", "The door is barred and you stay beside the hearth.", "blocked", "", "Original Lodge"),
    ("I rush towards Willow Pier.", "The watch prevents you from leaving the lodge.", "blocked", "", "Original Lodge"),
    ("I intend to walk over to Slate Yard.", "You pack a rope and a small lantern.", "none", "", "Original Lodge"),
    ("I plan to go to Pear Square after lunch.", "You check the clock by the hearth.", "none", "", "Original Lodge"),
    ("If the tide drops, I would head towards the reef.", "If the tide drops, you could reach White Reef.", "arrival", "White Reef", "Original Lodge"),
    ("I imagine a trip to Amber Bridge.", "You imagine the view from Amber Bridge.", "arrival", "Amber Bridge", "Original Lodge"),
    ("(What if we leave for the abbey?)", "You enter the abbey.", "arrival", "the abbey", "Original Lodge"),
    ("I ask the clerk about Salt Point.", 'The clerk says, “You reach Salt Point.”', "arrival", "Salt Point", "Original Lodge"),
    ("We look for a route to the ruins.", "You can see Ash Ruins in the distance.", "arrival", "Ash Ruins", "Original Lodge"),
    ("I head toward the reservoir.", "You glimpse Blue Reservoir from the window.", "arrival", "Blue Reservoir", "Original Lodge"),
    ("I walk towards the arena.", "You approach Jade Arena but have not stepped inside.", "arrival", "Jade Arena", "Original Lodge"),
    ("I see if Juniper Hall is open.", "The steward says Juniper Hall is ready for you.", "arrival", "Juniper Hall", "Original Lodge"),
    ("I think about returning to Cedar Hill.", "Years ago, you stood at Cedar Hill.", "arrival", "Cedar Hill", "Original Lodge"),
    ("I discuss going to the chapel.", "Perhaps Sun Chapel will open at noon.", "arrival", "Sun Chapel", "Original Lodge"),
    ("I aim to reach the aviary.", "You will reach Violet Aviary by sunset.", "arrival", "Violet Aviary", "Original Lodge"),
    ("I lean over the map.", "The map shows the location of Pearl Market.", "arrival", "Pearl Market", "Original Lodge"),
]



TURN13_PLAYER = 'After browsing the stalls, I head towards the city docks to watch the ships.'
TURN13_NARRATION = (
    "The cobblestone streets wind through Gullbridge's winding alleys and open into a grand plaza overlooking the busy harbor. Lantern light flickers along the long piers stretching out into the dark waters of the great bay.\n"
    '\n'
    'A few night owls still linger - sailors mending nets, whores and pickpockets working their trade, and a pair of armed guards strolling their beat. The air carries a mix of brine, tar, smoke from chimneys and cooking fires, and the ever-present underlying odor of fish guts.\n'
    '\n'
    'You spot several likely ships anchored nearby: a sleek Sargavan galleon flying crimson banners, a sturdy Chelish carrack with its cargo hatches open, and a few smaller fishing boats. The night breeze shifts and you catch the aroma of fresh bread wafting from a bakery across the way.\n'
    '\n'
    'One of the guards, a tall half-orc with an eye patch, gives you a measuring look as he approaches. "Ho there! Bit late for strolling the docks, isn\'t it? What\'s your business this night?"'
)


class SceneProtocolTests(MemoryFixture):
    def save(self, campaign, player, gm, metadata=None):
        with self.memory.connect() as db:
            return self.memory.store_turn(db, campaign, player, gm, scene_metadata=metadata)

    def test_36_unseen_travel_pairs(self):
        for index, (player, gm, proposed, destination, expected_location) in enumerate(TRAVEL_CASES):
            with self.subTest(player=player):
                campaign = f"case-{index}"
                self.save(campaign, "I open the lodge door.", "Original Lodge is warm around you.",
                          proposal("arrival", "Original Lodge", "Original Lodge is warm around you."))
                turn = self.save(campaign, player, gm, proposal(proposed, destination, gm))
                state = self.memory.scenes.snapshot(campaign)
                self.assertEqual(state["location"], expected_location)
                self.assertEqual(state["in_transit"], proposed == "departure")
                if expected_location != "Original Lodge":
                    self.assertEqual(state["started_turn"], turn)

    def test_departure_is_not_lost_when_model_labels_interruption_as_blocked_or_arrival(self):
        examples = [
            ("You leave the lodge behind and follow the dark passage.",
             proposal("arrival", "dark passage", "You leave the lodge behind and follow the dark passage.")),
            ("You leave the lodge. Floodwater blocks the road to Fern Bridge.",
             proposal("blocked", "", "Floodwater blocks the road to Fern Bridge.")),
            ("You set out from the lodge dock. Before the far bank, the oar snaps.",
             proposal("arrival", "Before the far bank", "Before the far bank, the oar snaps.")),
        ]
        for index, (gm, metadata) in enumerate(examples):
            with self.subTest(gm=gm):
                campaign = f"conflict-{index}"
                self.save(campaign, "I open the lodge door.", "Original Lodge is warm around you.",
                          proposal("arrival", "Original Lodge", "Original Lodge is warm around you."))
                self.save(campaign, "I leave the lodge.", gm, metadata)
                self.assertTrue(self.memory.scenes.snapshot(campaign)["in_transit"])

    def test_directions_and_hypotheticals_preserve_location_and_conversation(self):
        self.entity("Iona")
        first = self.save("alpha", "I enter the watchtower.", "You enter the watchtower. Iona greets you.")
        cases = (
            ("Where does that path lead?", "With that reminder, she nods towards the shadowy path leading into the heart of the forest.", "the heart of the forest"),
            ("I walk toward the arch.", "Iona gestures toward the courtyard where lanterns flicker.", "the courtyard"),
            ("I head toward the arch.", "Iona enters the courtyard and motions for you to follow.", "the courtyard"),
            ("If it were open, I would head to the courtyard.", "You enter the courtyard.", "the courtyard"),
            ("I plan to walk to the courtyard after lunch.", "You enter the courtyard.", "the courtyard"),
            ("I ask her for directions to the courtyard.", "You enter the courtyard.", "the courtyard"),
        )
        for action, narration, destination in cases:
            with self.subTest(action=action):
                turn = self.save("alpha", action, narration, proposal("arrival", destination, narration))
                self.memory.index(turn, Mock(return_value={"entities": [], "event": "", "private_hook": "",
                    "scene_updates": [{"kind":"arrival", "subject":destination, "evidence":narration}]}))
                scene = self.memory.scenes.snapshot("alpha")
                self.assertEqual((scene["started_turn"], scene["location"], scene["conversation"]),
                                 (first, "the watchtower", ["Iona"]))

    def test_progress_and_failed_traversal_require_a_later_resolved_arrival(self):
        self.save("alpha", "I enter the inn.", "You enter the inn.")
        turn = self.save("alpha", "I try to cross the bridge.",
                         "You reach the far bank. You slide back down before getting clear.",
                         proposal("arrival", "the far bank", "You reach the far bank."))
        with self.memory.connect() as db:
            outcome = db.execute("SELECT movement FROM campaign_scene_updates WHERE turn_id=?", (turn,)).fetchone()
        self.assertEqual(outcome["movement"], "blocked")
        self.assertEqual(self.memory.scenes.snapshot("alpha")["location"], "the inn")
        self.save("alpha", "I try to cross the bridge.",
                  "You reach the far bank but slide back into the water.",
                  proposal("arrival", "the far bank", "You reach the far bank"))
        self.assertEqual(self.memory.scenes.snapshot("alpha")["location"], "the inn")
        self.save("alpha", "I walk toward the mill.", "You walk along the river toward the mill.")
        self.assertTrue(self.memory.scenes.snapshot("alpha")["in_transit"])
        self.save("alpha", "I keep walking.", "A fallen beam blocks your way before you reach the mill.")
        self.assertTrue(self.memory.scenes.snapshot("alpha")["in_transit"])
        self.save("alpha", "I cross the footbridge and go inside.", "You enter the mill.")
        self.memory = self.open_memory()
        scene = self.memory.scenes.snapshot("alpha")
        self.assertEqual((scene["location"], scene["in_transit"]), ("the mill", False))

    def test_failed_movement_check_cannot_be_promoted_by_saved_narration(self):
        self.save("alpha", "I enter the yard.", "You enter the yard.")
        narration = "You climb onto the balcony. Iona greets you."
        rejected = {**proposal("arrival", "the balcony", "You climb onto the balcony.",
                               conversation="focus", speaker="Iona", contact="Iona greets you."),
                    "_verified_movement_failure": True}
        turn = self.save("alpha", "I climb the wall.", narration, rejected)
        self.memory = self.open_memory()
        self.assertEqual(self.memory.scenes.snapshot("alpha")["location"], "the yard")
        with self.memory.connect() as db:
            self.assertTrue(self.memory.scenes.signal(db, turn)["movement_denied"])
            self.assertEqual(db.execute("SELECT gm FROM turns WHERE id=?", (turn,)).fetchone()[0], narration)

    def test_foreground_state_survives_stale_background_and_consecutive_turns(self):
        campaign = "alpha"
        self.entity("Iona")
        self.entity("Sorrel")
        first = self.save(campaign, "I follow the hallway.", "Dust curls around you in Ash Studio. Iona greets you.",
                          proposal("arrival", "Ash Studio", "Dust curls around you in Ash Studio.",
                                   conversation="focus", speaker="Iona", contact="Iona greets you."))
        second = self.save(campaign, "I hear someone else and turn.", "Sorrel asks you for the ledger.",
                           proposal(conversation="focus", speaker="Sorrel", contact="Sorrel asks you for the ledger."))
        self.assertEqual(self.memory.scenes.snapshot(campaign)["conversation"], ["Sorrel"])
        self.memory.index(first, Mock(return_value={
            "entities": [], "event": "", "private_hook": "", "scene_updates": [
                {"kind": "arrival", "subject": "Ash Studio", "evidence": "Dust curls around you in Ash Studio."},
                {"kind": "conversation", "subject": "Iona", "evidence": "Iona greets you."},
            ],
        }))
        with self.memory.connect() as db:
            self.assertEqual(db.execute("SELECT processed FROM turns WHERE id=?", (second,)).fetchone()[0], 0)
        self.assertEqual(self.memory.scenes.snapshot(campaign)["conversation"], ["Sorrel"])
        self.save(campaign, "I say goodbye.", "Sorrel walks away and the conversation ends.",
                  proposal(conversation="close", contact="Sorrel walks away and the conversation ends."))
        state = self.memory.scenes.snapshot(campaign)
        self.assertEqual((state["location"], state["conversation"]), ("Ash Studio", []))

    def test_bridge_commits_completed_narration_and_scene_before_background_indexing(self):
        self.entity("Iona")
        scene = proposal("arrival", "Ash Studio", "Dust curls around you in Ash Studio.",
                         conversation="focus", speaker="Iona", contact="Iona greets you.")
        narration = "Dust curls around you in Ash Studio. Iona greets you."
        entered, release = threading.Event(), threading.Event()

        def run_index(*args):
            entered.set()
            release.wait(5)
            return {"entities": [], "event": "", "private_hook": ""}

        with patch.object(circe_bridge, "MEMORY", self.memory), patch.object(circe_bridge, "LORE", None), patch.object(
            circe_bridge.RULESET, "mechanical_reply", return_value=None
        ), patch.object(circe_bridge, "extract_memory", side_effect=run_index), patch.object(
            circe_bridge, "chat", return_value=narration
        ) as chat, patch.object(circe_bridge, "assess_saved_scene", return_value=scene) as assess:
            try:
                reply = circe_bridge.gm_turn({"campaign": "alpha", "text": "I follow the drafts.", "autoArtwork": False})
                self.assertTrue(entered.wait(5))
                self.assertEqual(reply["text"], narration)
                self.assertEqual(self.memory.scenes.snapshot("alpha")["location"], "Ash Studio")
                self.assertEqual(self.memory.scenes.snapshot("alpha")["conversation"], ["Iona"])
                chat.assert_called_once()
                self.assertNotIn("format", chat.call_args.kwargs)
                assess.assert_called_once_with("I follow the drafts.", narration, "")
            finally:
                release.set()

    def test_repair_uses_original_transcript_and_refuses_a_stale_review(self):
        first = self.save("alpha", "I head upstairs.", "From Quartz Gallery, the night sky fills your view.")
        candidate = proposal("arrival", "Quartz Gallery", "From Quartz Gallery, the night sky fills your view.")
        def interrupted(*args):
            self.save("alpha", "I pause.", "You stand quietly.")
            return candidate
        self.assertIn("changed during review", self.memory.repair_scene("alpha", first, interrupted))
        self.assertIn("Reviewed saved turn", self.memory.repair_scene("alpha", first, Mock(return_value=candidate)))
        self.memory = self.open_memory()
        self.assertEqual(self.memory.scenes.snapshot("alpha")["location"], "Quartz Gallery")
        with self.memory.connect() as db:
            row = db.execute("SELECT player,gm,processed FROM turns WHERE id=?", (first,)).fetchone()
        self.assertEqual(tuple(row), ("I head upstairs.", "From Quartz Gallery, the night sky fills your view.", 0))

    def test_saved_turn_13_repairs_location_and_unnamed_conversation(self):
        self.save("alpha", "I enter the marketplace.", "You enter the marketplace.")
        self.memory.context("alpha", TURN13_PLAYER)
        self.assertTrue(self.memory.last_route["alpha"]["travel_intent"])
        self.assertEqual(self.memory.scenes.snapshot("alpha")["location"], "the marketplace")
        turn = self.save("alpha", TURN13_PLAYER, TURN13_NARRATION)
        with self.memory.connect() as db:
            db.execute("UPDATE turns SET processed=1 WHERE id=?", (turn,))
        result = proposal(
            "arrival", "the grand plaza overlooking the busy harbor",
            "The cobblestone streets wind through Gullbridge's winding alleys and open into a grand plaza overlooking the busy harbor.",
            conversation="focus", speaker="a tall half-orc with an eye patch",
            contact="One of the guards, a tall half-orc with an eye patch, gives you a measuring look as he approaches.",
        )
        self.assertIn("Reviewed saved turn", self.memory.repair_scene("alpha", turn, Mock(return_value=result)))
        self.memory = self.open_memory()
        state = self.memory.scenes.snapshot("alpha")
        self.assertEqual(state["started_turn"], turn)
        self.assertEqual(state["location"], "the grand plaza overlooking the busy harbor")
        self.assertEqual(state["conversation"], ["a tall half-orc with an eye patch"])
        with self.memory.connect() as db:
            saved = db.execute("SELECT player,gm,processed FROM turns WHERE id=?", (turn,)).fetchone()
        self.assertEqual(tuple(saved), (TURN13_PLAYER, TURN13_NARRATION, 1))

    def test_scene_proof_must_be_present_in_narration(self):
        self.assertEqual(validate_scene("The room is quiet.", proposal("arrival", "The pier", "The pier")), {})
        gm = "The market is just beginning to come alive as merchants start arriving to set up."
        self.assertEqual(validate_scene(gm, proposal("arrival", "the market", gm)), {})

    def test_attributed_self_introduction_can_establish_conversation(self):
        contact = "She says, 'Greetings, traveler. I am Iona, keeper of the observatory. What brings you to my doorstep?'"
        metadata = proposal(conversation="focus", speaker="Iona", contact=contact)
        self.assertEqual(validate_scene(contact, metadata)["speaker"], "Iona")
        saved = "'Greetings, traveler,' she says, her voice clear. 'I am Iona, keeper of the observatory.'"
        accepted = validate_scene(saved, metadata)
        self.assertEqual(accepted["speaker"], "Iona")
        self.assertIn(accepted["conversation_evidence"], saved)
        self.assertEqual(validate_scene("She reads from a play. 'Greetings, traveler. I am Iona.'",
                                       proposal(conversation="focus", speaker="Iona",
                                                contact="She reads from a play. 'Greetings, traveler. I am Iona.'")), {})
