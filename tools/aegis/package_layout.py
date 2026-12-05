"""Authored names for the standalone Aegis bundle and sibling user data."""
ENGINE = "Aegis.ps1"
MENU = "Aegis.Menu.ps1"
LAUNCHER = "Start-Aegis.cmd"
CONFIG = "Aegis.Processes.csv"
GUIDE = "README_ko.txt"
LICENSE = "LICENSE.txt"
CHECKSUMS = "SHA256SUMS.txt"
DATA = "aegis-data"
PROFILES = "profiles"
RUNTIME_FILES = (ENGINE, CONFIG, MENU, LAUNCHER, GUIDE, LICENSE)


def release_name(version):
    return "Aegis-" + version
