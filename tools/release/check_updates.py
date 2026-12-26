"""Read the published GitHub releases for a configured standalone build."""
from http.client import HTTPConnection, HTTPSConnection, HTTPException
import json
import os
from pathlib import Path
import re
import sys

RELEASE = Path(__file__).with_name("release.json")
LIMIT = 1024 * 1024
PACKAGE = "WET-Windows.zip"
OFFLINE = "This private build has no release feed configured."


def version(tag):
    if isinstance(tag, str) and re.fullmatch(r"v?(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){1,2}", tag):
        parts = tuple(map(int, tag.removeprefix("v").split(".")))
        return parts + (0,) * (3 - len(parts))


def release_info(path):
    return parse_release(path.read_text(encoding="utf-8"))


def parse_release(text):
    info = json.loads(text)
    if info == {"repo": None, "version": None}:
        return None
    if not isinstance(info, dict) or set(info) != {"repo", "version"}:
        raise ValueError
    repo, current = info.get("repo"), info.get("version")
    installed = version(current)
    if installed and repo is None:
        return repo, current, installed
    if not installed or not isinstance(repo, str) or not re.fullmatch(
            r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/(?!\.{1,2}$)[a-zA-Z0-9_.-]{1,100}", repo):
        raise ValueError

    return repo, current, installed


def private_test(repo):
    # Only a feedless build in the designated disposable directory may use the
    # loopback mirror. The allowed ZIP digest is pinned outside the HTTP reply.
    root = RELEASE.parents[2]
    port = os.environ.get("WET_QA_PORT", "")
    if repo is not None or not port or os.environ.get("WET_QA_INSTALL") != str(root):
        return None
    marker = root.parent / ".wet-qa.json"
    if not marker.is_file() or marker.resolve() != marker or root.resolve() != root:
        return None
    job = json.loads(marker.read_text(encoding="utf-8"))
    if (not isinstance(job, dict) or not port.isdecimal() or not 1024 <= int(port) <= 65535
            or job.get("port") != int(port) or not re.fullmatch("[a-f0-9]{64}", str(job.get("sha256")))):
        raise ValueError("Invalid local test settings.")
    return job


def latest_release(repo):
    test = private_test(repo)
    if not repo and not test:
        raise ValueError(OFFLINE)
    path = f"/repos/{repo or 'fixture/WET'}/releases?per_page=100"
    if test:
        client = HTTPConnection("127.0.0.1", test["port"], timeout=8)
        path = "/api.github.com" + path
    else:
        client = HTTPSConnection("api.github.com", timeout=8)
    try:
        client.request("GET", path,
                       headers={"Accept": "application/vnd.github+json", "User-Agent": "WET-Windows"})
        response = client.getresponse()
        if response.status != 200:
            raise HTTPException
        data = response.read(LIMIT + 1)
    finally:
        client.close()
    if len(data) > LIMIT:
        raise ValueError
    rows = json.loads(data)
    if not isinstance(rows, list):
        raise ValueError
    latest, release = None, None
    for row in rows:
        if not isinstance(row, dict) or type(row.get("draft")) is not bool:
            raise ValueError
        if row["draft"] or row.get("prerelease") is not False or not row.get("published_at"):
            continue
        if not isinstance(row["published_at"], str) or not isinstance(row.get("tag_name"), str):
            raise ValueError
        candidate = version(row.get("tag_name"))
        if candidate and (latest is None or candidate > latest):
            latest, release = candidate, row
    return release


def install_asset(release):
    assets = release.get("assets")
    if not isinstance(assets, list):
        return None
    matches = [a for a in assets if isinstance(a, dict) and a.get("name") == PACKAGE]
    if len(matches) == 1:
        item = matches[0]
        if (item.get("state") == "uploaded" and type(item.get("size")) is int
                and 0 < item["size"] <= 2 << 30
                and re.fullmatch("sha256:[0-9a-f]{64}", str(item.get("digest")))):
            return item


def check():
    if os.environ.get("RECOMPLAUNCHER") == "1":
        return "RecompLauncher manages updates for this installation."
    try:
        info = release_info(RELEASE)
    except FileNotFoundError:
        return OFFLINE
    if not info:
        return OFFLINE
    repo, current, installed = info
    if not repo and not private_test(repo):
        return OFFLINE
    release = latest_release(repo)
    if release is None:
        return "No numbered GitHub release has been published yet."
    tag = release["tag_name"]
    if version(tag) > installed:
        if RELEASE.parent.name == "payload" and install_asset(release):
            return "update|" + tag
        return f"Version {tag.removeprefix('v')} has no verified Windows ZIP. Check again later."
    return f"Version {current.removeprefix('v')} is up to date."


def main():
    try:
        print(check())
    except (ValueError, OSError, HTTPException, RecursionError):
        print("Could not check GitHub releases. Check your connection and release settings, then try again.")
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())

