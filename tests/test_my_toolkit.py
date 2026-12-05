"""Windows/offline regression for personal kit creation and safe composition.

No network access, vendor executables, UAC, registry, services or drivers.
"""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import stat
from types import SimpleNamespace
import tempfile
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("portakit_my_toolkit",
                                              REPO / "scripts" / "my_toolkit.py")
kit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(kit)


class KitTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(folder) / "apps"
        self.saved = Path(folder) / "personal.json"
        self.pins, self.categories, self.profiles, self.known = kit.inventory()

    def make(self, *ids):
        return kit.make_kit("my-kit", list(ids), self.pins, self.known)

    def save(self, data):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            kit.save_new(data, self.saved)
        self.assertEqual(output.getvalue(), self.saved.with_suffix(".log").read_text("utf-8"))
        return output.getvalue()

    def run_command(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = kit.run(argv)
        return result, out.getvalue(), err.getvalue()

    def test_make_kit_rejects_malformed_direct_selection_before_side_effects(self):
        """Guard direct API consumers, not just the validated CLI selectors."""
        bad = (None, "jq", 3, {}, ["jq", None], [["jq"]], ["absent"],
               ["jq", "jq"], ["jq"] * 257)
        for selected in bad:
            with self.subTest(selected=str(selected)[:48]):
                with self.assertRaises(kit.KitError):
                    kit.make_kit("valid-kit", selected, self.pins, self.known)
                self.assertFalse(self.saved.exists())
                self.assertFalse(self.saved.with_suffix(".log").exists())
                self.assertFalse(self.root.exists())

    def test_make_kit_preserves_in_memory_empty_and_canonicalizes_tuple(self):
        """Empty models remain inspectable; valid persisted data uses JSON lists."""
        preview = kit.make_kit("preview", [], self.pins, self.known)
        self.assertEqual(preview["tools"], [])
        self.assertEqual(preview["lockedPins"], {})
        pair = ("jq", "cmd")
        built = kit.make_kit("tuple-source", pair, self.pins, self.known)
        self.assertIsInstance(built["tools"], list)
        self.assertEqual(built["tools"], ["jq", "cmd"])
        self.assertEqual(built["osBuiltins"], ["cmd"])
        self.save(built)
        self.assertEqual(kit.read_kit(self.saved, self.pins, self.known), built)

    def test_all_tools_available_for_selection_but_not_for_install(self):
        register = kit.json_file(kit.CANDIDATES)
        intake = kit.json_file(kit.INTAKE)
        expected = {"PINNED_CATALOG": set(self.pins), "OS_BUILTIN": set(),
                    "RESEARCH_ONLY": set()}
        for row in register["tools"]:
            expected[row["admission"]].add(row["id"])
        expected["RESEARCH_ONLY"].update(
            row["id"] for row in intake["records"]
            if row["stage"] == "NEW_RESEARCH_ONLY" and row["id"] not in self.pins)
        for state, ids in expected.items():
            self.assertEqual({ident for ident, row in self.known.items()
                              if row["admission"] == state}, ids)
        self.assertIn("secs4net", self.known)
        self.assertIn("duckdb-cli", self.known)
        self.assertIn("nats-server", self.known)

    def test_profile_category_and_individual_candidate_dedup(self):
        ids = kit.requested_ids(["duckdb-cli", "jq", "duckdb-cli", "cmd"],
                                ["essentials", "essentials"], [], ["winmerge"],
                                self.pins, self.categories, self.profiles, self.known)
        self.assertEqual(ids, ["notepad++", "jq", "duckdb-cli", "cmd"])
        k = kit.make_kit("portable01", ids, self.pins, self.known)
        self.assertEqual(list(k["lockedPins"]), ["notepad++", "jq"])
        self.assertEqual(k["researchOnly"], ["duckdb-cli"])
        self.assertEqual(k["osBuiltins"], ["cmd"])

    def test_category_selects_only_pinned_tools(self):
        ids = kit.requested_ids([], [], ["network", "text"], [],
                                self.pins, self.categories, self.profiles, self.known)
        self.assertEqual(ids, ["tcpview", "psping", "notepad++", "ripgrep", "bat", "sd", "grepwin"])
        self.assertNotIn("tcping", ids)

    def test_7zip_prerequisite_order_corrected_when_both_selected(self):
        ids = kit.requested_ids(["7zip", "7zr"], [], [], [],
                                self.pins, self.categories, self.profiles, self.known)
        self.assertEqual(ids, ["7zr", "7zip"])
        p = kit.create_plan(kit.make_kit("sample", ids, self.pins, self.known), self.root)
        kit.check_prerequisite(self.make("7zr", "7zip"), p)

    def test_7zip_alone_accepts_matching_installed_prerequisite(self):
        k = self.make("7zip")
        plan = kit.create_plan(k, self.root)
        pin = self.pins["7zr"]
        (self.root / pin["dest"]).mkdir(parents=True)
        (self.root / pin["dest"] / "7zr.exe").write_bytes(b"MZ")
        (self.root / ".portakit-state.json").write_text(json.dumps(
            {"7zr": {key: pin[key] for key in ("version", "sha256", "dest")}}), encoding="utf-8")
        kit.check_prerequisite(k, plan)

    def test_7zip_alone_requires_managed_prerequisite(self):
        k = self.make("7zip")
        plan = kit.create_plan(k, self.root)
        with self.assertRaisesRegex(kit.KitError, "7zr"):
            kit.check_prerequisite(k, plan)
        self.assertFalse(self.root.exists())

    def test_create_save_and_read_without_touching_install_root(self):
        data = self.make("jq", "duckdb-cli", "cmd")
        output = self.save(data)
        self.assertIn("NO INSTALL / NO NETWORK", output)
        self.assertEqual(kit.read_kit(self.saved, self.pins, self.known), data)
        self.assertFalse(self.root.exists())

    def test_no_overwrite_and_bad_file_refused(self):
        data = self.make("jq")
        self.save(data)
        with self.assertRaisesRegex(kit.KitError, "already exists"):
            kit.save_new(data, self.saved)
        contents = json.loads(self.saved.read_text(encoding="utf-8"))
        contents["unexpected"] = "install-me"
        self.saved.write_text(json.dumps(contents), encoding="utf-8")
        with self.assertRaisesRegex(kit.KitError, "schema"):
            kit.read_kit(self.saved, self.pins, self.known)

    def test_json_import_is_bounded_with_inclusive_one_mib_limit(self):
        """Current small profiles pass; an oversized imported file fails."""
        data = self.make("jq", "cmd")
        original = json.dumps(data).encode("utf-8")
        self.assertLess(len(original), kit.MAX_DECLARATIVE_JSON_BYTES)
        exact_limit = original + b" " * (
            kit.MAX_DECLARATIVE_JSON_BYTES - len(original))
        self.saved.write_bytes(exact_limit)
        self.assertEqual(kit.read_kit(self.saved, self.pins, self.known), data)
        self.saved.write_bytes(exact_limit + b" ")
        before = self.saved.read_bytes()
        with self.assertRaisesRegex(kit.KitError, "JSON exceeds 1 MiB"):
            kit.read_kit(self.saved, self.pins, self.known)
        self.assertEqual(self.saved.read_bytes(), before)
        self.assertFalse(self.root.exists())

    def test_deep_json_import_rejected_without_raw_traceback(self):
        """Parser depth behavior differs by Python; both must raise KitError."""
        self.saved.write_text("[" * 2000 + "0" + "]" * 2000,
                              encoding="utf-8")
        before = self.saved.read_bytes()
        with self.assertRaises(kit.KitError):
            kit.read_kit(self.saved, self.pins, self.known)
        self.assertEqual(self.saved.read_bytes(), before)
        self.assertFalse(self.root.exists())

    def test_nonregular_json_input_is_rejected_before_open(self):
        """Do not open a blocking pipe/device even for a small declared size."""
        data = self.make("jq")
        self.saved.write_text(json.dumps(data), encoding="utf-8")
        original = self.saved.read_bytes()
        for mode in (stat.S_IFIFO, stat.S_IFCHR, stat.S_IFDIR):
            with self.subTest(mode=mode):
                fake = SimpleNamespace(st_mode=mode, st_size=0)
                with mock.patch.object(Path, "stat", return_value=fake), \
                     mock.patch.object(Path, "open",
                                       side_effect=AssertionError("unsafe open")):
                    with self.assertRaisesRegex(
                            kit.KitError, "must be a regular file"):
                        kit.json_file(self.saved)
        self.assertEqual(self.saved.read_bytes(), original)
        self.assertFalse(self.root.exists())

    def test_replaced_nonregular_handle_refused_before_read(self):
        """Recheck opened file descriptor; reject a post-stat type change."""
        data = self.make("jq")
        self.saved.write_text(json.dumps(data), encoding="utf-8")
        original = self.saved.read_bytes()
        fake = SimpleNamespace(st_mode=stat.S_IFIFO, st_size=0)
        with mock.patch.object(kit.os, "fstat", return_value=fake), \
             mock.patch.object(kit.core, "strict_json_loads",
                               side_effect=AssertionError("unsafe parse")):
            with self.assertRaisesRegex(
                    kit.KitError, "must be a regular file"):
                kit.json_file(self.saved)
        self.assertEqual(self.saved.read_bytes(), original)
        self.assertFalse(self.root.exists())

    def test_saved_kit_duplicate_top_level_key_is_rejected(self):
        data = self.make("jq")
        source = json.dumps(data)
        forged = source.replace('"schemaVersion":',
                                '"schemaVersion": 999, "schemaVersion":', 1)
        self.saved.write_text(forged, encoding="utf-8")
        before = self.saved.read_bytes()
        with self.assertRaisesRegex(kit.KitError, "Duplicate JSON key"):
            kit.read_kit(self.saved, self.pins, self.known)
        self.assertEqual(self.saved.read_bytes(), before)
        self.assertFalse(self.root.exists())

    def test_saved_kit_duplicate_nested_pin_is_rejected(self):
        data = self.make("jq")
        source = json.dumps(data)
        forged = source.replace('"sha256":', '"sha256": "FAKE", "sha256":', 1)
        self.saved.write_text(forged, encoding="utf-8")
        with self.assertRaisesRegex(kit.KitError, "Duplicate JSON key"):
            kit.read_kit(self.saved, self.pins, self.known)
        self.assertFalse(self.root.exists())

    def test_saved_kit_nonfinite_token_is_rejected(self):
        data = self.make("jq")
        text = json.dumps(data).replace('"schemaVersion": 1',
                                        '"schemaVersion": NaN', 1)
        self.saved.write_text(text, encoding="utf-8")
        with self.assertRaisesRegex(kit.KitError, "Nonstandard JSON numeric"):
            kit.read_kit(self.saved, self.pins, self.known)

    def test_saved_kit_nested_plugin_duplicate_rejected(self):
        data = kit.make_kit("my-kit", ["notepad++"], self.pins, self.known,
                            plugins=["compareplus"])
        content = json.dumps(data).replace(
            '"status": "PINNED_METADATA_ONLY"',
            '"status": "RESEARCH_ONLY", "status": "PINNED_METADATA_ONLY"', 1)
        self.saved.write_text(content, encoding="utf-8")
        with self.assertRaisesRegex(kit.KitError, "Duplicate JSON key"):
            kit.read_kit(self.saved, self.pins, self.known)

    def test_save_json_failure_removes_only_own_incomplete_pair(self):
        data = self.make("jq")
        with mock.patch.object(kit.json, "dump",
                               side_effect=OSError("synthetic disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                kit.save_new(data, self.saved)
        self.assertFalse(self.saved.exists())
        self.assertFalse(self.saved.with_suffix(".log").exists())

    def test_save_log_failure_removes_only_own_incomplete_pair(self):
        data = self.make("jq")
        def fail_log(evidence, message):
            evidence.stream.write("incomplete\n")
            evidence.stream.flush()
            raise OSError("synthetic transcript failure")
        with mock.patch.object(kit.sets.Evidence, "emit", new=fail_log):
            with self.assertRaisesRegex(OSError, "transcript failure"):
                kit.save_new(data, self.saved)
        self.assertFalse(self.saved.exists())
        self.assertFalse(self.saved.with_suffix(".log").exists())

    def test_save_concurrent_foreign_kit_not_deleted(self):
        data = self.make("jq")
        original_init = kit.sets.Evidence.__init__
        def collide(evidence, path):
            self.saved.write_bytes(b"ANOTHER-USER\n")
            original_init(evidence, path)
        with mock.patch.object(kit.sets.Evidence, "__init__", new=collide):
            with self.assertRaises(FileExistsError):
                kit.save_new(data, self.saved)
        self.assertEqual(self.saved.read_bytes(), b"ANOTHER-USER\n")
        self.assertFalse(self.saved.with_suffix(".log").exists())

    def test_save_replaced_kit_not_deleted_during_log_failure(self):
        data = self.make("jq")
        def replace_then_fail(evidence, message):
            self.saved.unlink()
            self.saved.write_bytes(b"NEW-OWNER\n")
            raise OSError("synthetic log failure")
        with mock.patch.object(kit.sets.Evidence, "emit",
                               new=replace_then_fail):
            with self.assertRaisesRegex(OSError, "log failure"):
                kit.save_new(data, self.saved)
        self.assertEqual(self.saved.read_bytes(), b"NEW-OWNER\n")
        self.assertFalse(self.saved.with_suffix(".log").exists())

    def test_locked_pin_drift_denied_even_when_current_catalog_has_pin(self):
        data = self.make("jq")
        data["lockedPins"]["jq"]["sha256"] = "0" * 64
        self.saved.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(kit.KitError, "PIN_CHANGED"):
            kit.read_kit(self.saved, self.pins, self.known)

    def test_stale_or_fake_tool_id_and_duplicate_rejected(self):
        with self.assertRaisesRegex(kit.KitError, "Unknown tool"):
            kit.requested_ids(["fake-tool"], [], [], [], self.pins,
                              self.categories, self.profiles, self.known)
        with self.assertRaisesRegex(kit.KitError, "Empty selection"):
            kit.requested_ids([], [], [], [], self.pins,
                              self.categories, self.profiles, self.known)
        with self.assertRaisesRegex(kit.KitError, "name"):
            kit.make_kit("../escape", ["jq"], self.pins, self.known)
        data = self.make("jq")
        data["tools"].append("jq")
        self.saved.write_text(json.dumps(data))
        with self.assertRaisesRegex(kit.KitError, "duplicated"):
            kit.read_kit(self.saved, self.pins, self.known)

    def test_plan_with_pending_and_builtin_is_read_only(self):
        self.save(self.make("jq", "duckdb-cli", "cmd"))
        code, out, err = self.run_command(["plan", "--kit", str(self.saved),
                                           "--root", str(self.root)])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("jq\tinstall", out)
        self.assertIn("duckdb-cli\tRESEARCH_ONLY", out)
        self.assertIn("cmd\tOS_BUILTIN", out)
        self.assertFalse(self.root.exists())

    def test_build_requires_consent_and_rejects_pending_before_install(self):
        self.save(self.make("jq", "duckdb-cli"))
        base = ["build", "--kit", str(self.saved), "--root", str(self.root)]
        with mock.patch.object(kit.sets, "apply") as installer:
            no, _, error = self.run_command(base)
            self.assertEqual(no, 1)
            self.assertIn("--yes", error)
            blocked, _, error = self.run_command(base + ["--yes"])
            self.assertEqual(blocked, 1)
            self.assertIn("Research-only", error)
            installer.assert_not_called()
        self.assertFalse(self.root.exists())

    def test_partial_explicit_build_only_installable_pin_and_offline_pass_through(self):
        self.save(self.make("jq", "duckdb-cli", "cmd"))
        arguments = ["build", "--kit", str(self.saved), "--root", str(self.root),
                     "--yes", "--skip-pending", "--offline-dir", str(self.root / "source")]
        with mock.patch.object(kit.sets, "apply",
                               return_value={"failed": None, "installed": [], "skipped": []}) as install:
            code, stdout, stderr = self.run_command(arguments)
        self.assertEqual((code, stderr), (0, ""))
        plan, recommended, evidence = install.call_args.args
        self.assertEqual([x["id"] for x in plan["tools"]], ["jq"])
        self.assertEqual(plan["include"], ["jq"])
        self.assertFalse(recommended)
        self.assertEqual(install.call_args.kwargs["offline_dir"], str(self.root / "source"))
        self.assertFalse(self.root.exists())

    def test_build_rejects_empty_offline_dir(self):
        for identifier in ("jq", "cmd"):
            with self.subTest(identifier=identifier):
                self.saved.write_text(json.dumps(self.make(identifier)))
                log = self.saved.parent / (identifier + "-empty-offline.log")
                with mock.patch.object(kit.sets, "verify_offline_assets", return_value={}), \
                     mock.patch.object(kit.sets, "run_core_child",
                                       return_value=SimpleNamespace(
                                           returncode=1, stdout="", stderr="")) as child:
                    code, _, error = self.run_command([
                        "build", "--kit", str(self.saved), "--root", str(self.root),
                        "--yes", "--log-file", str(log), "--offline-dir", ""])
                self.assertEqual(code, 1)
                self.assertRegex(error, "[Oo]ffline.*empty")
                child.assert_not_called()
                self.assertFalse(log.exists())
                self.assertFalse(self.root.exists())

    def test_builtin_only_is_no_op_with_matching_evidence(self):
        self.save(self.make("cmd"))
        evidence = self.saved.parent / "noop.log"
        code, out, err = self.run_command(["build", "--kit", str(self.saved),
                                            "--root", str(self.root), "--yes",
                                            "--log-file", str(evidence)])
        self.assertEqual((code, err), (0, ""))
        self.assertIn("NO_OP", out)
        self.assertEqual(out, evidence.read_text(encoding="utf-8"))
        self.assertFalse(self.root.exists())

    def test_create_cli_and_inventory_default_filter(self):
        code, output, error = self.run_command(["list"])
        self.assertEqual((code, error), (0, ""))
        self.assertIn("TOTAL: " + str(len(self.pins)), output)
        code, output, error = self.run_command(["list", "--all", "--category", "network"])
        self.assertEqual((code, error), (0, ""))
        self.assertIn("tcping\tRESEARCH_ONLY", output)
        code, output, error = self.run_command(
            ["create", "--name", "my-team", "--out", str(self.saved),
             "--tool", "jq", "--tool", "duckdb-cli", "--preset", "minimal"])
        self.assertEqual((code, error), (0, ""))
        self.assertIn("CREATED:", output)
        saved = kit.read_kit(self.saved, self.pins, self.known)
        self.assertEqual(saved["tools"], ["notepad++", "winmerge", "jq", "duckdb-cli"])


if __name__ == "__main__":
    unittest.main()
