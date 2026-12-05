"""Build/check the deterministic Aegis engine and ZIP from source parts.

Only the explicit runtime files are packaged. Developer tests, existing user
settings and saved profiles are excluded. ZIP_STORED keeps identical bytes
across Python/zlib versions. --check compares the generated files, ZIP and
catalog pin without writing artifacts.

When publishing a new ZIP, pin the commit-addressed URL in a follow-up commit.
Pin URLs must refer to a commit on main. Merge release PRs with a merge
commit so the pinned commit stays on main.
"""
import argparse
import ast
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import zipfile


REPO = Path(__file__).resolve().parents[1]
BASE = REPO / "tools" / "aegis"
sys.dont_write_bytecode = True  # --check must not write, even __pycache__
sys.path.insert(0, str(BASE))
import package_layout as layout

# Policy must load before Layout and Native, which use its script-level values.
PARTS = ("Header", "Policy", "Profile", "Layout", "Native", "Transaction", "Storage", "Runner")
VERIFICATION_ITERATIONS = (1, 3, 10)


VERSION = re.compile(
    r"function\s+Get-AegisVersion\s*\{\s*return\s+'"
    r"([0-9]+\.[0-9]+\.[0-9]+-ps2)'\s*\}")


MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 8 * 1024 * 1024
BANNER = re.compile(r"^Aegis ([0-9]+\.[0-9]+\.[0-9]+-ps2) \|", re.M)


class PackageError(Exception):
    pass


def check_links(path):
    """Reject existing link/reparse ancestors without resolving through them."""
    for item in (path, *path.parents):
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISLNK(info.st_mode) or
                getattr(info, "st_file_attributes", 0) & 0x400):
            raise PackageError("Link/reparse path is not allowed: " + str(item))


def read_file(path):
    check_links(path)
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_FILE_BYTES:
            raise PackageError("Invalid source or runtime file size: " + str(path))
        data = path.read_bytes()
    except OSError as exc:
        raise PackageError("Cannot read Aegis file: " + str(path)) from exc
    if not 0 < len(data) <= MAX_FILE_BYTES:
        raise PackageError("Invalid source or runtime file size: " + str(path))
    return data


def source_text(data):
    return data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")


def release_version(source=BASE):
    versions = VERSION.findall(source_text(read_file(source / "parts" / "Header.ps1")))
    if len(versions) != 1:
        raise PackageError("Header must define exactly one engine version")
    return versions[0]


def marked_block(text, label):
    begin = f"# BEGIN {label}\n"
    end = f"# END {label}\n"
    before, marker, rest = text.partition(begin)
    block, closing, after = rest.partition(end)
    if not marker or not closing:
        raise PackageError(f"Missing generated block markers for {label}")
    return before + begin, block, end + after


def validate_runtime(path, data):
    if not 0 < len(data) <= MAX_FILE_BYTES:
        raise PackageError("Invalid runtime file size: " + str(path))
    try:
        data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise PackageError("Runtime text must be UTF-8: " + path.name) from exc
    if path.suffix.lower() in (".ps1", ".cmd"):
        remaining = data.replace(b"\r\n", b"")
        if b"\n" in remaining or b"\r" in remaining:
            raise PackageError("Runtime scripts require CRLF: " + path.name)
        if path.suffix.lower() == ".ps1" and not data.startswith(b"\xef\xbb\xbf"):
            raise PackageError("PowerShell scripts require UTF-8 BOM: " + path.name)
        if path.suffix.lower() == ".cmd":
            try:
                data.decode("ascii")
            except UnicodeDecodeError as exc:
                raise PackageError("CMD launcher must use ASCII text: " + path.name) from exc


def installer_constants():
    names = {"INSTALLER_PREFIX", "INSTALLER_BACKUP_SUFFIX", "CATALOG_NAME"}
    installer = ast.parse(read_file(REPO / "portakit.py"))
    constants = {node.targets[0].id: ast.literal_eval(node.value)
                 for node in installer.body
                 if isinstance(node, ast.Assign) and len(node.targets) == 1
                 and isinstance(node.targets[0], ast.Name) and node.targets[0].id in names}
    if constants.keys() != names:
        raise PackageError("Missing Aegis build constants in portakit.py")
    return constants


def generated_files(source, version):
    constants = installer_constants()
    present = {path.name for path in (source / "parts").iterdir() if path.suffix.lower() == ".ps1"}
    expected = {part + ".ps1" for part in PARTS}
    if present != expected:
        raise PackageError("Aegis parts do not match the ordered PARTS list: "
                           + ", ".join(sorted(present ^ expected)))
    engine = "\n".join(source_text(read_file(source / "parts" / (part + ".ps1"))) for part in PARTS)
    for name in ("INSTALLER_PREFIX", "INSTALLER_BACKUP_SUFFIX"):
        engine = engine.replace("@" + name + "@", constants[name].replace("'", "''"))
    values = {name: getattr(layout, name) for name in
              ("ENGINE", "MENU", "LAUNCHER", "CONFIG", "DATA", "PROFILES")}
    values["VERSION"] = version
    for name, value in values.items():
        engine = engine.replace("@" + name + "@", value)
    _, checks, _ = marked_block(engine, "shared user path checks")
    menu = source / layout.MENU
    before, _, after = marked_block(source_text(read_file(menu)), "shared user path checks")
    prefix, _, suffix = marked_block(before, "generated package names")
    names = "".join(f"$script:Aegis{key.title()}Name='{values[key]}'\n"
                    for key in ("DATA", "CONFIG", "PROFILES", "ENGINE"))
    guide = source_text(read_file(source / (layout.GUIDE + ".in")))
    for name, value in values.items():
        guide = guide.replace("@" + name + "@", value)
    launcher = (
        "@echo off\nsetlocal DisableDelayedExpansion\n"
        f"rem Default data: sibling {layout.DATA}. For another location run "
        f"{layout.MENU} -DataDirectory in PowerShell.\n"
        r'"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" '
        f'-NoLogo -NoProfile -File "%~dp0{layout.MENU}"\n'
        "exit /b %ERRORLEVEL%\n"
    )
    generated = {
        source / layout.ENGINE: engine.replace("\n", "\r\n").encode("utf-8-sig"),
        menu: (prefix + names + suffix + checks + after).replace("\n", "\r\n").encode("utf-8-sig"),
        source / layout.GUIDE: guide.replace("\n", "\r\n").encode("utf-8-sig"),
        source / layout.LAUNCHER: launcher.replace("\n", "\r\n").encode("ascii"),
    }
    minimum, default, maximum = VERIFICATION_ITERATIONS
    for name in ("Test-AegisServer.ps1", "Test-WindowsPreflight.ps1"):
        path = source / "verification" / name
        current = read_file(path)
        text = source_text(current)
        text, count = re.subn(r"\[ValidateRange\(\d+,\d+\)\]\[int\]\$Iterations=\d+",
                                lambda _: f"[ValidateRange({minimum},{maximum})][int]$Iterations={default}",
                                text)
        if count != 1:
            raise PackageError(f"Missing verification iteration parameter in {name}")
        keys = ("ENGINE", "CONFIG") if name == "Test-AegisServer.ps1" else ("ENGINE",)
        for key in keys:
            text, count = re.subn(r"(?m)'[^'\r\n]+'(?=(?: \})? # package:" + key + r"$)",
                                    lambda _: f"'{values[key]}'", text)
            if count != (2 if name == "Test-WindowsPreflight.ps1" else 1):
                raise PackageError(f"Missing package name {key} in {name}")
        newline = "\r\n" if b"\r\n" in current else "\n"
        encoding = "utf-8-sig" if current.startswith(b"\xef\xbb\xbf") else "utf-8"
        generated[path] = text.replace("\n", newline).encode(encoding)
    return generated


def build_package(source):
    source = Path(source).absolute()
    version = release_version(source)
    generated = generated_files(source, version)
    payload = {}
    for name in layout.RUNTIME_FILES:
        path = source / name
        data = generated[path] if path in generated else read_file(path)
        validate_runtime(path, data)
        payload[name] = data
    if sum(map(len, payload.values())) > MAX_TOTAL_BYTES:
        raise PackageError("Runtime payload exceeds the package size bound")
    engine = payload[layout.ENGINE].decode("utf-8-sig")
    versions, banners = VERSION.findall(engine), BANNER.findall(engine)
    if versions != [version] or banners != versions:
        raise PackageError("Engine version function and banner must agree exactly")
    manifest = "".join(
        hashlib.sha256(payload[name]).hexdigest() + "  " + name + "\r\n"
        for name in sorted(payload)
    ).encode("ascii")
    payload[layout.CHECKSUMS] = manifest
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        for name in sorted(payload):
            info = zipfile.ZipInfo(layout.release_name(version) + "/" + name,
                                   date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_STORED
            archive.writestr(info, payload[name])
    return version, generated, buffer.getvalue()


def matches_file(path, expected):
    check_links(path)
    return path.is_file() and path.stat().st_size == len(expected) and path.read_bytes() == expected


def check_catalog(catalog, version, digest):
    try:
        pins = json.loads(read_file(catalog))["tools"]
        pin, = (row for row in pins if row["id"] == "aegis")
        url = (
            r"https://raw\.githubusercontent\.com/greatgc-flow/portakit/"
            r"[0-9a-f]{40}/assets/aegis/" + re.escape(layout.release_name(version) + ".zip")
        )
        if pin["version"] == version and re.fullmatch(url, pin["url"]) and pin["sha256"] == digest:
            return pin["url"]
    except (KeyError, TypeError, ValueError) as exc:
        raise PackageError("Invalid Aegis catalog pin: " + str(catalog)) from exc
    raise PackageError("Aegis catalog pin does not match the generated release version, URL or ZIP SHA-256")


def check_pinned_commit(url, version, digest, baseline="HEAD^1"):
    """Require the pinned commit on HEAD's history and its ZIP blob to match (needs full history)."""
    parts = url.split("/")
    commit, path = parts[5], "/".join(parts[6:])
    git = ["git", "-C", str(REPO)]
    try:
        subprocess.run(git + ["merge-base", "--is-ancestor", commit, "HEAD"],
                       capture_output=True, timeout=60, check=True)
        blob = subprocess.run(git + ["cat-file", "blob", f"{commit}:{path}"],
                              capture_output=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise PackageError(f"Pinned commit {commit} is not on HEAD's history or lacks {path}; "
                           "pin a commit on main and fetch full history") from exc
    if hashlib.sha256(blob).hexdigest() != digest:
        raise PackageError("The ZIP at the pinned commit differs from the generated ZIP; "
                           "a payload change needs a new version and pin")
    if not baseline or re.fullmatch("0+", baseline):
        return  # no published baseline (new branch push)
    catalog = installer_constants()["CATALOG_NAME"]
    try:
        listed = subprocess.run(git + ["ls-tree", "--name-only", baseline + "^{commit}", "--", catalog],
                                capture_output=True, timeout=60, check=True).stdout
        if not listed.strip():
            return  # catalog absent at the baseline: nothing published before
        previous = subprocess.run(git + ["show", f"{baseline}^{{commit}}:{catalog}"],
                                  capture_output=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise PackageError(f"Cannot read the baseline catalog at {baseline}") from exc
    check_version_reuse(previous, version, digest)


def check_version_reuse(previous_catalog, version, digest):
    """A published version is immutable: the previous pin of the same version must keep its digest."""
    try:
        rows = json.loads(previous_catalog)["tools"]
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise TypeError("tools must be a list of objects")
    except (KeyError, TypeError, ValueError) as exc:
        raise PackageError("Invalid baseline catalog") from exc
    for row in rows:
        if (row.get("id") == "aegis" and row.get("version") == version
                and row.get("sha256") != digest):
            raise PackageError(f"Aegis {version} was published with a different ZIP; "
                               "a payload change needs a new version")


def write_generated(output, data):
    check_links(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        os.replace(temporary, output)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=BASE)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--catalog", type=Path, help="override the repository catalog for --check")
    parser.add_argument("--check", action="store_true", help="compare only; never write")
    parser.add_argument("--verify-pin-commit", action="store_true",
                        help="with --check, verify the pinned commit and ZIP blob in git history")
    parser.add_argument("--baseline", default="HEAD^1",
                        help="published commit whose Aegis pin must not be reused (PR base or push before)")
    args = parser.parse_args(argv)
    if args.verify_pin_commit and not args.check:
        parser.error("--verify-pin-commit requires --check")
    try:
        version, generated, data = build_package(args.source_dir)
        output = (args.output or REPO / "assets" / "aegis" /
                  (layout.release_name(version) + ".zip")).absolute()
        check_links(output)
        if output.suffix.lower() != ".zip" or output.resolve().is_relative_to(args.source_dir.resolve()):
            raise PackageError("Output must be a ZIP outside the runtime source directory")
        digest = hashlib.sha256(data).hexdigest()
        files = {**generated, output: data}
        if args.check:
            for path, expected in files.items():
                if not matches_file(path, expected):
                    raise PackageError("Missing or stale Aegis artifact: " + str(path))
            catalog = args.catalog or REPO / installer_constants()["CATALOG_NAME"]
            url = check_catalog(catalog.absolute(), version, digest)
            if args.verify_pin_commit:
                check_pinned_commit(url, version, digest, args.baseline)
        else:
            stale = [path for path, expected in files.items() if not matches_file(path, expected)]
            for path in stale:
                write_generated(path, files[path])
        print(json.dumps({"version": version, "archive": str(output),
                          "sha256": digest, "bytes": len(data),
                          "file_count": len(layout.RUNTIME_FILES) + 1,
                          "status": "verified" if args.check else "built"}))
        return 0
    except (PackageError, OSError, UnicodeError) as exc:
        print("ERROR: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
