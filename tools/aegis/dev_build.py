"""Regenerate Aegis runtime files and checked source-tree verification values."""
import argparse
import ast
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import package_layout as layout


BASE = Path(__file__).resolve().parent
PARTS = ("Header", "Policy", "Profile", "Layout", "Native", "Transaction", "Storage", "Runner")
BEGIN = "# BEGIN shared user path checks\n"
END = "# END shared user path checks\n"
VERIFICATION_ITERATIONS = (1, 3, 10)


VERSION = re.compile(
    r"function\s+Get-AegisVersion\s*\{\s*return\s+'"
    r"([0-9]+\.[0-9]+\.[0-9]+-ps2)'\s*\}")


def release_version():
    return VERSION.search((BASE / "parts" / "Header.ps1").read_text(encoding="utf-8-sig"))[1]


def generated_files():
    names = {"INSTALLER_PREFIX", "INSTALLER_BACKUP_SUFFIX"}
    installer = ast.parse((BASE.parents[1] / "portakit.py").read_text(encoding="utf-8"))
    reserved = {node.targets[0].id: ast.literal_eval(node.value)
                for node in installer.body
                if isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id in names}
    engine = "\n".join((BASE / "parts" / (part + ".ps1")).read_text(encoding="utf-8-sig")
                       for part in PARTS)
    for name in names:
        engine = engine.replace("@" + name + "@", reserved[name].replace("'", "''"))
    values = {name: getattr(layout, name) for name in
              ("ENGINE", "MENU", "LAUNCHER", "CONFIG", "DATA", "PROFILES")}
    values["VERSION"] = release_version()
    for name, value in values.items():
        engine = engine.replace("@" + name + "@", value)
    checks = engine.split(BEGIN, 1)[1].split(END, 1)[0]
    menu = BASE / layout.MENU
    menu_begin, rest = menu.read_text(encoding="utf-8-sig").split(BEGIN, 1)
    menu_end = rest.split(END, 1)[1]
    names_begin = "# BEGIN generated package names\n"
    names_end = "# END generated package names\n"
    menu_prefix, rest = menu_begin.split(names_begin, 1)
    names = "".join(f"$script:Aegis{key.title()}Name='{values[key]}'\n"
                    for key in ("DATA", "CONFIG", "PROFILES", "ENGINE"))
    menu_begin = menu_prefix + names_begin + names + names_end + rest.split(names_end, 1)[1]
    guide = (BASE / (layout.GUIDE + ".in")).read_text(encoding="utf-8")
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
    generated = {BASE / layout.ENGINE: engine, menu: menu_begin + BEGIN + checks + END + menu_end,
            BASE / layout.GUIDE: guide, BASE / layout.LAUNCHER: launcher}
    minimum, default, maximum = VERIFICATION_ITERATIONS
    for name in ("Test-AegisServer.ps1", "Test-WindowsPreflight.ps1"):
        path = BASE / "verification" / name
        source = path.read_text(encoding="utf-8-sig")
        source, count = re.subn(r"\[ValidateRange\(\d+,\d+\)\]\[int\]\$Iterations=\d+",
                                lambda _: f"[ValidateRange({minimum},{maximum})][int]$Iterations={default}",
                                source)
        if count != 1:
            raise ValueError(f"Missing verification iteration parameter in {name}")
        keys = ("ENGINE", "CONFIG") if name == "Test-AegisServer.ps1" else ("ENGINE",)
        for key in keys:
            source, count = re.subn(r"(?m)'[^'\r\n]+'(?=(?: \})? # package:" + key + r"$)",
                                    lambda _: f"'{values[key]}'", source)
            if count != (2 if name == "Test-WindowsPreflight.ps1" else 1):
                raise ValueError(f"Missing package name {key} in {name}")
        generated[path] = source
    return generated


def generated_bytes():
    for path, text in generated_files().items():
        current = path.read_bytes() if path.exists() else b""
        if path in (BASE / layout.ENGINE, BASE / layout.MENU):
            newline, encoding = "\r\n", "utf-8-sig"
        elif path == BASE / layout.GUIDE:
            newline, encoding = "\r\n", "utf-8-sig"
        elif path == BASE / layout.LAUNCHER:
            newline, encoding = "\r\n", "ascii"
        else:
            newline = "\r\n" if b"\r\n" in current else "\n"
            encoding = "utf-8-sig" if current.startswith(b"\xef\xbb\xbf") else "utf-8"
        yield path, text.replace("\n", newline).encode(encoding)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for path, data in generated_bytes():
        if args.check:
            if not path.is_file() or path.read_bytes() != data:
                parser.exit(1, f"Generated runtime is stale: {path.name}\n")
        else:
            path.write_bytes(data)
        print(path.name, len(data), "bytes")


if __name__ == "__main__":
    main()
