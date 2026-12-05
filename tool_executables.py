"""Executable discovery and smoke strategy for catalog tools.

These names describe what to look for after installation. They never admit a pin.
"""
EXECUTABLES = {
    "notepad++": "notepad++.exe", "winmerge": "WinMergeU.exe", "jq": "jq.exe",
    "ripgrep": "rg.exe", "fd": "fd.exe", "fzf": "fzf.exe", "bat": "bat.exe",
    "sd": "sd.exe", "yq": "yq_windows_amd64.exe", "delta": "delta.exe",
    "hyperfine": "hyperfine.exe", "7zr": "7zr.exe", "7zip": "7zFM.exe",
    "everything": "Everything.exe", "grepwin": "grepWin.exe",
    "miller": "mlr.exe", "dasel": "dasel.exe",
}
GREPWIN_ALTERNATES = ("grepWin64.exe", "grepWin-x64.exe")
GREPWIN_LIVE_PATTERN = r"^grepWin.*\.exe$"
SMOKE_PROBES = {
    "7zr": "banner", "7zip": "presence", "everything": "presence",
    "grepwin": "presence", "miller": "csv-to-json", "dasel": "json-query",
}
