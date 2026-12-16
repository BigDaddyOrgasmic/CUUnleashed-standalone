#!/usr/bin/env python3
"""Move the upstream pin to a newer ChameleonUnleashed release.

The pin carries the tag, the BLE API version and the hashes of the two headers
the contract suite checks. Headers are fetched from the tag and hashed here, so
a human only reviews the result.
"""

import argparse
import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PIN = ROOT / "software/android/upstream.json"
RAW = (
    "https://raw.githubusercontent.com/SecLabz/ChameleonUnleashed/{tag}/firmware/{path}"
)
LATEST = "https://api.github.com/repos/SecLabz/ChameleonUnleashed/releases/latest"
API = re.compile(r"#define\s+BLE_API_VERSION\s+(\d+)u")
VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)")


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "cu-unleashed-pin"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def version(tag):
    match = VERSION.match(tag)
    if not match:
        raise ValueError("Unreadable upstream tag: " + tag)
    return tuple(int(part) for part in match.groups())


def latest_tag():
    document = json.loads(fetch(LATEST))
    if document.get("draft") or document.get("prerelease"):
        raise ValueError("Latest release is a draft or prerelease")
    return document["tag_name"]


def pin(tag, current, force):
    if version(tag) < version(current["tag"]) and not force:
        print(f"{tag} is older than the pin {current['tag']}; use --force to go back")
        return 0
    headers = {}
    api = None
    for path in current["headers"]:
        data = fetch(RAW.format(tag=tag, path=path))
        headers[path] = hashlib.sha256(data).hexdigest()
        if path.endswith("ble_api.h"):
            match = API.search(data.decode())
            if not match:
                raise ValueError("No BLE_API_VERSION in " + path)
            api = int(match.group(1))
    updated = {"tag": tag, "api": api, "headers": headers}
    if updated == current:
        print(f"upstream pin is current: {tag}")
        return 0
    PIN.write_text(json.dumps(updated, indent=2) + "\n")
    print(f"upstream pin moved to {tag}, BLE API {api}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="tag to pin; default is the latest release")
    parser.add_argument(
        "--latest", action="store_true", help="resolve the latest release"
    )
    parser.add_argument(
        "--force", action="store_true", help="allow a downgrade with --tag"
    )
    args = parser.parse_args()
    current = json.loads(PIN.read_text())
    if args.latest or not args.tag:
        tag = latest_tag()
        if version(tag) <= version(current["tag"]):
            print(f"upstream pin is current: {current['tag']}")
            return 0
    else:
        tag = args.tag
    return pin(tag, current, args.force)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError) as error:
        print(f"upstream pin failed: {error}", file=sys.stderr)
        sys.exit(1)
