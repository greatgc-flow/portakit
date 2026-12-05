"""Office v1 evidence protocol and generated PS2 producer values."""
import argparse
import json
import re
from pathlib import Path
from runpy import run_path

APPLICATIONS = {"Excel": ".xlsx", "Word": ".docx",
                "PowerPoint": ".pptx", "Visio": ".vsdx"}
PASS, FAIL, NOT_VERIFIED = "PASS", "FAIL", "NOT_VERIFIED"
STATUSES = {0: PASS, 1: FAIL, 2: NOT_VERIFIED}
FORMAT = "portakit-office-evidence-v1"
MANIFEST = "manifest.json"
RESULTS = "results.csv"
TRANSCRIPT = "console.log"
SIDECAR_SUFFIX = ".sha256.txt"
IDENTICAL_HTML = "identical.html"
DIFFERENT_HTML = "different.html"
COMPARISON_SECONDS = (10, 120, 600)


def render_powershell(path, acceptance):
    source = path.read_text(encoding="utf-8-sig")
    lo, default, hi = COMPARISON_SECONDS
    apps = ", ".join(f'"{app}"' for app in APPLICATIONS)
    rows = "; ".join(f'{app}="{extension}"' for app, extension in APPLICATIONS.items())
    begin, end = "# BEGIN generated Office protocol\n", "# END generated Office protocol\n"
    before, rest = source.split(begin, 1)
    _, after = rest.split(end, 1)
    before, count = re.subn(r"(\[int\]\$TimeoutSeconds\s*=\s*)\d+",
                            lambda m: m[1] + str(default), before)
    if count != 1:
        raise ValueError(f"Missing Office timeout parameter in {path.name}")
    if acceptance:
        before, count = re.subn(r"(\[string\[\]\]\$Applications=@\().*?(\))",
                                lambda m: m[1] + apps + m[2], before)
        if count != 1:
            raise ValueError(f"Missing Office application parameter in {path.name}")
    values = {
        "officeTimeoutMin": lo, "officeTimeoutMax": hi,
        **{f"office{status.title().replace('_', '')}": status for status in STATUSES.values()},
        **{f"office{status.title().replace('_', '')}Exit": code for code, status in STATUSES.items()},
    }
    if acceptance:
        values.update(officeResults=RESULTS, officeTranscript=TRANSCRIPT,
                      officeIdentical=IDENTICAL_HTML, officeDifferent=DIFFERENT_HTML)
    else:
        executables = run_path(str(Path(__file__).resolve().parents[1] / "tool_executables.py"))["EXECUTABLES"]
        values.update(officeSidecar=SIDECAR_SUFFIX, officeExecutable=executables["winmerge"])
    settings = "".join(f"${key} = {json.dumps(value)}\n" for key, value in values.items())
    if acceptance:
        settings += f"$officeExtensions = @{{{rows}}}\n"
    return before + begin + settings + end + after


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args()
    for name, acceptance in (("WinMerge-OfficeAcceptance.ps1", True),
                             ("Run-WinMerge-Office4.ps1", False)):
        path = Path(__file__).with_name(name)
        original = path.read_bytes()
        rendered = render_powershell(path, acceptance)
        newline = "\r\n" if b"\r\n" in original else "\n"
        encoding = "utf-8-sig" if original.startswith(b"\xef\xbb\xbf") else "utf-8"
        if args.check:
            if original != rendered.replace("\n", newline).encode(encoding):
                parser.exit(1, f"Stale Office protocol: {name}\n")
        else:
            path.write_text(rendered, encoding=encoding, newline=newline)


if __name__ == "__main__":
    main()
