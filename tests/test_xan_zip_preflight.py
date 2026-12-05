"""Synthetic-only xan ZIP preflight tests: never download or run a vendor exe."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import struct
import unittest
from unittest import mock
import warnings
import zipfile

import support as fixtures

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "xan_local_zip_preflight", ROOT / "scripts" / "xan_zip_preflight.py")
auditor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(auditor)


def build_zip(entries=None, compression=zipfile.ZIP_STORED):
    if entries is None:
        entries = [("xan.exe", b"SYNTHETIC-NOT-REAL-EXE"),
                   ("LICENSE", b"synthetic license notice")]
    output = io.BytesIO()
    with warnings.catch_warnings(), zipfile.ZipFile(output, "w") as archive:
        warnings.simplefilter("ignore", UserWarning)
        for item in entries:
            name, content = item
            archive.writestr(name, content, compress_type=compression)
    return output.getvalue()


class XanSourceTests(fixtures.Workspace):
    def setUp(self):
        super().setUp()
        self.source = self.base / "xan-x86_64-pc-windows-msvc.zip"
        self.data = build_zip()
        self.source.write_bytes(self.data)
        self.metadata = self.fake_metadata(self.data)
        self.evidence = self.base / "audit.json"

    @staticmethod
    def fake_metadata(data):
        return {
            "assetName": "xan-x86_64-pc-windows-msvc.zip",
            "expectedBytes": len(data),
            "expectedSha256": hashlib.sha256(data).hexdigest(),
            "version": "SYNTHETIC",
        }

    def use_zip(self, data):
        self.data = data
        self.source.write_bytes(data)
        self.metadata = self.fake_metadata(data)

    def test_source_ledger_pinned_official_metadata(self):
        result = auditor.official_record()
        ledger = json.loads(auditor.LEDGER.read_text(encoding="utf-8"))
        record = next(row for row in ledger["alternatives"] if row["id"] == "xan")
        asset, = record["windowsX64"]
        self.assertEqual((result["candidateId"], result["version"], result["assetName"]),
                         (record["id"], record["release"], asset["asset"]))
        self.assertEqual((result["expectedBytes"], result["expectedSha256"]),
                         (asset["size"], asset["sha256"]))

    def test_faked_synthetic_archive_audit_is_not_product_proof(self):
        before = self.source.read_bytes()
        report = auditor.inspect(self.source, self.metadata)
        self.assertEqual(report["outcome"], "LOCAL_ORIGINAL_STRUCTURE_PASS")
        self.assertEqual(report["structure"]["regularFiles"], 2)
        self.assertEqual(report["structure"]["xanExeCount"], 1)
        self.assertEqual(report["structure"]["expandedLogicalBytes"],
                         len(b"SYNTHETIC-NOT-REAL-EXE") + len(b"synthetic license notice"))
        self.assertEqual(report["runtimeWindows"], "NOT_VERIFIED")
        self.assertEqual(report["enterprisePermission"], "NOT_VERIFIED")
        self.assertEqual(report["release"], "SYNTHETIC")
        self.assertEqual(before, self.source.read_bytes())
        self.assertEqual(list(self.base.iterdir()), [self.source])

    def test_archive_exe_digest_is_reported_without_extraction(self):
        report = auditor.inspect(self.source, self.metadata)
        expected = b"SYNTHETIC-NOT-REAL-EXE"
        self.assertEqual(report["structure"]["xanExeMember"], "xan.exe")
        self.assertEqual(report["structure"]["xanExeBytes"], len(expected))
        self.assertEqual(report["structure"]["xanExeSha256"],
                         hashlib.sha256(expected).hexdigest())
        self.assertEqual(report["localExeComparison"]["status"], "NOT_CHECKED")
        self.assertIsNone(report["localExeComparison"]["sha256"])
        self.assertEqual(list(self.base.iterdir()), [self.source])

    def test_explicit_local_exe_proves_only_file_identity(self):
        local = self.base / "xan.exe"
        local.write_bytes(b"SYNTHETIC-NOT-REAL-EXE")
        report = auditor.inspect(self.source, self.metadata, exe=local)
        identity = report["localExeComparison"]
        self.assertEqual(identity["status"], "LOCAL_EXE_MATCHES_ZIP_MEMBER")
        self.assertEqual(identity["sha256"], report["structure"]["xanExeSha256"])
        self.assertEqual(identity["bytes"], report["structure"]["xanExeBytes"])
        self.assertIn("NOT_EXECUTION", identity["note"])
        self.assertEqual(report["runtimeWindows"], "NOT_VERIFIED")
        self.assertEqual(report["enterprisePermission"], "NOT_VERIFIED")
        self.assertEqual(self.source.read_bytes(), self.data)
        self.assertEqual(local.read_bytes(), b"SYNTHETIC-NOT-REAL-EXE")

    def test_wrapped_and_deflated_member_matches_local_exe(self):
        payload = b"synthetic source bytes" * 500
        self.use_zip(build_zip([
            ("xan-0.61.0/", b""),
            ("xan-0.61.0/xan.exe", payload),
            ("xan-0.61.0/COPYING", b"license")],
            zipfile.ZIP_DEFLATED))
        local = self.base / "xan.exe"
        local.write_bytes(payload)
        result = auditor.inspect(self.source, self.metadata, exe=local)
        self.assertEqual(result["structure"]["xanExeMember"],
                         "xan-0.61.0/xan.exe")
        self.assertEqual(result["localExeComparison"]["status"],
                         "LOCAL_EXE_MATCHES_ZIP_MEMBER")

    def test_mismatched_exe_never_claims_identity_or_writes_report(self):
        wrong = self.base / "xan.exe"
        wrong.write_bytes(b"ANOTHER-SYNTHETIC-EXE")
        with self.assertRaisesRegex(auditor.XanPreflightError,
                                    "does not match original ZIP"):
            auditor.inspect(self.source, self.metadata, exe=wrong)
        self.assertFalse(self.evidence.exists())
        self.assertEqual(self.source.read_bytes(), self.data)

    def test_path_types_invalid_missing_or_wrong_named_exe_denied(self):
        local = self.base / "xan.exe"
        for path in (None, "", [], {}, "xan.exe",
                     self.base / "not-xan.exe", local):
            with self.subTest(path=repr(path)):
                with self.assertRaises(auditor.XanPreflightError):
                    auditor.hash_local_exe(path)
        self.assertFalse(self.evidence.exists())

    def test_zero_byte_exe_in_zip_and_local_is_rejected(self):
        self.use_zip(build_zip([("xan.exe", b""), ("COPYING", b"notice")]))
        with self.assertRaisesRegex(auditor.XanPreflightError, "member is empty"):
            auditor.inspect(self.source, self.metadata)
        self.use_zip(build_zip())
        local = self.base / "xan.exe"
        local.write_bytes(b"")
        with self.assertRaisesRegex(auditor.XanPreflightError,
                                    "outside bounded source limit"):
            auditor.inspect(self.source, self.metadata, exe=local)

    def test_exe_local_size_limit_and_reparse_check_fail_closed(self):
        local = self.base / "xan.exe"
        local.write_bytes(b"SYNTHETIC-NOT-REAL-EXE")
        with mock.patch.object(auditor, "MAX_EXPANDED", 4):
            with self.assertRaisesRegex(auditor.XanPreflightError,
                                        "outside bounded source limit"):
                auditor.hash_local_exe(local)
        error = auditor.kit.core.PortakitError("state", "reparse denied")
        with mock.patch.object(auditor.kit.core, "check_links",
                               side_effect=error):
            with self.assertRaisesRegex(auditor.kit.core.PortakitError,
                                        "reparse denied"):
                auditor.hash_local_exe(local)

    def test_exe_mutated_between_two_reads_denied(self):
        local = self.base / "xan.exe"
        local.write_bytes(b"SYNTHETIC-NOT-REAL-EXE")
        actual = auditor.hash_local_exe
        reads = []
        def mutate_once(path):
            value = actual(path)
            reads.append(value)
            if len(reads) == 1:
                local.write_bytes(b"MODIFIED-BY-TEST")
            return value
        with mock.patch.object(auditor, "hash_local_exe",
                               side_effect=mutate_once):
            with self.assertRaisesRegex(auditor.XanPreflightError,
                                        "changed during source comparison"):
                auditor.inspect(self.source, self.metadata, exe=local)
        self.assertEqual(len(reads), 2)

    def test_cli_optional_exe_is_readonly_and_never_launches_vendor(self):
        local = self.base / "xan.exe"
        local.write_bytes(b"SYNTHETIC-NOT-REAL-EXE")
        out = io.StringIO()
        with mock.patch.object(auditor, "official_record",
                               return_value=self.metadata):
            with mock.patch("subprocess.Popen",
                            side_effect=AssertionError("no vendor execution")):
                with contextlib.redirect_stdout(out):
                    rc = auditor.run(["--original", str(self.source),
                                      "--exe", str(local)])
        self.assertEqual(rc, 0)
        self.assertIn("LOCAL EXE COMPARISON: LOCAL_EXE_MATCHES_ZIP_MEMBER",
                      out.getvalue())
        self.assertFalse(self.evidence.exists())
        self.assertEqual(set(self.base.iterdir()), {self.source, local})

    def test_cli_wrong_exe_exit_two_and_no_report(self):
        wrong = self.base / "xan.exe"
        wrong.write_bytes(b"ANOTHER-SYNTHETIC-EXE")
        with mock.patch.object(auditor, "official_record",
                               return_value=self.metadata):
            with contextlib.redirect_stderr(io.StringIO()) as errors:
                rc = auditor.run(["--original", str(self.source),
                                  "--exe", str(wrong),
                                  "--out", str(self.evidence)])
        self.assertEqual(rc, 2)
        self.assertIn("does not match original ZIP", errors.getvalue())
        self.assertFalse(self.evidence.exists())

    def test_matched_exe_json_and_console_are_exact(self):
        local = self.base / "xan.exe"
        local.write_bytes(b"SYNTHETIC-NOT-REAL-EXE")
        report = auditor.inspect(self.source, self.metadata, exe=local)
        capture = io.StringIO()
        with contextlib.redirect_stdout(capture):
            auditor.emit(report, self.evidence)
        transcript = self.evidence.with_suffix(".log").read_text(encoding="utf-8")
        self.assertEqual(transcript, capture.getvalue())
        written = json.loads(self.evidence.read_text(encoding="utf-8"))
        self.assertEqual(written["localExeComparison"], report["localExeComparison"])
        self.assertEqual(written["structure"]["xanExeSha256"],
                         hashlib.sha256(local.read_bytes()).hexdigest())

    def test_deflated_and_wrapped_zip_supported(self):
        self.use_zip(build_zip([
            ("xan-0.61.0/", b""),
            ("xan-0.61.0/xan.exe", b"synthetic" * 1200),
            ("xan-0.61.0/COPYING", b"synthetic notice")], zipfile.ZIP_DEFLATED))
        result = auditor.inspect(self.source, self.metadata)
        self.assertEqual(result["structure"]["directories"], 1)
        self.assertEqual(result["structure"]["regularFiles"], 2)
        self.assertEqual(result["structure"]["rootNames"], ["xan-0.61.0"])

    def test_hash_mismatch_and_changed_bytes_prevent_structure_read(self):
        self.metadata["expectedSha256"] = "0" * 64
        with mock.patch.object(auditor, "inspect_members",
                               side_effect=AssertionError("must not scan")):
            with self.assertRaisesRegex(auditor.XanPreflightError, "SHA-256 mismatch"):
                auditor.inspect(self.source, self.metadata)
        self.assertEqual(self.source.read_bytes(), self.data)

    def test_exact_release_size_mismatch_rejected(self):
        self.metadata["expectedBytes"] += 1
        with self.assertRaisesRegex(auditor.XanPreflightError, "compressed bytes"):
            auditor.inspect(self.source, self.metadata)
        self.assertEqual(self.source.read_bytes(), self.data)

    def test_invalid_source_metadata_null_empty_and_types(self):
        invalid = [
            None, [], {}, dict(self.metadata, assetName="different.zip"),
            dict(self.metadata, expectedBytes=0),
            dict(self.metadata, expectedBytes=True),
            dict(self.metadata, expectedSha256="invalid"),
            dict(self.metadata, expectedSha256="a" * 63),
        ]
        for source in invalid:
            with self.subTest(source=repr(source)[:40]):
                with self.assertRaises(auditor.XanPreflightError):
                    auditor.inspect(self.source, source)

    def test_original_wrong_basename_and_missing_path(self):
        other = self.base / "renamed.zip"
        other.write_bytes(self.data)
        with self.assertRaisesRegex(auditor.XanPreflightError, "filename"):
            auditor.inspect(other, self.metadata)
        self.source.unlink()
        with self.assertRaisesRegex(auditor.XanPreflightError, "missing"):
            auditor.inspect(self.source, self.metadata)
        with self.assertRaisesRegex(auditor.XanPreflightError, "path is required"):
            auditor.inspect(None, self.metadata)

    def test_casefold_duplicates_and_parent_file_conflicts(self):
        for pairs in [
            [("xan.exe", b"ok"), ("XAN.exe", b"evil")],
            [("xan.exe", b"ok"), ("folder", b"parent file"),
             ("folder/child", b"child")],
        ]:
            with self.subTest(pairs=pairs):
                self.use_zip(build_zip(pairs))
                with self.assertRaises(auditor.XanPreflightError):
                    auditor.inspect(self.source, self.metadata)

    def test_traversal_ads_reserved_drive_and_backslashes(self):
        for path in ("../xan.exe", "/xan.exe", "C:/xan.exe", "folder/../xan.exe",
                     "CON.txt", "xan.exe:stream", "folder\\xan.exe",
                     "xan.exe.", "xan.exe ", "folder//xan.exe"):
            with self.subTest(path=path):
                if "\\" in path:
                    # Python ZipInfo normalizes backslashes WHEN WRITING on
                    # Windows. Mutate BOTH raw ZIP header filename fields
                    # instead, with equal-length bytes and unchanged CRC
                    # (CRC covers member body, not the filename header).
                    raw = build_zip([(path.replace("\\", "/"), b"synthetic")])
                    payload = raw.replace(path.replace("\\", "/").encode("ascii"),
                                          path.encode("ascii"))
                    self.assertNotEqual(payload, raw)
                    self.assertEqual(len(payload), len(raw))
                    self.use_zip(payload)
                else:
                    self.use_zip(build_zip([(path, b"synthetic")]))
                with self.assertRaises(auditor.XanPreflightError):
                    auditor.inspect(self.source, self.metadata)

    def test_symlink_and_special_members_denied(self):
        for filetype in (stat.S_IFLNK, stat.S_IFIFO):
            with self.subTest(filetype=filetype):
                link = zipfile.ZipInfo("xan.exe")
                link.create_system = 3
                link.external_attr = (filetype | 0o777) << 16
                self.use_zip(build_zip([(link, b"target")]))
                with self.assertRaisesRegex(auditor.XanPreflightError,
                                            "special ZIP member"):
                    auditor.inspect(self.source, self.metadata)

    def test_encrypted_and_unsupported_compression_denied(self):
        # In-memory ZipInfo patch tests the fail-closed flag without needing
        # to generate an actually encrypted third-party ZIP fixture.
        with self.assertRaisesRegex(auditor.XanPreflightError, "Encrypted"):
            self.check_encryption_via_zipinfo_patch()
        self.use_zip(build_zip(compression=zipfile.ZIP_BZIP2))
        with self.assertRaisesRegex(auditor.XanPreflightError, "Unsupported ZIP compression"):
            auditor.inspect(self.source, self.metadata)

    def check_encryption_via_zipinfo_patch(self):
        real = auditor.zipfile.ZipFile
        class EncryptedZip(real):
            def infolist(self):
                infos = super().infolist()
                infos[0].flag_bits |= 1
                return infos
        with mock.patch.object(auditor.zipfile, "ZipFile", EncryptedZip):
            auditor.inspect_members(io.BytesIO(self.data))

    def test_bad_crc_and_truncated_archive_fail_closed(self):
        damaged = bytearray(build_zip([("xan.exe", b"AAAA"), ("README", b"synthetic")]))
        at = damaged.find(b"AAAA")
        self.assertGreater(at, 0)
        damaged[at:at+4] = b"BBBB"
        self.use_zip(bytes(damaged))
        with self.assertRaisesRegex(auditor.XanPreflightError, "ZIP/CRC/read error"):
            auditor.inspect(self.source, self.metadata)
        self.use_zip(self.data[:17])
        with self.assertRaisesRegex(auditor.XanPreflightError, "ZIP/CRC/read error"):
            auditor.inspect(self.source, self.metadata)

    def test_zero_exes_and_multiple_exes_rejected(self):
        for items in [
            [("README", b"readme")],
            [("A/xan.exe", b"one"), ("B/xan.exe", b"two")],
            [],
        ]:
            with self.subTest(count=len(items)):
                self.use_zip(build_zip(items))
                with self.assertRaises(auditor.XanPreflightError):
                    auditor.inspect(self.source, self.metadata)

    def test_expanded_file_cap_and_member_cap_before_body_read(self):
        raw = bytearray(build_zip([("xan.exe", b"short")]))
        central = raw.find(b"PK\x01\x02")
        self.assertGreater(central, 0)
        struct.pack_into("<I", raw, central + 24, auditor.MAX_EXPANDED + 1)
        self.use_zip(bytes(raw))
        with self.assertRaisesRegex(auditor.XanPreflightError, "expanded byte limit"):
            auditor.inspect(self.source, self.metadata)
        with mock.patch.object(auditor, "MAX_MEMBERS", 1):
            self.use_zip(build_zip([("xan.exe", b"exe"), ("LICENSE", b"license")]))
            with self.assertRaisesRegex(auditor.XanPreflightError, "member count"):
                auditor.inspect(self.source, self.metadata)

    def test_changed_original_during_audit_is_detected(self):
        original = auditor.inspect_members
        def mutating(stream):
            result = original(stream)
            with self.source.open("r+b") as dst:
                dst.seek(0)
                dst.write(b"XXXX")
            return result
        with mock.patch.object(auditor, "inspect_members", side_effect=mutating):
            with self.assertRaisesRegex(auditor.XanPreflightError, "changed during"):
                auditor.inspect(self.source, self.metadata)

    def test_create_only_report_and_exact_console_log(self):
        report = auditor.inspect(self.source, self.metadata)
        capture = io.StringIO()
        with contextlib.redirect_stdout(capture):
            auditor.emit(report, self.evidence)
        transcript = self.evidence.with_suffix(".log").read_text(encoding="utf-8")
        self.assertEqual(capture.getvalue(), transcript)
        record = json.loads(self.evidence.read_text(encoding="utf-8"))
        self.assertEqual(record, report)
        with self.assertRaisesRegex(auditor.XanPreflightError, "already exists"):
            auditor.emit(report, self.evidence)
        self.assertEqual(self.evidence.with_suffix(".log").read_text(encoding="utf-8"),
                         transcript)

    def test_json_serialization_failure_cleans_both_owned_outputs(self):
        report = auditor.inspect(self.source, self.metadata)
        with mock.patch.object(auditor.json, "dump",
                               side_effect=OSError("synthetic full disk")):
            with self.assertRaisesRegex(OSError, "full disk"):
                auditor.emit(report, self.evidence)
        self.assertFalse(self.evidence.exists())
        self.assertFalse(self.evidence.with_suffix(".log").exists())

    def test_transcript_write_failure_cleans_both_owned_outputs(self):
        report = auditor.inspect(self.source, self.metadata)
        def fail_emit(evidence, line):
            evidence.stream.write("incomplete\n")
            evidence.stream.flush()
            raise OSError("synthetic transcript error")
        with mock.patch.object(auditor.kit.sets.Evidence, "emit", new=fail_emit):
            with self.assertRaisesRegex(OSError, "transcript error"):
                auditor.emit(report, self.evidence)
        self.assertFalse(self.evidence.exists())
        self.assertFalse(self.evidence.with_suffix(".log").exists())

    def test_concurrent_json_creation_preserves_foreign_report(self):
        report = auditor.inspect(self.source, self.metadata)
        original_init = auditor.kit.sets.Evidence.__init__
        target = self.evidence
        def create_collision(evidence, path):
            target.write_bytes(b"OTHER-WRITER\n")
            original_init(evidence, path)
        with mock.patch.object(auditor.kit.sets.Evidence,
                               "__init__", new=create_collision):
            with self.assertRaises(FileExistsError):
                auditor.emit(report, target)
        self.assertEqual(target.read_bytes(), b"OTHER-WRITER\n")
        self.assertFalse(target.with_suffix(".log").exists())

    def test_replaced_json_is_not_deleted_during_rollback(self):
        report = auditor.inspect(self.source, self.metadata)
        target = self.evidence
        def replace_on_log_failure(evidence, line):
            target.unlink()
            target.write_bytes(b"REPLACEMENT-WRITER\n")
            raise OSError("synthetic emission error")
        with mock.patch.object(auditor.kit.sets.Evidence,
                               "emit", new=replace_on_log_failure):
            with self.assertRaisesRegex(OSError, "emission error"):
                auditor.emit(report, target)
        self.assertEqual(target.read_bytes(), b"REPLACEMENT-WRITER\n")
        self.assertFalse(target.with_suffix(".log").exists())

    def test_cleanup_helper_never_removes_foreign_directory(self):
        path = self.evidence
        path.write_bytes(b"ours")
        owned = auditor.kit.sets.created_output_identity(path.stat())
        path.unlink()
        path.mkdir()
        auditor.kit.sets.cleanup_own_output(path, owned)
        self.assertTrue(path.is_dir())

    def test_no_output_by_default_and_no_vendor_exec_even_on_cli_fail(self):
        with mock.patch.object(auditor, "official_record", return_value=self.metadata):
            with mock.patch("subprocess.Popen",
                            side_effect=AssertionError("vendor execution forbidden")):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(auditor.run(["--original", str(self.source)]), 0)
        self.assertIn("NO EXTRACTION / NO VENDOR EXECUTION", out.getvalue())
        self.assertFalse(self.evidence.exists())

    def test_cli_invalid_original_is_exit_2_not_success(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(auditor.run(["--original", str(self.source)]), 2)

    def test_ledger_negative_cases(self):
        correct = json.loads(auditor.LEDGER.read_text(encoding="utf-8"))
        for change in (
                lambda d: d.update(schemaVersion=9),
                lambda d: d.update(alternatives=[]),
                lambda d: d["alternatives"].append(dict(d["alternatives"][1])),
                lambda d: d["alternatives"][1]["windowsX64"].clear(),
                lambda d: d["alternatives"][1]["windowsX64"][0].update(sha256="broken"),
                lambda d: d["alternatives"][1]["windowsX64"][0].update(size=0)):
            copied = json.loads(json.dumps(correct))
            change(copied)
            p = self.base / "ledger.json"
            p.write_text(json.dumps(copied), encoding="utf-8")
            with self.assertRaises(auditor.XanPreflightError):
                auditor.official_record(p)


if __name__ == "__main__":
    unittest.main()
