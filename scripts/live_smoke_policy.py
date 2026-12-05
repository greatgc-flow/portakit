"""Resolve the live smoke scenarios from active pins and toolset profiles."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

if __name__ == "__main__" and sys.flags.safe_path:
    # Isolated Python omits the script directory. Load the local entry point
    # by filename, then reuse its normal imports for the scenario policy.
    _spec = importlib.util.spec_from_file_location("toolsets", Path(__file__).with_name("toolsets.py"))
    toolsets = importlib.util.module_from_spec(_spec)
    sys.modules[_spec.name] = toolsets
    _spec.loader.exec_module(toolsets)
else:
    import toolsets
from offline_assets import original_filename
from tool_executables import EXECUTABLES, GREPWIN_LIVE_PATTERN, SMOKE_PROBES
from office_evidence_format import (
    APPLICATIONS, MANIFEST, NOT_VERIFIED, RESULTS, SIDECAR_SUFFIX, STATUSES, TRANSCRIPT,
)

core = toolsets.core
# Fingerprint of the exact sd catalog version, URL and SHA that produced the
# discrepant banner documented in the October 2026 live smoke. Any repin
# invalidates the exception and must be checked with the real executable.
SD_OBSERVED = ("da72126244bb8dd56db5b0f32fa97da3957056a135dbd897113d802f11c8f2c0", "1.0.0")


def observed_version(tool):
    identity = "\n".join(tool[key] for key in ("version", "url", "sha256"))
    if tool["id"] == "sd" and hashlib.sha256(identity.encode("utf-8")).hexdigest() == SD_OBSERVED[0]:
        return SD_OBSERVED[1]
    return tool["version"]


def scenarios(pins, categories, profiles):
    def profile(name):
        return toolsets.selection([name], [], [], categories, profiles, pins)

    def binary(ident):
        pin = pins[ident]
        return {
            "Id": ident, "Dest": pin["dest"], "Exe": EXECUTABLES[ident],
            "Pattern": GREPWIN_LIVE_PATTERN if ident == "grepwin" else None,
            "Probe": SMOKE_PROBES.get(ident, "version"),
            "Version": pin["version"], "ExpectedVersion": observed_version(pin),
        }

    data = profile("data")
    if "jq" not in data:
        raise ValueError("The live data scenario requires jq")
    return {
        "editors": [binary(ident) for ident in ("notepad++", "winmerge")],
        "data": [binary(ident) for ident in data],
        "lightweight": [binary(ident) for ident in profile("lightweight")],
        "productivity": [dict(binary(ident), Url=pins[ident]["url"], Sha256=pins[ident]["sha256"],
                              Filename=original_filename(pins[ident]["url"]))
                         for ident in profile("portable-productivity")],
        "office": dict(applications=APPLICATIONS, statuses=STATUSES, results=RESULTS,
                       transcript=TRANSCRIPT, manifest=MANIFEST, sidecar=SIDECAR_SUFFIX,
                       notVerified=NOT_VERIFIED,
                       notVerifiedExit=next(code for code in STATUSES if STATUSES[code] == NOT_VERIFIED)),
    }


def main():
    pins = core.load_catalog(core.DEFAULT_CATALOG)
    categories, profiles = toolsets.load_manifest(toolsets.MANIFEST, pins)
    print(json.dumps(scenarios(pins, categories, profiles)))


if __name__ == "__main__":
    main()
