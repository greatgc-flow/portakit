"""Drift checks for published current policy and independent compatibility."""
import ast
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest
from unittest import mock

import support as fixtures

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bounded_process as bounded
import build_aegis_package as aegis
import csv_operator_smoke as smoke
import my_toolkit as kit
import sync_ci_policy as ci
import sync_policy_docs as docs
import live_smoke_policy as live
import office_evidence_format as office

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
        # Match reserved fragments even inside templates and paths. The core
        # owns the spellings. Fixtures and generated standalone Aegis are separate.
        reserved_prefix = core.INSTALLER_TEMP_PREFIX
        default_root = re.escape(core.DEFAULT_ROOT)
        paths = [path for path in (ROOT / "scripts").rglob("*")
                 if path.suffix in (".py", ".ps1", ".cmd")]
        paths += list((ROOT / ".github" / "workflows").glob("*.yml"))
        for path in paths:
            source = path.read_text(encoding="utf-8-sig")
            if path.suffix == ".py":
                literals = [node.value for node in ast.walk(ast.parse(source))
                            if isinstance(node, ast.Constant) and isinstance(node.value, str)]
                observed = {value for value in literals if reserved_prefix in value
                            or core.CATALOG_NAME in value or value == core.DEFAULT_ROOT
                            or value.endswith(core.INSTALLER_BACKUP_SUFFIX)}
            else:
                pattern = (rf"(?i){re.escape(reserved_prefix)}|{re.escape(core.CATALOG_NAME)}|"
                           rf"['\"](?:{default_root}|[^'\"\r\n]*{re.escape(core.INSTALLER_BACKUP_SUFFIX)})['\"]|"
                           rf"(?m:\b(?:join-path|combine)\b[^\r\n]*\s{default_root}\b)")
                observed = set(re.findall(pattern, source))
                if path.name in ("aegis-tests.yml", "live-windows-smoke.yml"):
                    # These CI path filters refer to the repository catalog itself.
                    source = source.replace(f"      - {core.CATALOG_NAME}\n", "")
                    observed = set(re.findall(pattern, source))
            with self.subTest(path=path.name):
                self.assertEqual(observed, set())

    def test_office_powershell_protocol_is_current(self):
        result = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" /
                                "office_evidence_format.py"), "--check"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_aegis_generated_runtime_and_verification_values_are_current(self):
        generated = aegis.generated_files(aegis.BASE, aegis.release_version())
        for path, expected in generated.items():
            with self.subTest(path=path.name):
                self.assertEqual(path.read_bytes(), expected)

    def test_sd_version_exception_belongs_to_the_exact_reviewed_asset(self):
        pins = core.load_catalog(core.DEFAULT_CATALOG)
        sd = pins["sd"]
        self.assertEqual(live.observed_version(sd), "1.0.0")
        for key, value in (("url", "https://example.invalid/sd.zip"),
                           ("sha256", "a" * 64), ("version", "99.98.97")):
            with self.subTest(key=key):
                changed = dict(sd, **{key: value})
                self.assertEqual(live.observed_version(changed), changed["version"])

    def test_live_smoke_property_names_match_policy_keys_exactly(self):
        # ConvertFrom-Json -AsHashtable is case-sensitive: a wrong-case
        # property silently reads $null in the workflow.
        pins = core.load_catalog(core.DEFAULT_CATALOG)
        import toolsets
        categories, profiles = toolsets.load_manifest(toolsets.MANIFEST, pins)
        smoke = live.scenarios(pins, categories, profiles)
        item_keys = {key for name, items in smoke.items() if name != "office"
                     for item in items for key in item}
        allowed = {"smoke": set(smoke), "office": set(smoke["office"]),
                   **dict.fromkeys(("pin", "tool", "item", "wm", "newBins"), item_keys)}
        source = (ROOT / ci.LIVE_WORKFLOW).read_text(encoding="utf-8")
        used = re.findall(r"\$(" + "|".join(allowed) + r")\.(\w+)\b", source)
        self.assertTrue(used)
        for variable, key in used:
            with self.subTest(variable=variable, key=key):
                # Count is the PowerShell array property, not a policy key.
                self.assertIn(key, allowed[variable] | {"Count"})

    def test_live_smoke_checks_actual_files_and_command_output(self):
        source = (ROOT / ci.LIVE_WORKFLOW).read_text(encoding="utf-8")
        for observation in (
            "Test-Path -LiteralPath $exe -PathType Leaf",
            "Invoke-WebRequest -Uri $pin.Url",
            "Get-FileHash -LiteralPath $assetPath -Algorithm SHA256",
            "Get-ChildItem -LiteralPath $folder -Filter $tool.Exe",
            "& $bins[0].FullName --version",
            "$observedVersion.Contains($tool.ExpectedVersion)",
            "[IO.File]::ReadAllBytes($installed[0].FullName)",
            "& $installed[0].FullName -i json",
            "& $installed[0].FullName --icsv --ojson",
            "& $installed[0].FullName @versionArgs",
            "scripts/WinMerge-RuntimeSmoke.ps1') -WinMergeExe $wmExe",
            "scripts/verify_office_evidence.py --zip $oneRunZip",
        ):
            with self.subTest(observation=observation):
                self.assertIn(observation, source)

    def test_audited_manifest_shape_is_deliberately_reviewed(self):
        # Inventory views derive their counts. Freeze the reviewed manifests in
        # this independent fixture so an accidental deletion still fails.
        pins, categories, profiles, _ = kit.inventory()
        self.assertEqual(set(pins), {
            "notepad++", "winmerge", "jq", "ripgrep", "fd", "fzf", "bat", "sd",
            "yq", "delta", "hyperfine", "7zr", "7zip", "everything", "grepwin",
            "miller", "dasel", "tcpview", "psping", "aegis",
        })
        self.assertEqual(len(categories), 10)
        self.assertEqual(sum(not row.get("legacy") for row in profiles.values()), 12)
        self.assertEqual(docs.aegis_layout.LAUNCHER, "Start-Aegis.cmd")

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
        self.assertEqual((core.PLUGIN_STAGE_PREFIX, core.PLUGIN_ARCHIVE_PREFIX,
                          core.recommended_download_name("demo", 0)),
                         (".portakit-plugin-stage-", ".portakit-plugin-archive-",
                          ".portakit-dl-demo-rec-0.tmp"))
        self.assertEqual((core.backup_name("demo"), core.download_name("demo"),
                          core.INSTALLER_STAGE_TEMPLATE.format("demo"),
                          core.state_temp_name("nonce"), core.INSTALLER_TEMP_GLOB),
                         ("demo.old", ".portakit-dl-demo.tmp", ".portakit-stage-demo.tmp",
                          ".portakit-state.nonce.tmp", ".portakit-*.tmp"))
        self.root.mkdir(exist_ok=True)
        (self.root / ".portakit-state.json").write_text(
            json.dumps({"demo": {"version": "1", "dest": "demo"}}), encoding="utf-8")
        self.assertEqual(core.read_state(self.root), {"demo": {"version": "1", "dest": "demo"}})

    def test_sfx_trust_gate_executable_matches_discovery_table(self):
        # The core trust gate stays self-contained (no sibling-module import);
        # the discovery table must still name the same 7zr executable.
        import tool_executables
        self.assertEqual((core.SFX_PREREQUISITE_EXE, core.SFX_PREREQUISITE_ID), ("7zr.exe", "7zr"))
        self.assertEqual(tool_executables.EXECUTABLES[core.SFX_PREREQUISITE_ID],
                         core.SFX_PREREQUISITE_EXE)
        self.assertNotRegex((ROOT / "portakit.py").read_text(encoding="utf-8"),
                            r"(?m)^\s*(?:from|import)\s+tool_executables\b")

    def test_safety_cap_values_are_frozen(self):
        # A deliberate literal fixture: docs and errors derive from these caps,
        # so relaxing one must take an explicit, reviewable edit here.
        self.assertEqual(
            (office.MANIFEST, office.RESULTS, office.SIDECAR_SUFFIX, office.STATUSES),
            ("manifest.json", "results.csv", ".sha256.txt", {0: "PASS", 1: "FAIL", 2: "NOT_VERIFIED"}))
        self.assertEqual(office.COMPARISON_SECONDS, (10, 120, 600))
        self.assertEqual(aegis.VERIFICATION_ITERATIONS, (1, 3, 10))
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
