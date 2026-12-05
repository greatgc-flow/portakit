"""Regenerate the standalone Aegis engine and the menu's shared path checks."""
import argparse
import ast
from pathlib import Path


BASE = Path(__file__).resolve().parent
PARTS = ("Header", "Policy", "Profile", "Layout", "Native", "Transaction", "Storage", "Runner")
BEGIN = "# BEGIN shared user path checks\n"
END = "# END shared user path checks\n"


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
    checks = engine.split(BEGIN, 1)[1].split(END, 1)[0]
    menu = BASE / "Aegis.Menu.ps1"
    menu_begin, rest = menu.read_text(encoding="utf-8-sig").split(BEGIN, 1)
    menu_end = rest.split(END, 1)[1]
    return {BASE / "Aegis.ps1": engine, menu: menu_begin + BEGIN + checks + END + menu_end}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for path, text in generated_files().items():
        data = text.replace("\n", "\r\n").encode("utf-8-sig")
        if args.check:
            if path.read_bytes() != data:
                parser.exit(1, f"Generated runtime is stale: {path.name}\n")
        else:
            path.write_bytes(data)
        print(path.name, len(data), "bytes")


if __name__ == "__main__":
    main()
