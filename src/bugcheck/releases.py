"""Finds which release of a package a bug report should be tested on."""

from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime


def stable_releases(package: str) -> dict[str, datetime]:
    """Return the final, non-withdrawn releases on PyPI and when they came out."""
    url = f"https://pypi.org/pypi/{package}/json"
    with urllib.request.urlopen(url, timeout=30) as response:
        return parse_releases(json.load(response))


def parse_releases(pypi: dict) -> dict[str, datetime]:
    releases = {}
    for version, files in pypi["releases"].items():
        available = [file for file in files if not file["yanked"]]
        if available and re.fullmatch(r"\d+(\.\d+)*", version):
            first = min(file["upload_time_iso_8601"] for file in available)
            releases[version] = datetime.fromisoformat(first)
    return releases


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def version_to_test(
    releases: dict[str, datetime], reported: str | None, when: datetime
) -> str | None:
    """Return the version the report is about.

    That is the version it names, if it was out by then. Otherwise it is the
    highest version at the time, not the latest upload, because projects keep
    publishing fixes for older versions.
    """
    available = [version for version, date in releases.items() if date <= when]
    if reported in available:
        return reported
    return max(available, key=version_key, default=None)
