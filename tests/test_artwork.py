# SPDX-License-Identifier: AGPL-3.0-only
import io
import json
import sqlite3
import struct
import threading
import time
from email.message import Message
from unittest.mock import Mock, patch

from test_retrieval import MemoryFixture
import circe_art
import circe_bridge


PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(40))


def decision(kind, name, species=""):
    return Mock(return_value=json.dumps({
        "kind": kind, "name": name, "species": species,
        "appearance": "wears a weathered coat" if kind == "individual" else "",
        "scene": "",
    }))


class PortraitTests(MemoryFixture):
    def test_version_details_keep_original_workflow_after_switch_and_restart(self):
        self.entity("Stone", ancestry="dwarf")
        first = {"checkpoint": "first.safetensors", "loras": [
            {"name": "ink.safetensors", "model": 0.3, "clip": 0.8},
            {"name": "light.safetensors", "model": 0.5, "clip": 0.6}],
            "reference": {"image": "pose.png", "denoise": 0.45}}
        second = {"checkpoint": "second.safetensors", "loras": [], "reference": None}
        with patch.object(circe_art, "render_image", return_value=PNG):
            with self.memory.connect() as db:
                circe_art.models.save(db, ("", "npc"), first)
            route = circe_art.command(self.memory, "alpha", "(render Stone)")["image"]
            circe_art.command(self.memory, "alpha", "(portrait lock Stone)")
            with self.memory.connect() as db:
                circe_art.models.save(db, ("", "npc"), second)
                version = db.execute("SELECT rowid,seed FROM portrait_versions WHERE route=?", (route,)).fetchone()
            circe_art.command(self.memory, "alpha", "(render again Stone | blue scarf)")
        self.memory = self.open_memory()
        listing = circe_art.command(self.memory, "alpha", "(portrait versions Stone)")["text"]
        self.assertIn(f"{version['rowid']} (current, locked) | Checkpoint: first.safetensors", listing)
        self.assertIn("ink.safetensors (model 0.3, CLIP 0.8)", listing)
        self.assertIn("light.safetensors (model 0.5, CLIP 0.6)", listing)
        self.assertIn("Checkpoint: second.safetensors | LoRAs: none", listing)
        details = circe_art.command(self.memory, "alpha", f"(portrait details Stone | {version['rowid']})")["text"]
        for field in (f"Seed: {version['seed']}", "Sampler: euler_ancestral", "Steps: 30", "CFG: 6",
                      "Resolution: 832 × 1216", "Reference image: pose.png", "Denoise: 0.45",
                      "ancestry: dwarf", "Negative prompt\nscore_4"):
            self.assertIn(field, details)
        self.assertNotIn("blue scarf", details)
        self.assertEqual(circe_art.command(self.memory, "alpha", "(render Stone)")["image"], route)

    def test_legacy_details_read_embedded_prompt_and_explicit_note_without_inventing(self):
        ident = self.entity("Stone", ancestry="dwarf")
        route, image, note = circe_art.art_paths(self.memory, "alpha", "individual", f"npc-{ident}")
        image.parent.mkdir(parents=True)
        image.write_bytes(PNG)
        note.write_text(circe_art.metadata("illustration") +
                        "Checkpoint: old.safetensors\nLoRA: legacy.safetensors (0.50 / 0.65)\nSeed: 1123\n"
                        "**Prompt:** fantasy portrait with a scarf", encoding="utf-8")
        circe_art.command(self.memory, "alpha", "(portrait versions Stone)")
        with self.memory.connect() as db:
            version = db.execute("SELECT rowid FROM portrait_versions WHERE route=?", (route,)).fetchone()[0]
        command = f"(portrait details Stone | {version})"
        details = circe_art.command(self.memory, "alpha", command)["text"]
        for field in ("Checkpoint: old.safetensors", "legacy.safetensors (model 0.50, CLIP 0.65)",
                      "Seed: 1123", "Sampler: unknown", "Reference image: unknown", "Negative prompt\nunknown"):
            self.assertIn(field, details)
        graph = circe_art.workflow("embedded positive", 17, "fixture")
        prompt = b"prompt\x00" + json.dumps(graph).encode()
        image.write_bytes(PNG[:8] + struct.pack(">I4s", len(prompt), b"tEXt") + prompt +
                         bytes(4) + struct.pack(">I4s", 0, b"IEND"))
        embedded = circe_art.command(self.memory, "alpha", command)["text"]
        self.assertIn("Seed: 17", embedded)
        self.assertIn("Sampler: euler_ancestral", embedded)
        self.assertIn("Positive prompt\nembedded positive", embedded)
        with self.memory.connect() as db:
            self.assertIsNone(db.execute("SELECT generation FROM portrait_versions WHERE route=?", (route,)).fetchone()[0])

    def test_metadata_404_probes_before_saving_and_retains_previous_on_failure(self):
        def metadata(path):
            if "pdv10.safetensors" in path:
                raise circe_art.models.ComfyHTTPError(path, 404, "")
            return {"modelspec.architecture": "stable-diffusion-xl-v1-base"}
        with patch.object(circe_art, "checkpoint_list", return_value=[circe_art.CHECKPOINT, "pdv10.safetensors"]), \
                patch.object(circe_art, "lora_list", return_value=[circe_art.LORA]), \
                patch.object(circe_art, "api", side_effect=metadata), \
                patch.object(circe_art, "probe_models") as probe:
            probe.side_effect = ValueError("Probe failed")
            text = circe_art.command(self.memory, "alpha", "(load checkpoint pdv10)")["text"]
            self.assertIn("Probe failed", text)
            with self.memory.connect() as db:
                self.assertEqual(circe_art.configured_models(db, "npc")["checkpoint"], circe_art.CHECKPOINT)
            probe.side_effect = None
            text = circe_art.command(self.memory, "alpha", "(load checkpoint PDV10.safetensors)")["text"]
            self.assertIn("render probe passed", text)
            with self.memory.connect() as db:
                self.assertEqual(circe_art.configured_models(db, "npc")["checkpoint"], "pdv10.safetensors")
                self.assertEqual(circe_art.configured_models(db, "npc")["loras"][0]["name"], circe_art.LORA)

    def test_selects_verified_model_stack_and_isolates_npc_override(self):
        self.entity("Stone", ancestry="dwarf")
        checkpoint_names = [circe_art.CHECKPOINT, "SDXL painter", "SD15 sketch"]
        lora_names = [circe_art.LORA, "Copper Light", "Copper Ink"]
        def metadata(path):
            return {"modelspec.architecture": "stable-diffusion-v1" if "SD15" in path else "stable-diffusion-xl-v1-base"}
        with patch.object(circe_art, "checkpoint_list", return_value=checkpoint_names), \
                patch.object(circe_art, "lora_list", return_value=lora_names), \
                patch.object(circe_art, "api", side_effect=metadata), \
                patch.object(circe_art, "render_image", return_value=PNG) as render:
            run = lambda text: circe_art.command(self.memory, "alpha", text)["text"]
            self.assertIn("Which model", run("(load lora copper)"))
            self.assertIn("Updated npc", run("(load checkpoint painter)"))
            self.assertIn("Updated npc", run("(load lora copper light | 0.3 | 0.8)"))
            self.assertIn("Cannot verify", run("(load checkpoint SD15)"))
            self.assertIn("Updated npc-", run("(unload lora all | npc:Stone)"))
            self.memory = self.open_memory()
            circe_art.command(self.memory, "alpha", "(render Stone)")
            prompt, seed, prefix = render.call_args.args
            graph = circe_art.workflow(prompt, seed, prefix)
            self.assertEqual(graph["1"]["inputs"]["ckpt_name"], "SDXL painter")
            self.assertNotIn("8", graph)
            with self.memory.connect() as db:
                prompt.model_config = circe_art.configured_models(db, "npc")
            graph = circe_art.workflow(prompt, seed, prefix)
            self.assertEqual(graph["9"]["inputs"]["model"], ["8", 0])
            self.assertEqual(graph["9"]["inputs"]["strength_model"], 0.3)
            self.assertEqual(graph["9"]["inputs"]["strength_clip"], 0.8)
            self.assertEqual(graph["2"]["inputs"]["clip"], ["9", 1])

    def test_reference_uses_installed_input_and_vae_latent(self):
        self.entity("Stone", ancestry="dwarf", occupation="guard")
        def inventory(path):
            if path.startswith("/object_info/"):
                node = path.rsplit("/", 1)[1]
                return {node: {"input": {"required": {"image": [["portrait.png"]]}}}}
            return {"modelspec.architecture": "stable-diffusion-xl-v1-base"}
        with patch.object(circe_art, "checkpoint_list", return_value=[circe_art.CHECKPOINT]), \
                patch.object(circe_art, "lora_list", return_value=[circe_art.LORA]), \
                patch.object(circe_art, "api", side_effect=inventory), \
                patch.object(circe_art, "render_image", return_value=PNG) as render:
            self.assertIn("not in", circe_art.command(self.memory, "alpha", "(artwork reference absent.png)")["text"])
            self.assertIn("Updated", circe_art.command(self.memory, "alpha",
                                                      "(artwork reference portrait.png | 0.5 | npc:Stone)")["text"])
            circe_art.command(self.memory, "alpha", "(render Stone)")
            prompt, seed, prefix = render.call_args.args
            graph = circe_art.workflow(prompt, seed, prefix)
            self.assertIn("watch uniform", prompt)
            self.assertEqual(graph["4"]["class_type"], "VAEEncode")
            self.assertEqual(graph["20"]["inputs"]["image"], "portrait.png")
            self.assertEqual(graph["5"]["inputs"]["denoise"], 0.5)

    def test_artwork_defers_submission_during_ollama_activity(self):
        gpu = circe_art.models.GPUCoordinator()
        with gpu.gameplay():
            with self.assertRaises(TimeoutError):
                gpu.wait("artwork", timeout=0.01)
        gpu.wait("artwork", timeout=0.01)

    def test_regeneration_combines_named_transcript_with_legacy_portrait_metadata(self):
        npc = self.entity("Rusk", alias="Night Watch")
        self.turn("I ask the guard his name.", "The half-orc guard pauses. His one good eye narrows. "
                  "'Name\'s Rusk, traveler.' He crosses his beefy arms. A tall elf passes.")
        self.turn("I look around.", "Rusk has an elf's satchel.")
        route, image, note = circe_art.art_paths(self.memory, "alpha", "individual", f"npc-{npc}")
        image.parent.mkdir(parents=True)
        image.write_bytes(PNG)
        note.write_text(circe_art.metadata("illustration") + "Type: individual\n\n**Prompt:** " +
                        circe_art.portrait_prompt("half-orc, tall, eye patch"), encoding="utf-8")
        with patch.object(circe_art, "render_image", return_value=PNG) as render:
            result = circe_art.command(self.memory, "alpha", "(render again Night Watch)")
        self.assertIn("image", result)
        prompt = render.call_args.args[0]
        for detail in ("ancestry: half-orc", "occupation: guard", "gender: male", "build: beefy",
                       "eyes: one good eye", "height: tall", "markings: eye patch"):
            self.assertIn(detail, prompt)
        self.assertNotIn("elf", prompt)
        self.assertIn(prompt, circe_art.command(self.memory, "alpha", "(portrait prompt Rusk)")["text"])
        self.assertEqual(circe_art.image_path(self.memory, route).read_bytes(), PNG)

    def test_unknown_appearance_does_not_render_a_generic_replacement(self):
        self.entity("Rusk", occupation="guard")
        self.turn("I ask about Rusk.", "An elf slips past you. Rusk has left.")
        with patch.object(circe_art, "render_image") as render:
            result = circe_art.command(self.memory, "alpha", "(render again Rusk)")
        self.assertIn("No supported appearance", result["text"])
        self.assertNotIn("image", result)
        render.assert_not_called()

    def test_portrait_profiles_preserve_visual_details_across_ancestries_and_restarts(self):
        examples = [
            ("Mira", "dwarf", "black braids", "stocky", "armorer", "leather apron", "steel hammer", "Five Kings Mountains"),
            ("Xirin", "kobold", "a rust-red crest", "slender", "scout", "blue cloak", "shortbow", "river clan"),
            ("Olan", "orc", "grey curls", "broad shoulders", "baker", "linen tunic", "bread paddle", "Belkzen"),
            ("Pasha", "leshy", "fern fronds", "sturdy", "herbalist", "woven vest", "herb pouch", "Verduran Forest"),
            ("Saffi", "catfolk", "short russet fur", "lithe", "navigator", "canvas coat", "sextant", "coastal guild"),
        ]
        with patch.object(circe_art, "render_image", return_value=PNG) as render:
            for name, ancestry, hair, frame, job, outfit, gear, culture in examples:
                self.entity(name, ancestry=ancestry, hair=hair, physique=frame, age="adult",
                            occupation=job, clothing=outfit, equipment=gear, culture=culture,
                            facial_features="angular cheekbones")
                result = circe_art.command(self.memory, "alpha", f"(render {name})")
                self.assertIn("image", result)
                prompt = render.call_args.args[0]
                for detail in (ancestry, hair, frame, job, outfit, gear, culture, "angular cheekbones"):
                    self.assertIn(detail, prompt)
            self.memory = self.open_memory()
            circe_art.command(self.memory, "alpha", "(render again Mira)")
            regenerated = render.call_args.args[0]
            self.assertIn("black braids", regenerated)
            self.assertIn("steel hammer", regenerated)
            self.assertNotEqual(render.call_args_list[0].args[1], render.call_args.args[1])

    def test_profile_settings_adult_gate_and_workflow_types(self):
        self.entity("Confirmed", ancestry="elf", age="adult", clothing="linen robe")
        self.entity("Unknown", ancestry="dwarf", age="80", clothing="linen robe")
        self.entity("Young", ancestry="human", age="adult 12", appearance="young-looking", clothing="linen robe")
        defaults = {"coverage": "artistic adult nudity", "realism": "realistic", "detail": "high"}
        with patch.object(circe_art, "render_image", return_value=PNG) as render:
            for name, enabled in (("Confirmed", True), ("Unknown", False), ("Young", False)):
                self.assertIn("image", circe_art.command(self.memory, "alpha", f"(render {name})", defaults=defaults))
                prompt, seed, prefix = render.call_args.args
                graph = circe_art.workflow(prompt, seed, prefix)
                self.assertIn("8", graph)
                self.assertEqual(prompt.nude, enabled)
                self.assertEqual("linen robe" in prompt, not enabled)
                self.assertIn("high visual detail", prompt)
            self.assertIn("image", circe_art.command(self.memory, "alpha", "(render species wolf)", defaults=defaults))
            creature, seed, prefix = render.call_args.args
            self.assertNotIn("8", circe_art.workflow(creature, seed, prefix))
            self.assertFalse(creature.nude)
            self.entity("Old Mill", category="location", description="an oak building")
            self.assertIn("image", circe_art.command(self.memory, "alpha", "(render Old Mill)", defaults=defaults))
            environment, seed, prefix = render.call_args.args
            self.assertNotIn("8", circe_art.workflow(environment, seed, prefix))
            self.assertIn("oak building", environment)
            self.assertFalse(environment.nude)
            circe_art.command(self.memory, "alpha", "(render again Confirmed)",
                              defaults={**defaults, "pose": "suggestive"})
            self.assertFalse(render.call_args.args[0].nude)

    def test_versions_lock_restore_and_overrides_survive_restart(self):
        entity_id = self.entity("Stone", alias="Grey", ancestry="dwarf", hair="brown", age="adult")
        with patch.object(circe_art, "render_image", return_value=PNG) as render:
            first = circe_art.command(self.memory, "alpha", "(render Stone)")["image"]
            circe_art.command(self.memory, "alpha", "(portrait lock Grey)")
            updated = circe_art.command(self.memory, "alpha", '(portrait profile Grey | {"appearance":{"hair":"silver"},"settings":{"negative":"fog"}})')
            self.assertIn("silver", updated["text"])
            self.memory = self.open_memory()
            second = circe_art.command(self.memory, "alpha", "(render again Grey | blue scarf)")["image"]
            self.assertNotEqual(first, second)
            self.assertIn("hair: silver", render.call_args.args[0])
            self.assertIn("blue scarf", render.call_args.args[0])
            self.assertIn("fog", render.call_args.args[0].negative)
            self.assertEqual(circe_art.command(self.memory, "alpha", "(render Stone)")["image"], first)
            versions = circe_art.command(self.memory, "alpha", "(portrait versions Stone)")["text"]
            self.assertIn("(locked)", versions)
            with self.memory.connect() as db:
                version = db.execute("SELECT rowid,seed FROM portrait_versions WHERE route=?", (second,)).fetchone()
                self.assertEqual(db.execute("SELECT count(*) FROM portrait_versions WHERE subject=?", (f"npc-{entity_id}",)).fetchone()[0], 2)
            restored = circe_art.command(self.memory, "alpha", f"(portrait restore Grey | {version['rowid']})")
            self.assertEqual(restored["image"], second)
            self.memory = self.open_memory()
            self.assertEqual(circe_art.command(self.memory, "alpha", "(render Stone)")["image"], second)
            self.assertTrue(circe_art.image_path(self.memory, first).exists())
            circe_art.command(self.memory, "alpha", "(portrait unlock Stone)")
            self.assertNotIn("(locked)", circe_art.command(self.memory, "alpha", "(portrait versions Grey)")["text"])

    def test_manual_render_returns_before_comfyui_and_does_not_change_narration_preferences(self):
        self.entity("Stone", ancestry="dwarf")
        entered, release = threading.Event(), threading.Event()

        def renderer(*args):
            entered.set()
            if not release.wait(5):
                raise TimeoutError("test release")
            return PNG

        jobs = circe_art.AutomaticArtwork()
        with patch.object(circe_bridge, "ARTWORK", jobs), patch.object(circe_bridge, "MEMORY", self.memory), \
                patch.object(circe_bridge, "set_lewd") as tone, patch.object(circe_art, "render_image", renderer):
            result = circe_bridge.gm_turn({"campaign": "alpha", "text": "(render Stone)", "artworkAsync": True,
                                           "autoArtwork": False, "artwork": {"detail": "high"}})
            self.assertTrue(result["manual_art"])
            job = result["art_job"]
            try:
                self.assertTrue(entered.wait(4))
                self.assertEqual(jobs.poll("alpha", job)["art_state"], "rendering")
            finally:
                release.set()
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                completion = jobs.poll("alpha", job)
                if completion and completion["art_state"] == "ready":
                    break
                time.sleep(0.01)
            self.assertIn("image", completion)
            tone.assert_not_called()

    def setUp(self):
        super().setUp()
        self.auto = self.root / "art-settings.json"

    def encounter(self, label, player=None, reply=None):
        player = player or f"I greet {label}."
        reply = reply or f"{label} approaches you in a weathered coat."
        with self.memory.connect() as db:
            turn_id = db.execute("INSERT INTO turns(campaign,player,gm) VALUES('alpha',?,?)",
                                 (player, reply)).lastrowid
        extracted = {"name": label, "category": "npc", "relevance": "direct", "evidence": player,
                     "facts": [{"key": "appearance", "value": "weathered coat"}]}
        self.memory.index(turn_id, Mock(return_value={"entities": [extracted], "event": "", "private_hook": ""}))
        return turn_id, player, reply

    def test_only_first_meaningful_encounter_posts_and_uses_id_across_restart(self):
        qualifier = decision("individual", "Alden")
        with patch.object(circe_art, "AUTO_SETTINGS", self.auto), patch.object(circe_art, "render_image", return_value=PNG) as render:
            first = self.encounter("Alden")
            initial = circe_art.auto_art(self.memory, "alpha", *first, [], qualifier)
            entity = circe_art.select_entity(self.memory, "alpha", "Alden")
            self.assertIn(f"npc-{entity['id']}-", initial["image"])
            self.assertNotIn("alden", initial["image"])
            self.memory.command("alpha", "(rename npc Alden to Alden Flintbrook)")
            later = self.encounter("Alden Flintbrook", "I ask him a question.", "Alden Flintbrook answers your question.")
            self.assertNotIn("image", circe_art.auto_art(self.memory, "alpha", *later, [], qualifier))
            self.memory = self.open_memory()
            self.assertNotIn("image", circe_art.auto_art(self.memory, "alpha", *first, [], qualifier))
            reused = circe_art.command(self.memory, "alpha", "(render Alden)")
            self.assertEqual(reused["image"], initial["image"])
            qualifier.assert_called_once()
            render.assert_called_once()

    def test_requested_description_waits_for_real_encounter(self):
        self.index_exchange("(Describe Alden.)", "Alden usually wears a blue coat.", entities=[{
            "name": "Alden", "category": "npc", "relevance": "requested", "evidence": "Describe Alden.",
            "facts": [{"key": "appearance", "value": "blue coat"}],
        }])
        first = self.encounter("Alden")
        with patch.object(circe_art, "AUTO_SETTINGS", self.auto), patch.object(circe_art, "render_image", return_value=PNG):
            prior = [{"player": "(Describe Alden.)", "gm": "Alden usually wears a blue coat."}]
            self.assertIn("image", circe_art.auto_art(self.memory, "alpha", *first, prior, decision("individual", "Alden")))

    def test_existing_campaign_npc_does_not_get_a_retroactive_portrait(self):
        base = self.root / "previous"
        base.mkdir()
        db = sqlite3.connect(base / "circe-campaign.sqlite3")
        try:
            db.executescript("""
                CREATE TABLE entities(id INTEGER PRIMARY KEY,campaign TEXT,category TEXT,
                    name TEXT COLLATE NOCASE,updated INTEGER,UNIQUE(campaign,category,name));
                INSERT INTO entities VALUES(12,'alpha','npc','Alden',1);
            """)
        finally:
            db.close()
        self.memory = self.open_memory(base)
        turn = self.encounter("Alden", "I ask him a question.", "Alden answers.")
        with patch.object(circe_art, "AUTO_SETTINGS", self.auto):
            qualifier = Mock(side_effect=AssertionError("ordinary dialogue should skip classification"))
            self.assertNotIn("image", circe_art.auto_art(self.memory, "alpha", *turn, [], qualifier))
        with self.memory.connect() as db:
            self.assertEqual(db.execute("SELECT first_encounter FROM entities WHERE id=12").fetchone()[0], 0)

    def test_adopts_legacy_alias_art_and_preserves_every_version_after_merge(self):
        self.entity("Alden", appearance="blue coat")
        target = self.entity("Alden Flintbrook", appearance="blue coat")
        legacy, file, _ = circe_art.art_paths(self.memory, "alpha", "individual", "Alden")
        circe_art.save_new(file, PNG)
        old = circe_art.command(self.memory, "alpha", "(render Alden)")
        self.assertEqual(old["image"], legacy)
        self.index_exchange("What is your full name?", "Alden confirms that he is **Alden Flintbrook**.", entities=[
            {"name": "Alden", "category": "npc", "facts": []},
        ])
        self.assertEqual([e["id"] for e in self.memory.entities("alpha")], [target])
        self.assertEqual(circe_art.command(self.memory, "alpha", "(render Alden Flintbrook)")["image"], legacy)
        with patch.object(circe_art, "render_image", return_value=PNG) as render:
            regenerated = circe_art.command(self.memory, "alpha", "(render again Alden)")
        self.assertIn(f"npc-{target}-", regenerated["image"])
        self.assertNotEqual(regenerated["image"], legacy)
        self.assertEqual(file.read_bytes(), PNG)
        self.assertTrue(circe_art.image_path(self.memory, regenerated["image"]).is_file())
        self.memory = self.open_memory()
        self.assertEqual(circe_art.command(self.memory, "alpha", "(render Alden)")["image"], regenerated["image"])
        render.assert_called_once()

    def test_conflicting_names_stay_distinct_even_with_visual_similarity(self):
        self.entity("Alden", ancestry="human", appearance="blue coat")
        self.entity("Alden Flintbrook", ancestry="dwarf", appearance="blue coat")
        self.index_exchange("Is that their full name?", "Alden confirms that he is Alden Flintbrook.", entities=[
            {"name": "Alden", "category": "npc", "facts": []},
        ])
        self.assertEqual(len(self.memory.entities("alpha")), 2)

    def test_dialogue_naming_retains_existing_id_without_new_npc_extraction(self):
        original = self.entity("Alden", occupation="sailor")
        self.turn("I meet Alden.", "Alden waves to you.")
        self.turn("I greet the crew.", "The crew waves back.")
        self.index_exchange("What is your full name?", 'He replies, “Alden. **Alden Flintbrook**.”', entities=[
            {"name": "Alden", "category": "npc", "facts": []},
        ])
        entity = circe_art.select_entity(self.memory, "alpha", "Alden")
        self.assertEqual(entity["id"], original)
        self.assertEqual(entity["name"], "Alden Flintbrook")
        self.assertEqual(entity["facts"]["occupation"], "sailor")

    def test_generic_species_shares_art_but_named_individual_has_own_portrait(self):
        with patch.object(circe_art, "AUTO_SETTINGS", self.auto), patch.object(circe_art, "render_image", return_value=PNG) as render:
            reply = "Several goblins emerge from the shadows!"
            turn = self.turn("I walk forward.", reply)
            generic = circe_art.auto_art(self.memory, "alpha", turn, "I walk forward.", reply, [],
                                         decision("species", "goblins", "goblins"))
            self.assertTrue(generic["image"].startswith("art/species/"))
            another = self.turn("I walk forward.", reply, campaign="beta")
            self.assertNotIn("image", circe_art.auto_art(self.memory, "beta", another, "I walk forward.", reply, [],
                                                        decision("species", "goblin scouts", "goblin scouts")))
            first = self.encounter("Scar-Ear")
            individual = circe_art.auto_art(self.memory, "alpha", *first, [], decision("individual", "Scar-Ear", "goblin"))
            self.assertNotIn("/species/", individual["image"])
            self.assertEqual(circe_art.command(self.memory, "beta", "(render species goblin)")["image"], generic["image"])
            self.assertEqual(render.call_count, 2)

    def test_bridge_switch_and_timeout_keep_manual_render_available(self):
        first = self.encounter("Alden")
        classifier = decision("individual", "Alden")
        with patch.object(circe_art, "AUTO_SETTINGS", self.auto):
            circe_art.command(self.memory, "alpha", "(auto art off)")
            self.assertNotIn("image", circe_art.auto_art(self.memory, "alpha", *first, [], classifier))
            classifier.assert_not_called()
            circe_art.command(self.memory, "alpha", "(auto art on)")
            with patch.object(circe_art, "render_image", side_effect=TimeoutError("queue busy")):
                with self.assertRaises(TimeoutError):
                    circe_art.auto_art(self.memory, "alpha", *first, [], classifier)
            with patch.object(circe_art, "render_image", return_value=PNG) as render:
                self.assertNotIn("image", circe_art.auto_art(self.memory, "alpha", *first, [], classifier))
                render.assert_not_called()
                circe_art.command(self.memory, "alpha", "(auto art off)")
                self.assertIn("image", circe_art.command(self.memory, "alpha", "(render Alden)"))
                render.assert_called_once()

    def test_background_job_exposes_progress_and_delivers_at_most_once(self):
        entered, release = threading.Event(), threading.Event()

        def renderer(*args):
            entered.set()
            if not release.wait(5):
                raise TimeoutError("test release")
            return PNG

        first = self.encounter("Alden")
        jobs = circe_art.AutomaticArtwork()
        with patch.object(circe_art, "AUTO_SETTINGS", self.auto), patch.object(circe_art, "render_image", renderer):
            job = jobs.submit(self.memory, "alpha", *first, [], decision("individual", "Alden"))
            try:
                self.assertTrue(entered.wait(4))
                self.assertEqual(jobs.poll("alpha", job), {"art_state": "rendering", "portrait_name": "Alden"})
                self.assertIsNone(jobs.poll("beta", job))
            finally:
                release.set()
            until = time.monotonic() + 4
            while time.monotonic() < until:
                result = jobs.poll("alpha", job)
                if result and result["art_state"] == "ready":
                    break
                time.sleep(0.01)
            self.assertEqual(result["art_state"], "ready")
            self.assertIn("image", result)
            self.assertIsNone(jobs.poll("alpha", job))

    def test_background_timeout_is_reported_without_attaching_an_image(self):
        first = self.encounter("Alden")
        jobs = circe_art.AutomaticArtwork()
        with patch.object(circe_art, "AUTO_SETTINGS", self.auto), patch.object(circe_art, "render_image", side_effect=TimeoutError("timeout")):
            job = jobs.submit(self.memory, "alpha", *first, [], decision("individual", "Alden"))
            until = time.monotonic() + 4
            while time.monotonic() < until:
                status = jobs.poll("alpha", job)
                if status and status["art_state"] == "failed":
                    break
                time.sleep(0.01)
            self.assertEqual(status["art_state"], "failed")
            self.assertIn("render NAME", status["art_error"])
            self.assertNotIn("image", status)

    def test_status_poll_bypasses_gameplay_lock(self):
        payload = json.dumps({"actor": "Test", "hp": 1, "maxHp": 2, "potions": 0, "campaign": "alpha",
                              "action": "auto-art", "job_id": "job"}).encode()
        handler = object.__new__(circe_bridge.TesterHandler)
        handler.headers = Message()
        handler.headers["Content-Type"] = "application/json"
        handler.headers["Content-Length"] = str(len(payload))
        handler.rfile = io.BytesIO(payload)
        handler.allowed = Mock(return_value=True)
        handler.send_result = Mock()
        handler.server = Mock()
        handler.server.command_lock.acquire.side_effect = AssertionError("gameplay lock was used")
        with patch.object(circe_bridge.ARTWORK, "poll", return_value={"art_state": "pending"}):
            handler.do_POST()
        handler.send_result.assert_called_once_with({"art_state": "pending"})
