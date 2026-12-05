"""Refresh or check the CI policy values embedded in GitHub Actions YAML."""
import argparse
import ast
import json
from pathlib import Path
import re

REPO = Path(__file__).resolve().parents[1]
POLICY_PATH = ".github/ci-policy.json"
LIVE_WORKFLOW = ".github/workflows/live-windows-smoke.yml"


def policy():
    return json.loads((REPO / POLICY_PATH).read_text(encoding="utf-8"))


def windows_python_versions(values):
    return [values["minimumPython"], *values["additionalWindowsPython"]]


def live_dependencies(workflow_source):
    # These files are consumed as data or via the core CLI. Follow the named
    # scenario scripts, their script-relative calls, and local Python imports.
    core_path = "portakit.py"
    core = ast.parse((REPO / core_path).read_text(encoding="utf-8"))
    catalog, = (ast.literal_eval(node.value) for node in core.body
                if isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "CATALOG_NAME")
    dependencies = {LIVE_WORKFLOW, POLICY_PATH, "scripts/sync_ci_policy.py",
                    core_path, "tool_executables.py", catalog, "toolsets.json"}
    pending = set(re.findall(r"scripts/[\w.-]+\.(?:ps1|py)\b", workflow_source))
    while pending:
        relative = pending.pop()
        if relative in dependencies:
            continue
        dependencies.add(relative)
        path = REPO / relative
        source = path.read_text(encoding="utf-8-sig")
        if path.suffix == ".ps1":
            pending.update("scripts/" + name for name in
                           re.findall(r'Join-Path \$scriptDir ["\']([\w.-]+\.(?:ps1|py))["\']',
                                      source))
        else:
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.Import):
                    modules = [item.name for item in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    modules = [node.module]
                else:
                    continue
                pending.update(candidate for module in modules
                               for candidate in (f"{module}.py", f"scripts/{module}.py")
                               if (REPO / candidate).is_file())
    return sorted(dependencies)


def render(name, source, values):
    def action(match):
        step = match["action"]
        pin = values["actions"][step]
        if not re.fullmatch(r"[0-9a-f]{40}", pin["sha"]):
            raise ValueError("Action must have a full lowercase SHA: " + step)
        return f"uses: actions/{step}@{pin['sha']} # {pin['version']}"

    def setting(key, old, value):
        nonlocal source
        source, count = re.subn(rf"(?m)^( +{key}: ){old}$",
                                lambda m: m[1] + str(value), source)
        return count

    def required(key, old, value, expected):
        # A deleted hardening line must fail, not render as up to date.
        if setting(key, old, value) != expected:
            raise ValueError(f"Expected {expected} {key} setting(s) in workflow: {name}")

    source = re.sub(r"uses: actions/(?P<action>[\w-]+)@[^\n]+", action, source)
    required("contents", r".+", values["contentsPermission"], 1)
    required("cancel-in-progress", r".+", json.dumps(values["cancelSuperseded"]), 1)
    required("persist-credentials", r".+", json.dumps(values["persistCheckoutCredentials"]),
             source.count("uses: actions/checkout@"))
    if name == "windows-tests":
        matrix = ", ".join(repr(version) for version in windows_python_versions(values))
        if setting("python-version", r"\[.*\]", f"[{matrix}]") != 1:
            raise ValueError("Missing Windows Python matrix")
    else:
        if setting("python-version", r".+", repr(values["minimumPython"])) != 1:
            raise ValueError("Missing workflow Python version: " + name)

    for job, minutes in values["jobTimeoutMinutes"][name].items():
        source, count = re.subn(
            rf"(?m)(^  {job}:\n(?:^    [^\n]*\n)*?^    timeout-minutes: )[^\n]+",
            lambda m: m[1] + str(minutes), source)
        if count != 1:
            raise ValueError("Missing job timeout: " + job)
    if name == "live-windows-smoke":
        uploads = source.count("uses: actions/upload-artifact@")
        if not uploads:
            raise ValueError("Missing live evidence upload steps")
        required("retention-days", r".+", values["liveArtifactRetentionDays"], uploads)
        paths = "".join(f"      - {path}\n" for path in live_dependencies(source))
        source, count = re.subn(r"(?m)(^    paths:\n)(?:^      - [^\n]+\n)+",
                                lambda m: m[1] + paths, source)
        if count != 1:
            raise ValueError("Missing live workflow dependency path filter")
    return source


def generated_workflows():
    values = policy()
    for name in values["jobTimeoutMinutes"]:
        path = REPO / ".github" / "workflows" / (name + ".yml")
        yield path, render(name, path.read_text(encoding="utf-8"), values)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    stale = []
    for path, expected in generated_workflows():
        current = path.read_bytes()
        if current.decode("utf-8").replace("\r\n", "\n") == expected:
            continue
        if args.check:
            stale.append(path)
        else:
            newline = "\r\n" if b"\r\n" in current else "\n"
            path.write_text(expected, encoding="utf-8", newline=newline)
    if stale:
        parser.exit(1, "CI policy drift in " + ", ".join(path.name for path in stale) + "\n")


if __name__ == "__main__":
    main()
