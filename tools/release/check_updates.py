"""Read the published GitHub releases for a configured standalone build."""
from http.client import HTTPSConnection, HTTPException
import json
import os
from pathlib import Path
import re
import sys

RELEASE = Path(__file__).with_name("release.json")
LIMIT = 1024 * 1024
PLATFORM = "Linux" if (RELEASE.parent / "linux/setup.py").is_file() else "Windows"
PROJECT = "linkssy2/Wet-Wetter-Edition"
RESTRICTED = "Private or unavailable release feed. Check GitHub access for Wet: Wetter Edition."
OFFLINE = "This private build has no release feed configured."


def version(tag):
    if isinstance(tag, str) and re.fullmatch(r"v?(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){1,2}", tag):
        parts = tuple(map(int, tag.removeprefix("v").split(".")))
        return parts + (0,) * (3 - len(parts))


def package_root(tag):
    if not version(tag):
        raise ValueError("Invalid release version.")
    return "Wet-Wetter-Edition-" + tag.removeprefix("v")


def package_name(tag, platform=PLATFORM, *, qualified=False):
    root = package_root(tag)
    if platform == "Linux":
        return root + ("-Linux-x86_64.tar.gz" if qualified else ".tar.gz")
    if qualified:
        return root + "-Windows-x64.zip"
    return root + ("-windows.zip" if version(tag) >= (0, 1, 1) else ".zip")


def package_names(tag):
    # Keep earlier release names readable. An offer must match exactly one asset.
    names = (package_name(tag), package_name(tag, qualified=True))
    return names + (package_root(tag) + ".zip",) if PLATFORM == "Windows" else names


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


def api_headers(repo):
    # Use only an explicitly supplied WET credential and only on api.github.com.
    headers = {"Accept": "application/vnd.github+json", "User-Agent": f"WET-{PLATFORM}"}
    token = os.environ.get("WET_GITHUB_TOKEN") if repo == PROJECT else None
    if token:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", token):
            raise ValueError("Invalid WET GitHub token format.")
        headers["Authorization"] = "Bearer " + token
    return headers


class FeedAccessError(HTTPException):
    pass


def latest_release(repo):
    if not repo:
        raise ValueError(OFFLINE)
    path = f"/repos/{repo}/releases?per_page=100"
    client = HTTPSConnection("api.github.com", timeout=8)
    try:
        client.request("GET", path, headers=api_headers(repo))
        response = client.getresponse()
        if response.status in (401, 404):
            raise FeedAccessError(RESTRICTED)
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
    tag = release.get("tag_name")
    if not isinstance(assets, list) or not version(tag):
        return None
    wanted = package_names(tag)
    matches = [a for a in assets if isinstance(a, dict) and a.get("name") in wanted]
    if len(matches) == 1:
        item = matches[0]
        if (item.get("state") == "uploaded" and type(item.get("size")) is int
                and 0 < item["size"] <= 2 << 30
                and re.fullmatch("sha256:[0-9a-f]{64}", str(item.get("digest")))):
            return item


def check():
    if os.environ.get("RECOMPLAUNCHER") == "1":
        return "RecompLauncher manages updates for this installation."
    if os.environ.get("WET_APPIMAGE") == "1":
        return "Replace the AppImage to update WET."
    try:
        info = release_info(RELEASE)
    except FileNotFoundError:
        return OFFLINE
    if not info:
        return OFFLINE
    repo, current, installed = info
    if not repo:
        return OFFLINE
    try:
        release = latest_release(repo)
    except FeedAccessError:
        return RESTRICTED
    if release is None:
        return "No numbered GitHub release has been published yet."
    tag = release["tag_name"]
    if version(tag) > installed:
        if RELEASE.parent.name == "payload" and install_asset(release):
            return "update|" + tag
        return f"Version {tag.removeprefix('v')} has no verified {PLATFORM} package. Check again later."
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

