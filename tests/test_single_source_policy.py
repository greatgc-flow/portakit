"""Drift checks for published current policy and independent compatibility."""
import ast
import json
from pathlib import Path
import re
import sys
import unittest
from unittest import mock

import support as fixtures

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bounded_process as bounded
import csv_operator_smoke as smoke
import my_toolkit as kit
import sync_ci_policy as ci
import sync_policy_docs as docs

core = fixtures.pk
ROOT = docs.REPO


class PublishedPolicyTests(unittest.TestCase):
    def test_policy_docs_are_current(self):
        for path, expected in docs.generated_docs():
            with self.subTest(path=path.name):
                self.assertEqual(path.read_text(encoding="utf-8"), expected)

    def test_workflows_embed_current_ci_policy(self):
        for path, expected in ci.generated_workflows():
            with self.subTest(path=path.name):
                self.assertEqual(path.read_text(encoding="utf-8"), expected)

    def test_layout_literals_stay_in_the_core_contract(self):
        reserved = ("catalog.json", core.STATE_NAME, core.ROOT_LOCK_NAME,
                    core.TOOLSET_LOCK_NAME, core.PLUGIN_STATE_NAME, core.EVIDENCE_DIR)
        paths = list((ROOT / "scripts").rglob("*.py"))
        paths += [ROOT / "scripts" / "Run-WinMerge-Office4.ps1"]
        paths += list((ROOT / ".github" / "workflows").glob("*.yml"))
        for path in paths:
            source = path.read_text(encoding="utf-8-sig")
            if path.suffix == ".py":
                literals = [str(node.value) for node in ast.walk(ast.parse(source))
                            if isinstance(node, ast.Constant) and isinstance(node.value, str)]
                observed = {value for value in literals
                            if value in reserved or value == core.DEFAULT_ROOT or
                            value.startswith((core.INSTALLER_STAGE_PREFIX,
                                              core.INSTALLER_TEMP_PREFIX + "dl-"))}
            else:
                observed = {value for value in (*reserved, core.DEFAULT_ROOT)
                            if re.search(rf"""['"]{re.escape(value)}['"]""", source)}
            with self.subTest(path=path.name):
                self.assertEqual(observed, set())

    def test_csv_capture_uses_shared_policy_and_labels_use_selected_evidence(self):
        self.assertEqual(smoke.MAX_CAPTURE, bounded.MAX_CAPTURE)
        tree = ast.parse((ROOT / "scripts" / "csv_operator_smoke.py").read_text(encoding="utf-8"))
        timeouts = [kw.value for node in ast.walk(tree) if isinstance(node, ast.Call)
                    for kw in node.keywords if kw.arg == "timeout"]
        self.assertEqual(sum(isinstance(value, ast.Attribute) and
                             ast.unparse(value) == "bounded.CLEANUP_TIMEOUT_SECONDS"
                             for value in timeouts), 5)
        self.assertFalse(any(isinstance(value, ast.Constant) for value in timeouts))
        with mock.patch.object(smoke.xan_source, "official_record",
                               return_value={"version": "99.98.97"}):
            self.assertIn("xan 99.98.97", "\n".join(smoke.sample_lines(2)))

    def test_new_catalog_id_changes_generated_inventory_without_new_annotation(self):
        core = kit.core
        pins, categories, profiles, known = kit.inventory()
        added = "synthetic-new-pin"
        pins = dict(pins, **{added: {"id": added}})
        categories = dict(categories)
        group = next(iter(categories))
        categories[group] = dict(categories[group], tools=[*categories[group]["tools"], added])
        with mock.patch.object(core, "load_catalog", return_value=pins), \
                mock.patch.object(kit.sets, "load_manifest", return_value=(categories, profiles)):
            text = docs.blocks()["inventory"]
            _, _, _, observed = kit.inventory()
        self.assertEqual(set(observed) - set(known), {added})
        self.assertEqual((observed[added]["primary"], observed[added]["admission"]),
                         (group, "PINNED_CATALOG"))
        self.assertIn(f"**{len(pins)} SHA-pinned installable tools**", text)
        self.assertIn(f"**{len(known) + 1} selectable IDs**", text)


class LegacyManagedLayoutTests(fixtures.Workspace):
    def test_literal_spellings_and_legacy_receipt_read(self):
        # A deliberate external compatibility fixture. These names are
        # resolved from persisted user installations and published commands.
        self.assertEqual((core.DEFAULT_ROOT, core.CATALOG_NAME), ("portable", "catalog.json"))
        self.assertEqual((core.STATE_NAME, core.ROOT_LOCK_NAME, core.TOOLSET_LOCK_NAME,
                          core.PLUGIN_STATE_NAME, core.EVIDENCE_DIR),
                         (".portakit-state.json", ".portakit-lock", ".portakit-toolset-lock",
                          ".portakit-plugin-state.json", ".portakit-evidence"))
        self.assertEqual((core.backup_name("demo"), core.download_name("demo"),
                          core.INSTALLER_STAGE_TEMPLATE.format("demo"),
                          core.state_temp_name("nonce"), core.INSTALLER_TEMP_GLOB),
                         ("demo.old", ".portakit-dl-demo.tmp", ".portakit-stage-demo.tmp",
                          ".portakit-state.nonce.tmp", ".portakit-*.tmp"))
        self.root.mkdir(exist_ok=True)
        (self.root / ".portakit-state.json").write_text(
            json.dumps({"demo": {"version": "1", "dest": "demo"}}), encoding="utf-8")
        self.assertEqual(core.read_state(self.root), {"demo": {"version": "1", "dest": "demo"}})

    def test_safety_cap_values_are_frozen(self):
        # A deliberate literal fixture: docs and errors derive from these caps,
        # so relaxing one must take an explicit, reviewable edit here.
        mib = 1024 * 1024
        self.assertEqual(
            (core.MAX_DOWNLOAD_BYTES, core.DOWNLOAD_TIMEOUT_SECONDS,
             core.MAX_RECOMMENDED_PLUGINS, core.MAX_RECOMMENDED_BUNDLED_PLUGINS,
             core.MAX_ZIP_MEMBERS, core.MAX_ZIP_EXPANDED_BYTES,
             core.MAX_SFX_LISTING_CHARS, core.MAX_SFX_MEMBERS, core.MAX_SFX_EXPANDED_BYTES,
             core.SFX_LIST_TIMEOUT_SECONDS, core.SFX_EXTRACT_TIMEOUT_SECONDS),
            (100 * mib, 60, 8, 20, 4096, 512 * mib, mib, 512, 64 * mib, 30, 60))
        self.assertEqual(
            (bounded.MAX_CAPTURE, bounded.MAX_CAPTURE_OVERRIDE, bounded.CLEANUP_TIMEOUT_SECONDS,
             bounded.DEFAULT_TIMEOUT, bounded.MAX_TIMEOUT),
            (256 * 1024, mib, 2, 600, 3600))

    def test_download_limit_edges_and_error_use_the_same_value(self):
        with mock.patch.object(core, "MAX_DOWNLOAD_BYTES", 3):
            core.check_download_size(2)
            core.check_download_size(3)
            with self.assertRaisesRegex(core.PortakitError, "Download size exceeds 3 bytes"):
                core.check_download_size(4)
