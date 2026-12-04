# SPDX-License-Identifier: AGPL-3.0-only
import io
import os
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from functools import partial
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Python"))
import circe_bridge
from lore_library import DEFAULT_ROOT, LoreLibrary


class PathConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.config = self.root / "circe-paths.json"
        self.legacy = self.root / "Legacy Vault"
        self.stack.enter_context(patch.dict(os.environ, {}, clear=True))
        self.stack.enter_context(patch.object(circe_bridge, "PATH_SETTINGS", self.config))
        self.stack.enter_context(patch.object(circe_bridge, "LEGACY_VAULT", self.legacy))

    def make_vault(self, vault):
        paths = vault / "Player", vault / "GM"
        for path in paths:
            path.mkdir(parents=True)
        return paths

    def test_existing_default_remains_available(self):
        with self.assertRaisesRegex(OSError, "CIRCE_OBSIDIAN_VAULT"):
            circe_bridge.export_paths()
        expected = self.make_vault(self.legacy)
        self.assertEqual(circe_bridge.export_paths(), expected)

    def test_portable_config_and_blank_section_overrides(self):
        self.make_vault(self.legacy)
        expected = self.make_vault(self.root / "Portable Vault")
        self.config.write_text('{"obsidian_vault": "Portable Vault"}', encoding="utf-8-sig")
        os.environ.update(CIRCE_PLAYER_VAULT="", CIRCE_GM_VAULT="  ")
        self.assertEqual(circe_bridge.export_paths(), expected)

    def test_environment_takes_precedence_over_local_config(self):
        self.config.write_text('{"obsidian_vault": "Unused"}', encoding="utf-8")
        vault = self.root / "Environment Vault"
        _, gm = self.make_vault(vault)
        player = self.root / "Custom Player"
        player.mkdir()
        os.environ.update(CIRCE_OBSIDIAN_VAULT=str(vault), CIRCE_PLAYER_VAULT=str(player))
        self.assertEqual(circe_bridge.export_paths(), (player, gm))

    def test_invalid_config_reports_error_even_with_existing_default(self):
        self.make_vault(self.legacy)
        self.config.write_text("invalid JSON", encoding="utf-8")
        with self.assertRaisesRegex(OSError, "Could not read"):
            circe_bridge.export_paths()

    def test_bridge_uses_pdf_folder_environment_override(self):
        self.make_vault(self.legacy)
        pdfs = self.root / "Local PDF Library"
        pdfs.mkdir()
        os.environ["CIRCE_PDF_FOLDER"] = str(pdfs)
        self.stack.enter_context(patch.object(circe_bridge, "MEMORY", None))
        self.stack.enter_context(patch.object(circe_bridge, "LORE", None))
        self.stack.enter_context(patch.object(circe_bridge, "BridgeServer"))
        self.stack.enter_context(patch.object(circe_bridge, "CampaignMemory"))
        self.stack.enter_context(patch.object(circe_bridge, "LoreLibrary", partial(LoreLibrary, base=self.root)))
        self.stack.enter_context(patch.object(LoreLibrary, "start"))
        with redirect_stdout(io.StringIO()):
            circe_bridge.main()
        self.assertIsInstance(circe_bridge.LORE, LoreLibrary)
        self.assertEqual(circe_bridge.LORE.root, pdfs)

    def test_blank_pdf_folder_uses_default(self):
        os.environ["CIRCE_PDF_FOLDER"] = ""
        self.assertEqual(LoreLibrary(base=self.root).root, DEFAULT_ROOT.resolve())
