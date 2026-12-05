"""Package local Office acceptance evidence with SHA-256 provenance (Python 3.11+ stdlib).

This only reads a user-created disposable evidence folder, then writes a new ZIP
and separate checksum file. It never uploads evidence or overwrites output.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
import zipfile

def _load_local_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HERE = Path(__file__).resolve().parent
office = _load_local_module("office_evidence_format", HERE / "office_evidence_format.py")
core = _load_local_module("portakit", HERE.parent / "portakit.py")


def refuse_reparse(path):
    """Reject symlink, junction and other Windows reparse points."""
    attributes = getattr(path.lstat(), "st_file_attributes", 0)
    if path.is_symlink() or bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("Reparse/symlink path rejected: " + str(path))


def digest_file(path):
    sha = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while True:
            chunk = stream.read(128 * 1024)
            if not chunk:
                break
            sha.update(chunk)
            size += len(chunk)
    return sha.hexdigest(), size


def package_evidence(evidence, target, status):
    evidence = Path(evidence).absolute()
    target = Path(target).absolute()
    checksum = target.with_name(target.name + office.SIDECAR_SUFFIX)
    if not evidence.is_dir():
        raise ValueError("EvidenceDir must exist and be a directory")
    if status not in office.STATUSES:
        raise ValueError("Only exit status 0, 1 or 2 is valid")
    for item in (target, checksum):
        if os.path.lexists(item):
            raise FileExistsError("Refusing to overwrite existing file: " + str(item))
    refuse_reparse(evidence)
    for parent in evidence.parents:
        if parent.exists():
            refuse_reparse(parent)
    records = []
    for current, dirs, files in os.walk(str(evidence), followlinks=False):
        here = Path(current)
        refuse_reparse(here)
        for name in dirs:
            refuse_reparse(here / name)
        for name in files:
            src = here / name
            refuse_reparse(src)
            if not src.is_file():
                raise ValueError("Unexpected non-file in evidence: " + str(src))
            relative = src.relative_to(evidence).as_posix()
            if relative.casefold() == office.MANIFEST:
                raise ValueError("EvidenceDir already has manifest.json; use a fresh folder")
            sha, size = digest_file(src)
            records.append((relative, src, sha, size))
    records.sort(key=lambda x: x[0])
    if not records:
        raise ValueError("EvidenceDir contains no files")
    summary = office.STATUSES[status]
    manifest = {
        "format": office.FORMAT,
        "office_runtime": summary,
        "script_exit_code": status,
        "note": "PASS requires semantic Office reports; NOT_VERIFIED is not a pass",
        "files": [{"path": p, "size": size, "sha256": sha}
                  for p, _, sha, size in records],
    }
    # ZIP and checksum sit next to (not within) EvidenceDir.
    target.parent.mkdir(parents=True, exist_ok=True)
    zip_identity = checksum_identity = None
    try:
        with core.open_exclusive(target, binary=True) as binary:
            zip_identity = core.created_output_identity(os.fstat(binary.fileno()))
            with zipfile.ZipFile(binary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for name, src, _, _ in records:
                    archive.write(src, arcname=name)
                archive.writestr(office.MANIFEST, json.dumps(
                    manifest, ensure_ascii=True, indent=2) + "\n")
        sha, _ = digest_file(target)
        with core.open_exclusive(checksum, newline=None) as text:
            checksum_identity = core.created_output_identity(os.fstat(text.fileno()))
            text.write(sha + "  " + target.name + "\n")
    except BaseException:
        core.cleanup_own_output(checksum, checksum_identity, strict=True)
        core.cleanup_own_output(target, zip_identity, strict=True)
        raise
    return {"zip": str(target), "sha256": sha, "checksum": str(checksum),
            "files": len(records), "runtime": summary}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--zip", required=True)
    parser.add_argument("--exit-code", required=True, type=int)
    args = parser.parse_args(argv)
    result = package_evidence(args.evidence, args.zip, args.exit_code)
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
