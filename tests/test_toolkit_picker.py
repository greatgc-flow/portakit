"""Headless regression for optional GUI picker; never creates a Tk window.

Works on Windows CI with no display, network, real vendor tools or registry.
"""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "portakit_picker", REPO / "scripts" / "toolkit_picker.py")
picker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(picker)


class PickerTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.saved = Path(self.temp) / "personal.json"
        self.model = picker.PickerModel()

    def test_union_and_mece_partition_is_current_not_hardcoded(self):
        rows = self.model.rows()
        self.assertEqual(len(rows), len(self.model.pins) + 27 + 105)
        self.assertEqual(len({x["id"] for x in rows}), len(rows))
        by_stage = {status: len(self.model.rows(status=status)) for status in
                    ("READY", "OS_ONLY", "RESEARCH_ONLY")}
        self.assertEqual(by_stage, {"READY": len(self.model.pins), "OS_ONLY": 27,
                                    "RESEARCH_ONLY": 105})
        self.assertEqual(set(r["primary"] for r in rows),
                         set(self.model.categories))

    def test_casefold_search_and_domain_search(self):
        found = self.model.rows(search="DuckDB")
        self.assertEqual([x["id"] for x in found], ["duckdb-cli"])
        found = self.model.rows(search="TCP", category="network")
        self.assertIn("tcpview", [x["id"] for x in found])
        self.assertEqual(self.model.rows(search="missing___tool"), [])
        with self.assertRaisesRegex(picker.kit.KitError, "Unknown category"):
            self.model.rows(category="fake")
        with self.assertRaisesRegex(picker.kit.KitError, "Unknown status"):
            self.model.rows(status="INSTALL_ME")

    def test_profile_filter_is_read_only_and_matches_known_pinned_scope(self):
        """Profile filtering browses an existing group; it does not add it."""
        self.model.add(["jq", "duckdb-cli", "cmd", "ripgrep"])
        before = self.model.draft("unchanged")
        filtered = self.model.rows(profile="essentials")
        self.assertEqual({row["id"] for row in filtered},
                         {"notepad++", "winmerge", "jq"})
        self.assertTrue(all(row["status"] == "READY" for row in filtered))
        self.assertEqual([row["id"] for row in self.model.rows(
            profile="essentials", selected_only=True)], ["jq"])
        self.assertEqual([row["id"] for row in self.model.rows(
            profile="essentials", status="READY", search="JQ")], ["jq"])
        self.assertEqual(self.model.rows(
            profile="essentials", category="network"), [])
        self.assertEqual(self.model.rows(
            profile="essentials", status="RESEARCH_ONLY"), [])
        # The legacy NW alias has no pinned IDs; an empty filter is valid.
        self.assertEqual(self.model.rows(profile="nw"), [])
        self.assertEqual(self.model.draft("unchanged"), before)
        self.assertFalse(self.saved.exists())

    def test_profile_filter_refuses_bad_types_without_mutation(self):
        self.model.add(["jq", "duckdb-cli"])
        before = self.model.draft("unchanged")
        for bad in (None, [], {}, ["essentials"], 1, True, "nonexistent"):
            with self.subTest(profile=repr(bad)):
                with self.assertRaisesRegex(picker.kit.KitError,
                                            "Unknown preset filter"):
                    self.model.rows(profile=bad)
                self.assertEqual(self.model.draft("unchanged"), before)
        self.assertFalse(self.saved.exists())

    def test_profile_filter_preserves_imported_pending_consent(self):
        self.model.add(["jq"])
        self.model.frozen_pending.add("jq")
        rows = self.model.rows(profile="essentials", selected_only=True)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["locked_pending"])
        self.assertEqual(rows[0]["status"], "RESEARCH_ONLY")
        self.assertEqual(self.model.rows(profile="essentials",
                                         selected_only=True, status="READY"), [])
        self.assertEqual(self.model.selected, ["jq"])
        self.assertFalse(self.saved.exists())

    def test_profile_filter_is_wired_to_gui_without_install_permissions(self):
        import ast
        source = (REPO / "scripts" / "toolkit_picker.py").read_text("utf-8")
        ast.parse(source)
        self.assertIn('profile_filter = tk.StringVar(value="all")', source)
        self.assertIn('text="Profile (pinned)"', source)
        self.assertIn('profile=profile_filter.get()', source)
        self.assertIn(
            'for var in (search, domain, status, selected_filter, profile_filter)',
            source)
        self.assertNotIn("subprocess.run(", source)
        self.assertNotIn(".apply(", source)

    def test_multiselect_dedup_and_noninstalled_research(self):
        self.model.add(["jq", "jq", "duckdb-cli", "cmd"])
        self.model.add(["jq", "ripgrep"])
        self.assertEqual(self.model.selected, ["jq", "duckdb-cli", "cmd", "ripgrep"])
        self.assertEqual(self.model.summary(),
                         {"selected": 4, "approved": 2, "pending": 1, "os": 1})

    def test_add_preset_and_approved_only(self):
        self.model.add_preset("essentials")
        self.assertEqual(self.model.selected, ["notepad++", "winmerge", "jq"])
        self.model.add_preset("essentials")
        self.assertEqual(len(self.model.selected), 3)
        self.model.set_approved_only()
        self.assertEqual(set(self.model.selected), set(self.model.pins))
        self.assertEqual(self.model.summary()["pending"], 0)
        with self.assertRaisesRegex(picker.kit.KitError, "Unknown preset"):
            self.model.add_preset("no-such-profile")

    def test_remove_clear_empty_and_unknown_rejected(self):
        self.model.add(["jq", "duckdb-cli"])
        self.model.remove(["jq"])
        self.assertEqual(self.model.selected, ["duckdb-cli"])
        with self.assertRaisesRegex(picker.kit.KitError, "Unknown tool"):
            self.model.add(["bogus"])
        with self.assertRaisesRegex(picker.kit.KitError, "Unknown tool"):
            self.model.remove(["bogus"])
        self.model.clear()
        self.assertEqual(self.model.selected, [])
        with self.assertRaisesRegex(picker.kit.KitError, "Select at least one"):
            self.model.draft("empty")

    def test_invalid_selector_types_use_kit_error_without_mutation(self):
        """Unhashable, null, and nontext selectors cannot escape UI boundary."""
        self.model.add(["notepad++", "jq", "cmd"])
        self.model.add_plugin("compareplus")
        original = self.model.draft("preserved")
        invalid = (None, [], {}, ["jq"], 123, True)
        for bad in invalid:
            with self.subTest(value=repr(bad)):
                with self.assertRaisesRegex(picker.kit.KitError, "Unknown tool"):
                    self.model.remove([bad])
                with self.assertRaisesRegex(picker.kit.KitError, "Unknown editor plugin"):
                    self.model.add_plugin(bad)
                with self.assertRaisesRegex(picker.kit.KitError, "Unknown editor plugin"):
                    self.model.remove_plugin(bad)
                with self.assertRaisesRegex(picker.kit.KitError, "Unknown preset"):
                    self.model.add_preset(bad)
                with self.assertRaisesRegex(picker.kit.KitError, "Unknown category"):
                    self.model.rows(category=bad)
                self.assertEqual(self.model.draft("preserved"), original)
        self.assertFalse(self.saved.exists())
        self.assertFalse(self.saved.with_suffix(".log").exists())

    def test_7zip_order_and_existing_builder_inheritance(self):
        self.model.add(["7zip", "7zr"])
        self.assertEqual(self.model.selected, ["7zr", "7zip"])
        data = self.model.draft("zip")
        self.assertEqual(list(data["lockedPins"]), ["7zr", "7zip"])

    def test_preview_json_matches_next_save_and_mirrors_pinned_locks(self):
        """Preview is a pure projection of the exact same JSON save format."""
        self.model.add(["notepad++", "jq", "duckdb-cli", "cmd"])
        self.model.add_plugin("compareplus")
        prior = self.model.draft("inspection")
        with mock.patch.object(self.model, "save",
                               side_effect=AssertionError("unexpected write")):
            with mock.patch.object(
                    picker.readiness, "assess",
                    side_effect=AssertionError("unexpected inspection")):
                payload = self.model.preview_json("inspection")
        self.assertTrue(payload.endswith("\n"))
        self.assertEqual(json.loads(payload), prior)
        self.assertEqual(json.loads(payload)["schemaVersion"], 2)
        self.assertEqual(json.loads(payload)["researchOnly"], ["duckdb-cli"])
        self.assertEqual(json.loads(payload)["osBuiltins"], ["cmd"])
        self.assertIn("jq", json.loads(payload)["lockedPins"])
        self.assertEqual(json.loads(payload)["pluginSelections"][0]["id"],
                         "compareplus")
        self.assertFalse(self.saved.exists())
        self.assertFalse(self.saved.with_suffix(".log").exists())
        with contextlib.redirect_stdout(io.StringIO()):
            self.model.save("inspection", self.saved)
        self.assertEqual(self.saved.read_text(encoding="utf-8"), payload)
        self.assertEqual(self.model.draft("inspection"), prior)

    def test_preview_json_rejects_invalid_name_or_empty_selection_without_writes(self):
        self.model.add(["jq"])
        original = self.model.draft("valid")
        for name in ("", "Invalid Name", None, "x" * 65):
            with self.subTest(name=repr(name)):
                with self.assertRaisesRegex(picker.kit.KitError, "Kit name"):
                    self.model.preview_json(name)
                self.assertEqual(self.model.draft("valid"), original)
        self.model.clear()
        with self.assertRaisesRegex(picker.kit.KitError, "Select at least one"):
            self.model.preview_json("empty")
        self.assertFalse(self.saved.exists())
        self.assertFalse(self.saved.with_suffix(".log").exists())

    def test_preview_json_preserves_imported_research_consent(self):
        """A newer pinned catalog must not turn a saved pending choice READY."""
        self.model.add(["duckdb-cli", "jq"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.model.save("prior", self.saved)
        new_pins = dict(self.model.pins)
        new_pins["duckdb-cli"] = {
            "version": "9.9", "sha256": "a" * 64, "dest": "duckdb-cli"}
        new_known = dict(self.model.known)
        new_known["duckdb-cli"] = dict(new_known["duckdb-cli"],
                                       admission="PINNED_CATALOG")
        later = picker.PickerModel(inventories=(
            new_pins, self.model.categories, self.model.profiles, new_known))
        later.load_existing(self.saved)
        before = later.draft("still-locked")
        rendered = json.loads(later.preview_json("still-locked"))
        self.assertEqual(rendered, before)
        self.assertIn("duckdb-cli", rendered["researchOnly"])
        self.assertNotIn("duckdb-cli", rendered["lockedPins"])
        self.assertEqual(later.draft("still-locked"), before)

    def test_preview_button_source_is_read_only_and_has_no_install_path(self):
        import ast
        source = (REPO / "scripts" / "toolkit_picker.py").read_text("utf-8")
        ast.parse(source)
        self.assertIn("def preview_kit():", source)
        self.assertIn('text="Preview KIT.json (read-only)"', source)
        self.assertIn('viewer.configure(state="disabled")', source)
        self.assertIn('payload = model.preview_json(name.get().strip())', source)
        self.assertNotIn("subprocess.run(", source)
        self.assertNotIn(".apply(", source)

    def test_saved_kit_plan_hint_uses_absolute_cli_and_json_paths(self):
        """A GUI launched outside repo root must still show a runnable hint."""
        relative = Path("portable files") / "한국어 kit.json"
        with contextlib.chdir(self.temp):
            expected = '"{}" plan --kit "{}" --root "{}"'.format(
                REPO / "scripts" / "MyToolkit.cmd",
                Path(self.temp) / relative, Path(self.temp) / picker.kit.core.DEFAULT_ROOT)
            self.assertEqual(picker.saved_kit_plan_command(relative), expected)
            self.assertEqual(picker.saved_kit_plan_command(relative), expected)
            self.assertFalse((Path(self.temp) / relative).exists())
        source = (REPO / "scripts" / "toolkit_picker.py").read_text("utf-8")
        self.assertIn("saved_kit_plan_command(output.get(), inspect_root.get())", source)
        self.assertNotIn("subprocess.run(", source)
        self.assertNotIn(".apply(", source)

    def test_gui_plan_hint_matches_actual_saved_path_outside_repo(self):
        """The printed plan command points to an existing create-only kit."""
        self.model.add(["jq", "cmd"])
        folder = Path(self.temp) / "portable files"
        folder.mkdir()
        destination = folder / "my kit.json"
        with contextlib.chdir(self.temp):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.model.save("my-kit", destination)
            hint = picker.saved_kit_plan_command(destination)
        self.assertEqual(
            hint, '"{}" plan --kit "{}" --root "{}"'.format(
                REPO / "scripts" / "MyToolkit.cmd", destination,
                Path(self.temp) / picker.kit.core.DEFAULT_ROOT))
        self.assertTrue(destination.is_file())
        self.assertIn("CREATED:", output.getvalue())
        self.assertEqual(output.getvalue(),
                         destination.with_suffix(".log").read_text("utf-8"))
        self.assertEqual(
            picker.kit.read_kit(destination, self.model.pins, self.model.known)
            ["tools"], ["jq", "cmd"])

    def test_saved_plan_hint_keeps_managed_root_after_shell_cwd_changes(self):
        """A foreign Command Prompt must inspect the GUI's original managed root."""
        gui_home = Path(self.temp) / "gui home"
        foreign_shell = Path(self.temp) / "other shell"
        gui_home.mkdir()
        foreign_shell.mkdir()
        kit_path = gui_home / "한국어 kit.json"
        self.model.add(["jq", "cmd"])
        with contextlib.chdir(gui_home):
            with contextlib.redirect_stdout(io.StringIO()):
                self.model.save("my-kit", kit_path)
            hint = picker.saved_kit_plan_command(kit_path)
            intended_root = gui_home / picker.kit.core.DEFAULT_ROOT
        with contextlib.chdir(foreign_shell):
            saved = picker.kit.read_kit(
                kit_path, self.model.pins, self.model.known)
            # Existing CLI defaults to the *current shell* CWD, so without
            # --root the same kit would inspect a different managed tree.
            implicit = picker.kit.create_plan(saved, picker.kit.core.DEFAULT_ROOT)
            explicit = picker.kit.create_plan(saved, intended_root)
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                rc = picker.kit.run([
                    "plan", "--kit", str(kit_path),
                    "--root", str(intended_root)])
        self.assertNotEqual(implicit["root"], explicit["root"])
        self.assertEqual(explicit["root"], str(intended_root))
        self.assertEqual(rc, 0)
        self.assertIn("NO CHANGES / NO DOWNLOADS", output.getvalue())
        self.assertEqual(
            hint, '"{}" plan --kit "{}" --root "{}"'.format(
                REPO / "scripts" / "MyToolkit.cmd", kit_path, intended_root))
        self.assertFalse(intended_root.exists())
        self.assertFalse((foreign_shell / picker.kit.core.DEFAULT_ROOT).exists())

    def test_saved_plan_hint_uses_explicit_inspected_root_from_foreign_cwd(self):
        """A user-selected readiness root must survive a later shell CWD."""
        gui_home = Path(self.temp) / "gui home"
        foreign = Path(self.temp) / "foreign"
        custom = gui_home / "관리 대상 tools"
        kit_path = gui_home / "my kit.json"
        gui_home.mkdir()
        foreign.mkdir()
        with contextlib.chdir(gui_home):
            hint = picker.saved_kit_plan_command(kit_path, str(custom))
        with contextlib.chdir(foreign):
            self.assertEqual(
                hint, '"{}" plan --kit "{}" --root "{}"'.format(
                    REPO / "scripts" / "MyToolkit.cmd", kit_path, custom))
            self.assertNotIn(str(foreign / picker.kit.core.DEFAULT_ROOT), hint)
        self.assertFalse(custom.exists())

    def test_readiness_root_ui_is_shared_with_post_save_plan_hint(self):
        """Readiness and saved-kit plan must not read independent root fields."""
        source = (REPO / "scripts" / "toolkit_picker.py").read_text("utf-8")
        self.assertEqual(source.count("inspect_root = tk.StringVar("), 1)
        self.assertIn(
            'inspect_root = tk.StringVar(value=str(Path.cwd() / kit.core.DEFAULT_ROOT))',
            source)
        self.assertIn("ttk.Entry(line, textvariable=inspect_root)", source)
        self.assertIn(
            "saved_kit_plan_command(output.get(), inspect_root.get())", source)
        self.assertNotIn("subprocess.run(", source)
        self.assertNotIn("sets.apply(", source)

    def test_save_creates_json_and_exact_local_console_evidence(self):
        self.model.add(["jq", "duckdb-cli", "cmd"])
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            created = self.model.save("my-kit", self.saved)
        self.assertEqual(created["tools"], ["jq", "duckdb-cli", "cmd"])
        self.assertEqual(stdout.getvalue(),
                         self.saved.with_suffix(".log").read_text(encoding="utf-8"))
        read_back = picker.kit.read_kit(self.saved, self.model.pins,
                                        self.model.known)
        self.assertEqual(read_back, created)
        with self.assertRaisesRegex(picker.kit.KitError, "already exists"):
            self.model.save("my-kit", self.saved)

    def test_gui_action_reports_reparse_import_error_without_losing_choices(self):
        """The GUI must show a core path error instead of an uncaught callback."""
        self.model.add(["jq"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.model.save("original", self.saved)
        old_bytes = self.saved.read_bytes()
        self.model.clear()
        self.model.add(["notepad++"])
        self.model.add_plugin("compareplus")
        before = self.model.draft("chosen")
        refreshed, errors = [], []

        original_check = picker.kit.core.check_links

        def fail_imported_path(path):
            if Path(path) == self.saved:
                raise picker.kit.core.PortakitError(
                    "state", "Reparse path rejected: synthetic import")
            return original_check(path)

        with mock.patch.object(picker.kit.core, "check_links",
                               side_effect=fail_imported_path):
            ok = picker.perform_picker_action(
                lambda: self.model.load_existing(self.saved),
                lambda: refreshed.append(True), errors.append)
        self.assertFalse(ok)
        self.assertEqual(refreshed, [])
        self.assertEqual(errors, ["Reparse path rejected: synthetic import"])
        self.assertEqual(self.model.draft("chosen"), before)
        self.assertEqual(self.saved.read_bytes(), old_bytes)

    def test_gui_action_reports_reparse_save_error_without_files(self):
        """A forbidden destination is visible to the user, never overwritten."""
        self.model.add(["notepad++", "jq"])
        self.model.add_plugin("compareplus")
        before = self.model.draft("chosen")
        output = Path(self.temp) / "blocked.json"
        refreshed, errors = [], []
        original_check = picker.kit.core.check_links

        def fail_output_path(path):
            if Path(path) == output:
                raise picker.kit.core.PortakitError(
                    "state", "Reparse path rejected: synthetic output")
            return original_check(path)

        with mock.patch.object(picker.kit.core, "check_links",
                               side_effect=fail_output_path):
            ok = picker.perform_picker_action(
                lambda: self.model.save("chosen", output),
                lambda: refreshed.append(True), errors.append)
        self.assertFalse(ok)
        self.assertEqual(refreshed, [])
        self.assertEqual(errors, ["Reparse path rejected: synthetic output"])
        self.assertEqual(self.model.draft("chosen"), before)
        self.assertFalse(output.exists())
        self.assertFalse(output.with_suffix(".log").exists())

    def test_gui_action_success_refreshes_without_error(self):
        """The extracted Tk action adapter retains the normal success path."""
        refreshed, errors = [], []
        ok = picker.perform_picker_action(
            lambda: self.model.add(["jq"]),
            lambda: refreshed.append(True), errors.append)
        self.assertTrue(ok)
        self.assertEqual(self.model.selected, ["jq"])
        self.assertEqual(refreshed, [True])
        self.assertEqual(errors, [])
        source = (REPO / "scripts" / "toolkit_picker.py").read_text("utf-8")
        self.assertIn("perform_picker_action(", source)
        self.assertIn("fn, refresh,", source)
        self.assertNotIn("subprocess.run(", source)

    def test_gui_cli_entry_reports_core_path_error(self):
        """Even an inventory-path error during launch returns a clean exit."""
        with mock.patch.object(
                picker, "launch",
                side_effect=picker.kit.core.PortakitError(
                    "state", "Reparse path rejected: synthetic startup")):
            with contextlib.redirect_stderr(io.StringIO()) as stderr:
                self.assertEqual(picker.main(), 1)
        self.assertIn("ERROR: Reparse path rejected: synthetic startup",
                      stderr.getvalue())

    def test_import_tampered_pin_does_not_replace_current_selection(self):
        self.model.add(["jq"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.model.save("my-kit", self.saved)
        self.model.clear()
        self.model.add(["ripgrep"])
        data = json.loads(self.saved.read_text("utf-8"))
        data["lockedPins"]["jq"]["sha256"] = "0" * 64
        self.saved.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(picker.kit.KitError, "PIN_CHANGED"):
            self.model.load_existing(self.saved)
        self.assertEqual(self.model.selected, ["ripgrep"])

    def test_oversized_or_deep_import_preserves_current_gui_choice(self):
        """Bad external kits cannot clear existing tool/plugin selections."""
        self.model.add(["notepad++", "jq"])
        self.model.add_plugin("compareplus")
        before = self.model.draft("still-selected")
        cases = (
            b" " * (picker.kit.MAX_DECLARATIVE_JSON_BYTES + 1),
            ("[" * 2000 + "0" + "]" * 2000).encode("utf-8"),
        )
        for payload in cases:
            with self.subTest(size=len(payload)):
                self.saved.write_bytes(payload)
                with self.assertRaises(picker.kit.KitError):
                    self.model.load_existing(self.saved)
                self.assertEqual(self.model.draft("still-selected"), before)
                self.assertEqual(self.saved.read_bytes(), payload)
                self.assertFalse(self.saved.with_suffix(".log").exists())

    def test_duplicate_json_import_keeps_existing_ui_selection(self):
        self.model.add(["jq"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.model.save("source", self.saved)
        self.model.clear()
        self.model.add(["ripgrep", "cmd"])
        before = self.model.draft("preserved")
        payload = self.saved.read_text(encoding="utf-8")
        self.saved.write_text(
            payload.replace('"lockedPins":', '"lockedPins": {}, "lockedPins":', 1),
            encoding="utf-8")
        with self.assertRaisesRegex(picker.kit.KitError, "Duplicate JSON key"):
            self.model.load_existing(self.saved)
        self.assertEqual(self.model.draft("preserved"), before)
        self.assertFalse((Path(self.temp) / "apps").exists())

    def test_import_pending_frozen_even_if_vendor_later_approved(self):
        self.model.add(["duckdb-cli", "jq"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.model.save("before", self.saved)
        changed = dict(self.model.pins)
        changed["duckdb-cli"] = {"version": "9.9", "sha256": "f" * 64,
                                 "dest": "duckdb-cli"}
        new_known = dict(self.model.known)
        new_known["duckdb-cli"] = {
            "id": "duckdb-cli", "name": "DuckDB CLI",
            "primary": "structured-data", "admission": "PINNED_CATALOG"}
        later = picker.PickerModel(inventories=(
            changed, self.model.categories, self.model.profiles, new_known))
        later.load_existing(self.saved)
        self.assertIn("duckdb-cli", later.frozen_pending)
        self.assertIn("duckdb-cli", later.draft("still-pending")["researchOnly"])
        self.assertNotIn("duckdb-cli", later.draft("still-pending")["lockedPins"])
        later.remove(["duckdb-cli"])
        later.add(["duckdb-cli"])
        self.assertIn("duckdb-cli", later.draft("reselected")["lockedPins"])

    def test_read_only_filter_and_load_have_no_fs_side_effects(self):
        self.model.add(["jq"])
        data = self.model.draft("read-only")
        self.assertEqual(data["lockedPins"]["jq"]["version"],
                         self.model.pins["jq"]["version"])
        self.assertFalse(self.saved.exists())
        self.assertEqual([x["id"] for x in self.model.rows(status="READY")
                          if x["selected"]], ["jq"])

    def test_ui_never_calls_installer_and_does_not_import_tk_until_launch(self):
        import sys
        self.assertNotIn("tkinter", picker.__dict__)
        with mock.patch.object(picker.kit.sets, "apply",
                               side_effect=AssertionError("install unexpectedly invoked")):
            self.model.add(["jq", "duckdb-cli"])
            self.model.draft("safe")
            self.model.rows(status="READY")

    def test_batch_add_fails_without_partial_mutation(self):
        self.model.add(["jq"])
        before = list(self.model.selected)
        with self.assertRaisesRegex(picker.kit.KitError, "Unknown tool"):
            self.model.add(["ripgrep", "not-existing"])
        self.assertEqual(self.model.selected, before)

    def _future_inventory_picker(self, *, pinned=False):
        """Synthetic catalog growth; does not modify any real catalog/pins."""
        source = "jq" if pinned else "cmd"
        known = dict(self.model.known)
        pins = dict(self.model.pins)
        for index in range(260):
            ident = "future{:03d}".format(index)
            known[ident] = dict(known[source], id=ident, name=ident)
            if pinned:
                pins[ident] = dict(pins["jq"], dest=ident)
        return picker.PickerModel(inventories=(
            pins, self.model.categories, self.model.profiles, known))

    def test_future_inventory_limit_rejects_add_and_toggle_atomically(self):
        model = self._future_inventory_picker()
        tools = ["future{:03d}".format(index) for index in range(260)]
        model.add(["jq"])
        model.frozen_pending.add("jq")
        model.add(tools[:255])
        self.assertEqual(len(model.draft("cap")["tools"]), 256)
        before = list(model.selected)
        with self.assertRaisesRegex(picker.kit.KitError,
                                    "at most 256 tools"):
            model.add(tools[255:257])
        self.assertEqual(model.selected, before)
        self.assertEqual(model.frozen_pending, {"jq"})
        with self.assertRaisesRegex(picker.kit.KitError,
                                    "at most 256 tools"):
            model.toggle(["jq", tools[255], tools[256]])
        self.assertEqual(model.selected, before)
        self.assertEqual(model.frozen_pending, {"jq"})
        self.assertEqual(len(model.draft("cap")["tools"]), 256)
        model.toggle(["jq"])
        self.assertNotIn("jq", model.frozen_pending)
        model.add([tools[255]])
        self.assertEqual(len(model.selected), 256)
        self.assertFalse(self.saved.exists())

    def test_oversized_ready_catalog_does_not_clear_existing_kit(self):
        model = self._future_inventory_picker(pinned=True)
        model.add(["notepad++", "duckdb-cli"])
        model.add_plugin("compareplus")
        model.frozen_pending.add("duckdb-cli")
        original = model.draft("unchanged")
        with self.assertRaisesRegex(picker.kit.KitError,
                                    "at most 256 tools"):
            model.set_approved_only()
        self.assertEqual(model.draft("unchanged"), original)
        self.assertEqual(model.selected_plugins, ["compareplus"])
        self.assertEqual(model.frozen_pending, {"duckdb-cli"})
        self.assertFalse(self.saved.exists())

    def test_batch_toggle_preserves_unique_selection(self):
        self.model.add(["jq", "cmd"])
        self.assertEqual(self.model.toggle(["jq", "ripgrep", "ripgrep"]),
                         ["cmd", "ripgrep"])
        self.assertEqual(self.model.toggle(["cmd", "jq"]), ["ripgrep", "jq"])

    def test_batch_toggle_rejects_invalid_ids_atomically(self):
        self.model.add(["jq", "cmd"])
        original = self.model.draft("untouched")
        with self.assertRaisesRegex(picker.kit.KitError, "Unknown tool"):
            self.model.toggle(["jq", "not-an-id"])
        self.assertEqual(self.model.draft("untouched"), original)
        with self.assertRaisesRegex(picker.kit.KitError, "Selections must be a list"):
            self.model.toggle(None)

    def test_keyboard_shortcuts_are_ui_only_and_table_local(self):
        script = (REPO / "scripts" / "toolkit_picker.py").read_text(encoding="utf-8")
        import ast
        ast.parse(script)
        for key in ("<Control-f>", "<Control-s>", "<Control-o>",
                    "<Control-a>", "<space>", "<Return>", "<Delete>", "<Escape>"):
            self.assertIn(key, script)
        self.assertIn('table.bind("<Control-a>"', script)
        self.assertIn('table.bind("<Delete>"', script)
        self.assertIn('root.bind("<Control-f>"', script)
        self.assertIn("focused = table.focus()", script)
        self.assertIn("table.selection_set(*kept)", script)
        self.assertNotIn(".apply(", script)

    def test_wizard_source_has_no_executable_install_branch(self):
        import ast
        script = (REPO / "scripts" / "toolkit_picker.py").read_text(encoding="utf-8")
        ast.parse(script)
        self.assertNotIn("subprocess.run(", script)
        self.assertNotIn("shell=True", script)
        self.assertNotIn(".apply(", script)

    def test_keyboard_toggle_preserves_deterministic_membership(self):
        self.model.add(["jq", "ripgrep"])
        self.assertEqual(self.model.toggle(["jq", "duckdb-cli", "jq"]),
                         ["ripgrep", "duckdb-cli"])
        self.assertEqual(self.model.toggle(["duckdb-cli", "jq"]),
                         ["ripgrep", "jq"])
        self.assertEqual(self.model.toggle([]), ["ripgrep", "jq"])

    def test_invalid_multi_add_is_atomic(self):
        self.model.add(["jq"])
        with self.assertRaisesRegex(picker.kit.KitError, "Unknown tool"):
            self.model.add(["ripgrep", "nonexistent-tool"])
        self.assertEqual(self.model.selected, ["jq"])

    def test_invalid_keyboard_toggle_is_atomic(self):
        self.model.add(["jq", "duckdb-cli"])
        with self.assertRaisesRegex(picker.kit.KitError, "Unknown tool"):
            self.model.toggle(["jq", "bogus"])
        self.assertEqual(self.model.selected, ["jq", "duckdb-cli"])
        with self.assertRaisesRegex(picker.kit.KitError, "Selections must be"):
            self.model.toggle(None)
        self.assertEqual(self.model.selected, ["jq", "duckdb-cli"])

    def test_keyboard_toggle_host_removes_dependent_plugin_choice(self):
        self.model.add(["notepad++", "jq"])
        self.model.add_plugin("compareplus")
        self.assertIn("compareplus", self.model.selected_plugins)
        self.model.toggle(["notepad++"])
        self.assertNotIn("notepad++", self.model.selected)
        self.assertNotIn("compareplus", self.model.selected_plugins)
        self.model.toggle(["notepad++"])
        self.assertIn("notepad++", self.model.selected)
        self.assertNotIn("compareplus", self.model.selected_plugins)

    def test_keyboard_bindings_and_no_ui_install_path(self):
        script = (REPO / "scripts" / "toolkit_picker.py").read_text(encoding="utf-8")
        for binding in ('table.bind("<space>"', 'table.bind("<Return>"',
                        'table.bind("<Control-a>"', 'table.bind("<Delete>"',
                        'table.bind("<Escape>"', 'root.bind("<Control-f>"',
                        'root.bind("<Control-s>"', 'root.bind("<Control-o>"'):
            self.assertIn(binding, script)
        self.assertIn("root.after_idle(search_entry.focus_set)", script)
        self.assertIn("table.selection_set(*kept)", script)
        self.assertIn("table.focus(focused)", script)
        self.assertNotIn("subprocess.run(", script)
        self.assertNotIn(".apply(", script)

    def _load_frozen_plugin_host_from_legacy_v1(self):
        """Valid old v1 kit where a now-pinned plugin host was research-only."""
        self.model.add(["notepad++", "jq"])
        legacy = self.model.draft("legacy-host")
        legacy["researchOnly"].append("notepad++")
        del legacy["lockedPins"]["notepad++"]
        self.saved.write_text(json.dumps(legacy) + "\n", encoding="utf-8")
        self.model.clear()
        self.assertEqual(self.model.load_existing(self.saved), legacy)
        self.assertEqual(self.model.frozen_pending, {"notepad++"})
        return legacy

    def test_frozen_legacy_host_rejects_new_plugins_without_mutation(self):
        """Host membership must not upgrade historical pending consent."""
        legacy = self._load_frozen_plugin_host_from_legacy_v1()
        original = self.saved.read_bytes()
        host_row = next(x for x in self.model.plugin_rows()
                        if x["id"] == "compareplus")
        self.assertTrue(host_row["hostSelected"])  # selected, but pending
        for plugin in ("compareplus", "jsontools-npp"):
            with self.subTest(plugin=plugin):
                with self.assertRaisesRegex(
                        picker.kit.KitError,
                        "Remove and reselect pending plugin host first"):
                    self.model.add_plugin(plugin)
                self.assertEqual(self.model.draft("legacy-host"), legacy)
                self.assertEqual(self.model.selected_plugins, [])
                self.assertEqual(self.model.frozen_pending, {"notepad++"})
                self.assertEqual(self.saved.read_bytes(), original)
                self.assertFalse(self.saved.with_suffix(".log").exists())
        self.assertNotIn("pluginSelections", self.model.draft("legacy-host"))

    def test_frozen_host_and_active_host_can_coexist_until_explicit_reselect(self):
        """A different pinned host can still accept inert plugin intent."""
        self._load_frozen_plugin_host_from_legacy_v1()
        self.model.add(["winmerge"])
        self.model.add_plugin("xdocdiff")
        pending = self.model.draft("mixed-hosts")
        self.assertEqual(pending["schemaVersion"], 2)
        self.assertIn("notepad++", pending["researchOnly"])
        self.assertNotIn("notepad++", pending["lockedPins"])
        self.assertEqual(pending["pluginSelections"][0]["host"], "winmerge")
        mixed_file = Path(self.temp) / "mixed-hosts.json"
        with contextlib.redirect_stdout(io.StringIO()):
            self.model.save("mixed-hosts", mixed_file)
        self.assertEqual(picker.kit.read_kit(
            mixed_file, self.model.pins, self.model.known), pending)

        self.model.remove(["notepad++"])
        self.model.add(["notepad++"])
        self.model.add_plugin("compareplus")
        upgraded = self.model.draft("reselected-host")
        self.assertIn("notepad++", upgraded["lockedPins"])
        self.assertNotIn("notepad++", upgraded["researchOnly"])
        self.assertEqual(set(self.model.selected_plugins),
                         {"xdocdiff", "compareplus"})
        upgraded_file = Path(self.temp) / "reselected-host.json"
        with contextlib.redirect_stdout(io.StringIO()):
            self.model.save("reselected-host", upgraded_file)
        self.assertEqual(picker.kit.read_kit(
            upgraded_file, self.model.pins, self.model.known), upgraded)

    def test_plugin_catalog_labels_and_individual_selection_visibility(self):
        rows = self.model.plugin_rows()
        self.assertEqual(len(rows), 6)
        self.assertEqual({row["id"] for row in rows if row["status"] ==
                          "PINNED_METADATA_ONLY"}, {"compareplus", "jsontools-npp"})
        self.assertEqual(sum(row["selected"] for row in rows), 0)
        self.assertFalse(any(row["hostSelected"] for row in rows))
        self.model.add(["notepad++", "winmerge"])
        self.model.add_plugin("compareplus")
        self.model.add_plugin("xdocdiff")
        selected = self.model.plugin_rows(selected_only=True)
        self.assertEqual([row["id"] for row in selected],
                         ["compareplus", "xdocdiff"])
        self.assertEqual([row["status"] for row in selected],
                         ["PINNED_METADATA_ONLY", "RESEARCH_ONLY"])
        self.assertTrue(all(row["hostSelected"] for row in selected))
        self.assertEqual([row["id"] for row in self.model.plugin_rows(host="winmerge")],
                         ["xdocdiff", "merge7z"])

    def test_plugin_rows_fail_closed_without_selection_mutation(self):
        self.model.add(["notepad++"])
        self.model.add_plugin("compareplus")
        snapshot = self.model.draft("unchanged")
        with self.assertRaisesRegex(picker.kit.KitError, "Unknown plugin host"):
            self.model.plugin_rows(host="../unexpected")
        with self.assertRaisesRegex(picker.kit.KitError, "selected_only must"):
            self.model.plugin_rows(selected_only=None)
        self.assertEqual(self.model.draft("unchanged"), snapshot)
        self.assertEqual(self.model.plugin_rows(host="winmerge",
                                                 selected_only=True), [])
        self.assertFalse(self.saved.exists())

    def test_pinned_plugin_can_remain_frozen_research_for_old_kit(self):
        self.model.add(["notepad++"])
        self.model.add_plugin("compareplus")
        self.model.frozen_plugin_choices["compareplus"] = {
            "id": "compareplus", "host": "notepad++", "status": "RESEARCH_ONLY",
            "lockedPin": None,
        }
        only = self.model.plugin_rows(selected_only=True)
        self.assertEqual(len(only), 1)
        self.assertEqual(only[0]["status"], "RESEARCH_ONLY")
        self.assertEqual(self.model.draft("frozen")["pluginSelections"][0]["status"],
                         "RESEARCH_ONLY")
        self.model.remove_plugin("compareplus")
        self.model.add_plugin("compareplus")
        self.assertEqual(self.model.plugin_rows(selected_only=True)[0]["status"],
                         "PINNED_METADATA_ONLY")

    def test_plugin_status_ui_has_no_install_action(self):
        source = (REPO / "scripts" / "toolkit_picker.py").read_text(encoding="utf-8")
        self.assertIn("def refresh_plugin_details(", source)
        self.assertIn("plugin_choice.trace_add", source)
        self.assertIn("plugin_selected_text.set(", source)
        self.assertIn("plugin_choice_text.set(", source)
        self.assertIn("model.plugin_rows(selected_only=True)", source)
        self.assertNotIn("subprocess.run(", source)
        self.assertNotIn(".apply(", source)


    def test_selected_only_composes_with_category_search_and_stage(self):
        self.model.add(["jq", "duckdb-cli", "cmd"])
        original = self.model.draft("unchanged")
        self.assertEqual([r["id"] for r in self.model.rows(selected_only=True)],
                         sorted(self.model.selected,
                                key=lambda x: (self.model.known[x]["primary"], x)))
        self.assertEqual([r["id"] for r in self.model.rows(
            selected_only=True, status="READY")], ["jq"])
        self.assertEqual([r["id"] for r in self.model.rows(
            selected_only=True, search="DUCK")], ["duckdb-cli"])
        self.assertEqual([r["id"] for r in self.model.rows(
            selected_only=True, category="network")], [])
        self.assertEqual([r["id"] for r in self.model.rows(
            selected_only=True, status="OS_ONLY")], ["cmd"])
        self.assertEqual(self.model.draft("unchanged"), original)
        self.assertFalse(self.saved.exists())

    def test_selected_only_empty_and_invalid_input_rejected_without_mutation(self):
        self.assertEqual(self.model.rows(selected_only=True), [])
        self.model.add(["jq"])
        before = self.model.draft("unchanged")
        for invalid in (None, 1, "true", [], object()):
            with self.assertRaisesRegex(picker.kit.KitError,
                                        "selected_only must be a boolean"):
                self.model.rows(selected_only=invalid)
        self.assertEqual(self.model.draft("unchanged"), before)

    def test_imported_research_promotion_is_not_ready_in_gui_filters(self):
        # Reproduce a future catalog promotion without changing the real pins.
        self.model.add(["duckdb-cli", "jq"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.model.save("before", self.saved)
        new_pins = dict(self.model.pins)
        new_pins["duckdb-cli"] = {"version": "9.9", "sha256": "a" * 64,
                                  "dest": "duckdb-cli"}
        new_known = dict(self.model.known)
        new_known["duckdb-cli"] = dict(new_known["duckdb-cli"],
                                       admission="PINNED_CATALOG")
        later = picker.PickerModel(inventories=(
            new_pins, self.model.categories, self.model.profiles, new_known))
        later.load_existing(self.saved)
        self.assertIn("duckdb-cli", later.frozen_pending)
        self.assertNotIn("duckdb-cli", [x["id"] for x in later.rows(
            status="READY", selected_only=True)])
        frozen = later.rows(status="RESEARCH_ONLY", selected_only=True)
        self.assertEqual([x["id"] for x in frozen], ["duckdb-cli"])
        self.assertTrue(frozen[0]["locked_pending"])
        self.assertTrue(frozen[0]["selected"])
        self.assertNotIn("duckdb-cli", later.draft("unchanged")["lockedPins"])
        later.remove(["duckdb-cli"])
        later.add(["duckdb-cli"])
        self.assertIn("duckdb-cli", [x["id"] for x in later.rows(
            status="READY", selected_only=True)])
        self.assertIn("duckdb-cli", later.draft("reselected")["lockedPins"])

    def test_readiness_preview_rejects_changed_snapshot_without_writes(self):
        self.model.add(["jq"])
        managed = Path(self.temp) / "missing-managed"
        checked, measured = self.model.inspect_readiness(managed)
        lines = picker.overview_lines(checked, measured)
        self.assertTrue(any("OFFLINE READINESS: BLOCKED" in x for x in lines))
        self.assertFalse(managed.exists())
        self.assertFalse(self.saved.exists())

        original = picker.footprint.audit
        def status_drift(*args, **kwargs):
            result = original(*args, **kwargs)
            changed = [dict(row) for row in result["tools"]]
            changed[0]["status"] = "already-installed"
            return dict(result, tools=changed)
        with mock.patch.object(picker.footprint, "audit",
                               side_effect=status_drift):
            with self.assertRaisesRegex(picker.footprint.FootprintError,
                                        "status changed"):
                self.model.inspect_readiness(managed)
        self.assertEqual(self.model.selected, ["jq"])
        self.assertFalse(managed.exists())
        self.assertFalse(self.saved.exists())

    def test_overview_rejects_mismatched_direct_report_inputs(self):
        self.model.add(["jq"])
        checked, measured = self.model.inspect_readiness(Path(self.temp) / "root")
        with self.assertRaisesRegex(picker.footprint.FootprintError,
                                    "root mismatch"):
            picker.overview_lines(checked, dict(measured, root="different"))
        changed = dict(measured, tools=[
            dict(measured["tools"][0], id="ripgrep")])
        # Existing missing-row public error remains intact.
        with self.assertRaisesRegex(picker.kit.KitError,
                                    "Missing footprint row"):
            picker.overview_lines(checked, changed)
        extra = dict(measured, tools=measured["tools"] + [
            dict(measured["tools"][0], id="ripgrep")])
        with self.assertRaisesRegex(picker.footprint.FootprintError,
                                    "tool ID mismatch"):
            picker.overview_lines(checked, extra)
        self.assertFalse(self.saved.exists())

    def test_gui_selected_filter_is_read_only_and_has_no_install_path(self):
        import ast
        source = (REPO / "scripts" / "toolkit_picker.py").read_text("utf-8")
        ast.parse(source)
        self.assertIn('selected_filter = tk.BooleanVar(value=False)', source)
        self.assertIn('text="Selected only"', source)
        self.assertIn('selected_only=selected_filter.get()', source)
        self.assertIn(
            'for var in (search, domain, status, selected_filter, profile_filter)',
            source)
        self.assertNotIn("subprocess.run(", source)
        self.assertNotIn(".apply(", source)


if __name__ == "__main__":
    unittest.main()
