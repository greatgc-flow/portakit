"""Offline release-boundary tests; no PowerShell or real windows are launched."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile


REPO = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("aegis_package", REPO / "scripts/build_aegis_package.py")
package = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(package)


class AegisPackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        for name in (*package.layout.RUNTIME_FILES, package.layout.GUIDE + ".in"):
            shutil.copyfile(package.BASE / name, self.source / name)
        shutil.copytree(package.BASE / "parts", self.source / "parts")
        shutil.copytree(package.BASE / "verification", self.source / "verification")
        self.catalog = self.root / "catalog.json"
        shutil.copyfile(REPO / "catalog.json", self.catalog)
        self.output = self.root / "assets" / (package.layout.release_name(package.release_version()) + ".zip")

    def invoke(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = package.main(["--source-dir", str(self.source), "--output", str(self.output),
                                 "--catalog", str(self.catalog), *args])
        return code, out.getvalue(), err.getvalue()

    def test_runtime_allowlist_and_manifest_exclude_user_and_developer_files(self):
        (self.source / "profiles").mkdir()
        (self.source / "profiles" / "private.xml").write_text("private settings")
        (self.source / "tests").mkdir()
        (self.source / "tests" / "test.ps1").write_text("developer only")
        (self.source / "private.log").write_text("never package this")
        version, _, data = package.build_package(self.source)
        prefix = "Aegis-" + version + "/"
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(set(archive.namelist()),
                             {prefix + name for name in (*package.layout.RUNTIME_FILES, "SHA256SUMS.txt")})
            for row in archive.read(prefix + "SHA256SUMS.txt").decode("ascii").splitlines():
                digest, name = row.split("  ", 1)
                self.assertEqual(digest, hashlib.sha256(archive.read(prefix + name)).hexdigest())
                self.assertEqual(archive.read(prefix + name), (self.source / name).read_bytes())

    def test_archive_is_identical_after_filesystem_timestamp_changes(self):
        _, _, first = package.build_package(self.source)
        for index, path in enumerate(reversed(list(self.source.iterdir()))):
            os.utime(path, (1_600_000_000 + index, 1_700_000_000 + index))
        _, _, second = package.build_package(self.source)
        self.assertEqual(first, second)
        with zipfile.ZipFile(io.BytesIO(first)) as archive:
            self.assertTrue(all(i.compress_type == zipfile.ZIP_STORED for i in archive.infolist()))

    def test_build_and_check_return_same_hash_without_modifying_artifacts(self):
        engine = self.source / package.layout.ENGINE
        original = engine.read_bytes()
        engine.unlink()
        code, text, error = self.invoke()
        self.assertEqual((code, error), (0, ""))
        self.assertEqual(engine.read_bytes(), original)
        before = self.output.read_bytes()
        mtimes = {path: path.stat().st_mtime_ns for path in (engine, self.output, self.catalog)}
        result = json.loads(text)
        self.assertEqual(result["sha256"], hashlib.sha256(before).hexdigest())
        self.assertEqual(result["file_count"], 7)
        code, text, error = self.invoke("--check")
        self.assertEqual((code, error), (0, ""))
        self.assertEqual(json.loads(text)["status"], "verified")
        self.assertEqual(self.output.read_bytes(), before)
        self.assertEqual({path: path.stat().st_mtime_ns for path in mtimes}, mtimes)

    def test_changed_part_fails_check_without_rewriting_artifacts(self):
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.invoke("--check")[0], 0)
        engine = self.source / package.layout.ENGINE
        before = {path: path.read_bytes() for path in (engine, self.output, self.catalog)}
        with (self.source / "parts" / "Profile.ps1").open("ab") as stream:
            stream.write(b"\r\n# changed only the authored part\r\n")
        code, _, error = self.invoke("--check")
        self.assertEqual(code, 1)
        self.assertIn("stale", error.lower())
        self.assertIn(engine.name, error)
        self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_wrong_catalog_pin_fails_check_without_rewriting_catalog(self):
        self.assertEqual(self.invoke()[0], 0)
        catalog = json.loads(self.catalog.read_bytes())
        pin = next(row for row in catalog["tools"] if row["id"] == "aegis")
        pin["sha256"] = "0" * 64
        wrong_pin = json.dumps(catalog).encode()
        self.catalog.write_bytes(wrong_pin)
        code, _, error = self.invoke("--check")
        self.assertEqual(code, 1)
        self.assertIn("catalog pin", error)
        self.assertEqual(self.catalog.read_bytes(), wrong_pin)

    def test_stale_asset_fails_check_and_is_not_overwritten(self):
        self.assertEqual(self.invoke()[0], 0)
        before = self.output.read_bytes() + b"stale ZIP bytes"
        self.output.write_bytes(before)
        code, _, error = self.invoke("--check")
        self.assertEqual(code, 1)
        self.assertIn("stale", error.lower())
        self.assertIn(self.output.name, error)
        self.assertEqual(self.output.read_bytes(), before)

    def test_missing_asset_check_creates_no_output_directory(self):
        self.assertEqual(self.invoke("--check")[0], 1)
        self.assertFalse(self.output.parent.exists())

    def test_missing_runtime_file_aborts_before_creating_output(self):
        (self.source / "Aegis.Menu.ps1").unlink()
        self.assertEqual(self.invoke()[0], 1)
        self.assertFalse(self.output.parent.exists())

    def test_version_function_and_banner_must_match(self):
        path = self.source / "parts" / "Header.ps1"
        path.write_bytes(path.read_bytes().replace(b"Aegis @VERSION@ |", b"Aegis 9.8.8-ps2 |"))
        with self.assertRaisesRegex(package.PackageError, "version"):
            package.build_package(self.source)

    def test_ps2_script_encoding_and_line_endings_are_enforced(self):
        self.assertEqual(self.invoke()[0], 0)
        path = self.source / package.layout.ENGINE
        original = path.read_bytes()
        for invalid in (original[3:], original.replace(b"\r\n", b"\n")):
            with self.subTest(invalid=invalid):
                path.write_bytes(invalid)
                code, _, error = self.invoke("--check")
                self.assertEqual(code, 1)
                self.assertIn(path.name, error)

    def test_source_symlink_is_rejected(self):
        target = self.root / "private.txt"
        target.write_bytes(b"must not be included")
        link = self.source / package.layout.CONFIG
        link.unlink()
        try:
            link.symlink_to(target)
        except OSError as exc:
            self.skipTest("Symlink creation unavailable: " + str(exc))
        with self.assertRaisesRegex(package.PackageError, "Link/reparse"):
            package.build_package(self.source)

    def test_unlisted_part_fails_check(self):
        (self.source / "parts" / "Extra.PS1").write_bytes(b"function Get-Extra { 1 }\r\n")
        code, _, error = self.invoke("--check")
        self.assertEqual(code, 1)
        self.assertIn("Extra.PS1", error)

    def test_pin_commit_outside_history_fails_verification(self):
        catalog = json.loads(self.catalog.read_bytes())
        pin = next(row for row in catalog["tools"] if row["id"] == "aegis")
        commit = pin["url"].split("/")[5]
        pin["url"] = pin["url"].replace(commit, "0" * 40)
        self.catalog.write_text(json.dumps(catalog), encoding="utf-8")
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.invoke("--check")[0], 0)
        code, _, error = self.invoke("--check", "--verify-pin-commit")
        self.assertEqual(code, 1)
        self.assertIn("Pinned commit", error)

    def test_output_inside_source_is_rejected_without_changes(self):
        self.output = self.source / "runtime.zip"
        self.assertEqual(self.invoke()[0], 1)
        self.assertFalse(self.output.exists())


class RepositoryAegisPackageTests(unittest.TestCase):
    def test_parts_list_covers_sources_and_loads_policy_before_its_dependents(self):
        self.assertCountEqual(package.PARTS, [path.stem for path in (package.BASE / "parts").glob("*.ps1")])
        for dependent in ("Layout", "Native"):
            self.assertLess(package.PARTS.index("Policy"), package.PARTS.index(dependent))

    def test_committed_asset_matches_runtime_source_exactly(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = package.main(["--check"])
        self.assertEqual(code, 0, err.getvalue())

    def test_pinned_commit_holds_the_committed_zip(self):
        commit = json.loads((REPO / "catalog.json").read_bytes())
        url = next(row for row in commit["tools"] if row["id"] == "aegis")["url"]
        probe = subprocess.run(["git", "-C", str(REPO), "cat-file", "-e", url.split("/")[5]],
                               capture_output=True)
        if probe.returncode:
            self.skipTest("pinned commit not in this checkout (shallow clone)")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = package.main(["--check", "--verify-pin-commit"])
        self.assertEqual(code, 0, err.getvalue())

    def test_check_entry_points_do_not_write_repository_bytecode(self):
        # The standard library may cache its own modules; the repository modules must not.
        for script in ("scripts/build_aegis_package.py", "tools/aegis/dev_build.py"):
            cache = Path(tempfile.mkdtemp())
            self.addCleanup(shutil.rmtree, cache, True)
            result = subprocess.run([sys.executable, "-I", "-X", f"pycache_prefix={cache}",
                                     str(REPO / script), "--check"],
                                    capture_output=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr)
            written = [path.name for path in cache.rglob("*.pyc")
                       if path.name.startswith(("build_aegis_package.", "package_layout."))]
            self.assertEqual(written, [], script)

    def test_reused_version_with_new_digest_is_rejected(self):
        catalog = (REPO / "catalog.json").read_bytes()
        pin = next(row for row in json.loads(catalog)["tools"] if row["id"] == "aegis")
        package.check_version_reuse(catalog, pin["version"], pin["sha256"])
        package.check_version_reuse(catalog, "9.9.9-ps2", "0" * 64)
        with self.assertRaisesRegex(package.PackageError, "new version"):
            package.check_version_reuse(catalog, pin["version"], "0" * 64)
        for malformed in (b"{", b"{}", b'{"tools": {}}', b'{"tools": [1]}'):
            with self.assertRaisesRegex(package.PackageError, "baseline"):
                package.check_version_reuse(malformed, pin["version"], pin["sha256"])

    def test_verify_pin_commit_requires_check(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            package.main(["--verify-pin-commit"])
        self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
