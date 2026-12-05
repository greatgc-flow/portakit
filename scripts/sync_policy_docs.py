"""Refresh or check current Markdown values derived from PortaKit policy."""
import argparse
from collections import Counter
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import my_toolkit as kit
import bounded_process as bounded
import csv_operator_smoke as smoke
import plugin_offline as plugin
import sync_ci_policy as ci
import targz_preflight as duckdb
import xan_zip_preflight as xan
import live_smoke_policy as live
import office_evidence_format as office

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "aegis"))
import dev_build as aegis
import package_layout as aegis_layout

REPO = kit.HERE
core = kit.core
MIB = 1024 * 1024
KIB = 1024


def code_list(values):
    return ", ".join(f"`{value}`" for value in values)


def blocks():
    pins, categories, profiles, known = kit.inventory()
    counts = {state: sum(row["admission"] == state for row in known.values())
              for state in ("PINNED_CATALOG", "OS_BUILTIN", "RESEARCH_ONLY")}
    register = kit.json_file(kit.CANDIDATES)
    canonical_count = len(pins) + len(register["tools"])
    profile_count = sum(not row.get("legacy") for row in profiles.values())
    inventory = (
        f"**{len(pins)} SHA-pinned installable tools**, {len(categories)} primary categories, "
        f"{profile_count} profiles and {canonical_count} canonical register entries. "
        f"**{len(known)} selectable IDs** include {counts['PINNED_CATALOG']} pinned tools, "
        f"{counts['OS_BUILTIN']} OS built-ins and {counts['RESEARCH_ONLY']} research-only tools."
    )
    taxonomy = ["| Canonical ID | Label | Coverage | SHA-pinned IDs |",
                "| --- | --- | --- | --- |"]
    for name, group in categories.items():
        members = code_list(group["tools"]) or "Empty"
        taxonomy.append(f"| `{name}` | {group['label']} | {group['description']} | {members} |")
    selections = ["| Selector | Label | SHA-pinned IDs |", "| --- | --- | --- |"]
    for name, row in profiles.items():
        members = kit.sets.selection([name], [], [], categories, profiles, pins)
        label = row["label"] + (" (frozen alias)" if row.get("legacy") else "")
        selections.append(f"| `{name}` | {label} | {code_list(members) or 'Empty'} |")

    layout = (
        f"- The default `--root` is `{core.DEFAULT_ROOT}` relative to the working directory. "
        f"The adjacent catalog is `{core.CATALOG_NAME}`.",
        f"- ROOT contains managed directories, backups named `{core.backup_name('<dest>')}`, "
        f"and the core receipt `{core.STATE_NAME}`.",
        f"- The core lock is `{core.ROOT_LOCK_NAME}` and the batch lock is "
        f"`{core.TOOLSET_LOCK_NAME}`. Plugin receipts use `{core.PLUGIN_STATE_NAME}`. "
        f"Allowed in-root logs go under `{core.EVIDENCE_DIR}/`.",
        f"- Core cleanup matches `{core.INSTALLER_TEMP_GLOB}`. "
        f"Staging uses `{core.INSTALLER_STAGE_TEMPLATE.format('<id>')}`, downloads use "
        f"`{core.download_name('<id>')}`, and atomic state writes use "
        f"`{core.state_temp_name('<hex>')}`.",
        f"- Destination validation reserves `{core.INSTALLER_PREFIX}*` and "
        f"`*{core.INSTALLER_BACKUP_SUFFIX}` case-insensitively."
    )
    zip_limits = (f"Standard ZIP preflight accepts at most **{core.MAX_ZIP_MEMBERS:,} entries** "
                  f"and **{core.MAX_ZIP_EXPANDED_BYTES // MIB} MiB** of declared expanded content. "
                  f"The compressed vendor download cap is **{core.MAX_DOWNLOAD_BYTES // MIB} MiB**.")
    sfx_limits = (f"The SFX parser caps listing text at {core.MAX_SFX_LISTING_CHARS:,} characters "
                  f"and accepts at most **{core.MAX_SFX_MEMBERS:,} members** and "
                  f"**{core.MAX_SFX_EXPANDED_BYTES // MIB} MiB** of expanded data. "
                  f"Listing and extraction time out after {core.SFX_LIST_TIMEOUT_SECONDS} "
                  f"and {core.SFX_EXTRACT_TIMEOUT_SECONDS} seconds, respectively.")
    plugin_limits = (f"The audit limits plugin tree traversal to {plugin.MAX_PLUGIN_FILES:,} "
                     f"directory entries, depth {plugin.MAX_PLUGIN_LEVELS}, and "
                     f"{plugin.MAX_PLUGIN_BYTES // MIB} MiB of logical file bytes.")
    child_limits = (
        f"The direct child has {bounded.DEFAULT_TIMEOUT} seconds per install by default. "
        f"`--child-timeout SECONDS` accepts 1–{bounded.MAX_TIMEOUT} seconds. "
        f"Each stream is held to {bounded.MAX_CAPTURE // KIB} KiB."
    )
    exits = ["| Exit | error.code | Meaning |", "| --- | --- | --- |"]
    exits.extend(f"| {number} | {'-' if name == 'ok' else name} | {core.EXIT_MEANINGS[name]} |"
                 for name, number in core.EXIT_CODES.items())

    def release(tool, version, name, size, sha):
        return ("| Release | Selected asset | Compressed bytes | SHA-256 from release metadata |\n"
                "| --- | --- | ---: | --- |\n"
                f"| {tool} {version} | `{name}` | {size:,} | `{sha}` |")

    x = xan.official_record()
    d = duckdb.official_pin()
    miller = pins["miller"]
    versions = ci.windows_python_versions(ci.policy())
    version = aegis.release_version()
    archive = aegis_layout.release_name(version) + ".zip"
    launch = f".\\{core.DEFAULT_ROOT}\\{pins['aegis']['dest']}\\{aegis_layout.LAUNCHER}"
    aegis_install = f'python -I portakit.py --archive "D:\\Approved\\{archive}" install aegis'
    lo, default, hi = office.COMPARISON_SECONDS
    sd = pins["sd"]
    options = ["| 옵션 | 기본값 | 컨트롤러 | 플래너 직접 호출 | 네이티브 직접 호출 |",
               "| --- | ---: | --- | --- | --- |"]
    policy = (aegis.BASE / "parts" / "Policy.ps1").read_text(encoding="utf-8-sig")
    for name, value, lower, upper, extra in re.findall(
        r"^ +([A-Za-z]+)=@\{Default=(\d+); Controller=@\((\d+),(\d+)\)([^}]*)\}", policy, re.M
    ):
        ranges = dict(re.findall(r"(Planner|Native)=@\((\d+,\d+)\)", extra))
        controller = f"{lower}–{upper}"
        # These direct-planner options reuse the controller interval.
        if name in ("Margin", "Gap", "MaxCandidates"):
            ranges["Planner"] = f"{lower},{upper}"
        options.append(f"| `{name}` | {value} | {controller} | "
                       f"{ranges.get('Planner', '—').replace(',', '–')} | "
                       f"{ranges.get('Native', '—').replace(',', '–')} |")
    return {
        "aegis-install": f"```powershell\n{aegis_install}\n{launch}\n```",
        "aegis-release": f"이 버전은 `{version}`입니다.",
        "aegis-update": f"```powershell\n{aegis_install.removesuffix('install aegis')}update aegis\n"
                        f"python -I portakit.py remove aegis\n```",
        "aegis-storage": (
            f"메뉴는 형제 폴더 `{aegis_layout.DATA}`에 사용자 규칙 "
            f"`{aegis_layout.CONFIG}`를 준비하고, 저장한 프로필을 "
            f"`{aegis_layout.PROFILES}/`에 보관합니다. 메뉴는 원본 예시를 처음 한 번만 복사하며, 업데이트와 제거는 사용자 데이터를 보존합니다."
        ),
        "aegis-options": "\n".join(options),
        "office-format": (
            f"Comparison timeout defaults to {default} seconds and accepts {lo}–{hi} seconds. "
            f"The {code_list(office.APPLICATIONS)} rows live in `{office.RESULTS}`. "
            f"The archive contains `{office.MANIFEST}` and uses a `{office.SIDECAR_SUFFIX}` sidecar. "
            + ", ".join(f"`{code}` = `{status}`" for code, status in office.STATUSES.items())
            + "."
        ),
        "sd-smoke": (f"The catalog sd {sd['version']} asset expects `sd --version` to "
                     f"report {live.observed_version(sd)}. The upstream discrepancy exception "
                     "applies only to the exact reviewed pin."),
        "artifact-formats": (f"Accepted artifact types are {code_list(core.ARTIFACT_FORMATS)}. "
                             f"The restricted SFX type is exclusive to `{core.SFX_TOOL_ID}` "
                             f"and requires the separately managed `{core.SFX_PREREQUISITE_ID}` extractor."),
        "evidence-path": f"In-root evidence goes under `ROOT/{core.EVIDENCE_DIR}/`.",
        "inventory": inventory, "taxonomy": "\n".join(taxonomy),
        "profiles": "\n".join(selections), "layout": "\n".join(layout),
        "zip-bounds": zip_limits, "sfx-bounds": sfx_limits, "plugin-bounds": plugin_limits,
        "child-bounds": child_limits, "exits": "\n".join(exits),
        "csv-bounds": (f"`--rows` accepts 1–{smoke.MAX_ROWS:,} (default {smoke.DEFAULT_ROWS:,}). "
                       f"`--timeout-sec` accepts 1–{smoke.MAX_TIMEOUT} seconds "
                       f"(default {smoke.DEFAULT_TIMEOUT}). Each stream keeps up to "
                       f"{smoke.MAX_CAPTURE // KIB} KiB plus an overflow marker byte."),
        "xan-release": release("xan", x["version"], x["assetName"], x["expectedBytes"],
                               x["expectedSha256"]),
        "duckdb-release": release("DuckDB", d["releaseTag"], d["assetName"],
                                  d["assetBytesFromMetadata"], d["sha256FromReleaseMetadata"]),
        "miller-baseline": (f"The installed comparison baseline is the catalog's "
                            f"**Miller {miller['version']}** pin."),
        "recommended-bounds": (f"A recommended profile can contain at most "
                               f"{core.MAX_RECOMMENDED_PLUGINS} downloaded plugins and "
                               f"{core.MAX_RECOMMENDED_BUNDLED_PLUGINS} bundled plugin filenames."),
        "python-support": f"PortaKit requires Python {versions[0]} or later.",
        "python-ci": "The Windows regression matrix runs Python " + " and ".join(versions) + ".",
    }


EXPECTED_BLOCKS = {
    "README.md": "python-support aegis-install inventory exits python-ci",
    "docs/AEGIS.md": "aegis-release aegis-install aegis-storage aegis-options aegis-update",
    "docs/CSV_OPERATOR_SMOKE.md": "csv-bounds",
    "docs/DUCKDB_TARGZ_CSV_ALTERNATIVES.md": "duckdb-release miller-baseline",
    "docs/PERSONAL_KITS.md": "inventory",
    "docs/PLUGIN_OFFLINE_APPLY.md": "plugin-bounds",
    "docs/RELEASE_CHECKLIST.md": "python-support",
    "docs/SPEC.md": "zip-bounds sfx-bounds recommended-bounds layout artifact-formats exits",
    "docs/TOOLSETS.md": "inventory evidence-path child-bounds taxonomy profiles sd-smoke",
    "docs/WINMERGE_OFFICE_ACCEPTANCE.md": "office-format",
    "docs/XAN_ZIP_LOCAL_PREFLIGHT.md": "xan-release",
}


def generated_docs():
    values = blocks()
    pattern = re.compile(
        r"(<!-- policy:(?P<name>[\w-]+) -->\n).*?(\n<!-- /policy:(?P=name) -->)", re.S)
    used = set()
    result = {}
    for path in [REPO / "README.md", *sorted((REPO / "docs").glob("*.md"))]:
        source = path.read_text(encoding="utf-8")
        names = Counter(match["name"] for match in pattern.finditer(source))
        relative = path.relative_to(REPO).as_posix()
        expected = Counter(EXPECTED_BLOCKS.get(relative, "").split())
        if (names != expected or source.count("<!-- policy:") != sum(names.values())
                or source.count("<!-- /policy:") != sum(names.values())):
            raise ValueError(f"Unexpected policy blocks in {relative}: expected {dict(expected)}, found {dict(names)}")
        if names:
            used.update(names)
            result[path] = pattern.sub(lambda m: m[1] + values[m["name"]] + m[3], source)
    if used != values.keys():
        raise ValueError("Unused or undefined documentation policy blocks: " +
                         ", ".join(sorted(used ^ values.keys())))
    return result.items()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    stale = []
    try:
        rendered = generated_docs()
    except (ValueError, KeyError) as exc:
        parser.exit(1, str(exc) + "\n")
    for path, expected in rendered:
        current = path.read_bytes()
        if current.decode("utf-8").replace("\r\n", "\n") == expected:
            continue
        if args.check:
            stale.append(path.name)
        else:
            newline = "\r\n" if b"\r\n" in current else "\n"
            path.write_text(expected, encoding="utf-8", newline=newline)
    if stale:
        parser.exit(1, "Stale documentation: " + ", ".join(stale) + "\n")


if __name__ == "__main__":
    main()
