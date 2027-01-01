"""Check both verified release hosts independently for a configured standalone build."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPSConnection, HTTPException
import json
import os
from pathlib import Path
import re
import sys
import time

# Keep the manager profile identity independent of the standalone update host.
PROFILE = "linkssy2/Wet-Wetter-Edition"
GITHUB = "linkssy2/Wet-Wetter-Edition"
PROJECT = "linkssy4/wet-wetter-edition"
IDENTITY_REPO = PROFILE
API = "/api/v4/projects/90893318"
AGENT = "Wet-Launcher"
RELEASE = Path(__file__).with_name("release.json")
LIMIT = 1024 * 1024
PLATFORM = "Linux" if (RELEASE.parent / "linux/setup.py").is_file() else "Windows"
UNAVAILABLE = "Check unavailable. Check your connection and try again."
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
    image = package_root(tag) + "-Linux-x86_64.AppImage"
    if os.environ.get("WET_APPIMAGE") == "1":
        return (image,)
    names = (package_name(tag), package_name(tag, qualified=True))
    return names + (package_root(tag) + ".zip",) if PLATFORM == "Windows" else names + (image,)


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


def cooldown(host):
    cache = os.environ.get("LOCALAPPDATA" if os.name == "nt" else "XDG_CACHE_HOME")
    return (Path(cache) if cache else Path.home() / ".cache") / AGENT / (host + ".retry")


def check_limit(host, response=None):
    # Check and Install use separate helper processes. Keep backoff per service.
    try:
        path = cooldown(host)
        if response is None:
            if path.is_file() and float(path.read_text("ascii")) > time.time():
                raise HTTPException("Rate limited. Try again later.")
            return
        retry = response.getheader("Retry-After")
        if not isinstance(retry, str):
            return
        until = time.time() + int(retry) if retry.isdigit() else parsedate_to_datetime(retry).timestamp()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(until), "ascii")
    except (OSError, ValueError, OverflowError, TypeError, RuntimeError):
        pass  # A read-only cache must not disable checks.


def fetch(host, path, limit):
    check_limit(host)
    client = HTTPSConnection(host, timeout=8)
    try:
        client.request("GET", path, headers={"User-Agent": AGENT, "Accept-Encoding": "identity"})
        response = client.getresponse()
        if response.status != 200:
            check_limit(host, response)
            raise HTTPException("Release service unavailable.")
        data = response.read(limit + 1)
    finally:
        client.close()
    if len(data) > limit:
        raise ValueError("Oversized release metadata.")
    return data


def gitlab(path, limit):
    return fetch("gitlab.com", path, limit)


def github():
    return fetch("api.github.com", f"/repos/{GITHUB}/releases?per_page=30", LIMIT)


def candidate(source):
    gh = source == "GitHub"
    rows = json.loads(github() if gh else gitlab(API + "/releases?per_page=30", LIMIT))
    if not isinstance(rows, list):
        raise ValueError("Invalid release list.")
    best = None
    now = datetime.now(timezone.utc)
    for row in rows:
        if not isinstance(row, dict):
            continue
        required = ("draft", "prerelease") if gh else ("upcoming_release",)
        if any(flag not in row for flag in required) or any(
                row.get(flag, False) is not False for flag in ("draft", "prerelease", "upcoming_release")):
            continue
        tag = row.get("tag_name")
        number = version(tag)
        if not number or not tag.startswith("v"):
            continue
        stamp = row.get("published_at" if gh else "released_at")
        if not isinstance(stamp, str):
            continue
        try:
            published = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            if published.tzinfo is None or published > now:
                continue
        except (ValueError, OverflowError):
            continue
        assets = row.get("assets")
        if gh:
            page = f"https://github.com/{GITHUB}/releases/tag/{tag}"
            if row.get("html_url") != page:
                continue
        else:
            page = f"https://gitlab.com/{PROJECT}/-/releases/{tag}"
            links = row.get("_links")
            if not isinstance(links, dict) or links.get("self") != page or not isinstance(assets, dict):
                continue
            assets = assets.get("links")
        if not isinstance(assets, list):
            continue
        matches = [a for a in assets if isinstance(a, dict) and a.get("name") in package_names(tag)]
        if len(matches) == 1 and (not best or number > best[0]):
            best = number, tag, page, row, matches[0]
    return best


def github_asset(tag, asset):
    name = asset["name"]
    url = f"https://github.com/{GITHUB}/releases/download/{tag}/{name}"
    size, digest = asset.get("size"), asset.get("digest")
    if (asset.get("state") == "uploaded" and asset.get("browser_download_url") == url
            and type(size) is int and 0 < size <= 2 << 30
            and isinstance(digest, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
        return dict(name=name, url=url, size=size, digest=digest)


def latest_release(repo, installed=(0, 0, 0)):
    if repo != IDENTITY_REPO or os.environ.get("RECOMPLAUNCHER") == "1":
        raise ValueError("Unexpected standalone release configuration.")
    failed, releases = [], []
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = {pool.submit(candidate, host): host for host in ("GitLab", "GitHub")}
        for job in as_completed(jobs):
            host = jobs[job]
            try:
                result = job.result()
                if result:
                    releases.append((*result, host))
            except (OSError, HTTPException, ValueError, RecursionError):
                failed.append(host)
    selected = None
    for number, tag, page, row, asset, host in sorted(releases, key=lambda r: r[0], reverse=True):
        if number <= installed or (selected and number < version(selected["tag_name"])):
            break
        try:
            item = github_asset(tag, asset) if host == "GitHub" else install_asset(row)
        except (OSError, HTTPException):
            failed.append(host)
            continue
        if not item:
            raise ValueError(f"Could not verify the {host} release. Check again.")
        if selected is None:
            selected = dict(tag_name=tag, item=item, page=page)
        else:
            primary = selected["item"]
            if tag != selected["tag_name"] or any(primary[k] != item[k] for k in ("name", "size", "digest")):
                raise ValueError("Conflicting release packages. Check again later.")
            primary["mirror"] = item["url"]
            selected["alternate"] = page
    if len(failed) == 2:
        raise HTTPException(UNAVAILABLE)
    note = f"{failed[0]} unavailable." if failed else ""
    if selected:
        return dict(selected, note=note)
    return dict(tag_name=None, note=note, empty=not releases)


def asset_path(url, tag, name):
    if (not isinstance(url, str) or not version(tag) or not tag.startswith("v")
            or not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,160}", name)):
        raise ValueError("Invalid update link.")
    prefix = f"/{PROJECT}/-/raw/"
    suffix = f"/{tag}/{name}?inline=false"
    match = re.fullmatch(re.escape("https://gitlab.com" + prefix) + "([a-f0-9]{40})" + re.escape(suffix), url)
    if not match:
        raise ValueError("Unexpected GitLab release URL.")
    return prefix + match[1] + suffix, match[1]


def verified_asset(release, name):
    tag = release["tag_name"]
    assets = release.get("assets")
    if not isinstance(assets, dict) or not isinstance(assets.get("links"), list):
        return None
    matches = [a for a in assets["links"] if isinstance(a, dict) and a.get("name") == name]
    if len(matches) != 1:
        return None
    path, commit = asset_path(matches[0].get("url"), tag, name)
    data = gitlab(f"{API}/repository/files/{tag}%2F{name}/raw?ref={commit}&lfs=false", 1024)
    pointer = re.fullmatch(rb"version https://git-lfs\.github\.com/spec/v1\noid sha256:([a-f0-9]{64})\nsize ([1-9][0-9]{0,9})\n", data)
    if pointer and int(pointer[2]) <= 2 << 30:
        return dict(name=name, url=matches[0]["url"], path=path, size=int(pointer[2]),
                    digest="sha256:" + pointer[1].decode("ascii"))


def install_asset(release):
    tag = release.get("tag_name")
    assets = release.get("assets")
    if not version(tag) or not isinstance(assets, dict) or not isinstance(assets.get("links"), list):
        return None
    names = package_names(tag)
    matches = [a for a in assets["links"] if isinstance(a, dict) and a.get("name") in names]
    if len(matches) == 1:
        return verified_asset(release, matches[0]["name"])


def manual_update(release):
    # Verify an anonymous release page before directing a player to a manual replacement.
    for page in (release["page"], release.get("alternate")):
        if not page:
            continue
        host, _, path = page.removeprefix("https://").partition("/")
        client = HTTPSConnection(host, timeout=8)
        try:
            client.request("HEAD", "/" + path, headers={"User-Agent": AGENT})
            response = client.getresponse()
            if response.status == 200:
                note = release["note"]
                if page != release["page"]:
                    note = "Using the alternate release page."
                return (f'Version {release["tag_name"]} is available. '
                        + (note + " " if note else "") + f'Download {release["item"]["name"]} manually from {page}')
            check_limit("api.github.com" if host == "github.com" else host, response)
        except (OSError, HTTPException):
            pass
        finally:
            client.close()
    return UNAVAILABLE


def check():
    if os.environ.get("RECOMPLAUNCHER") == "1":
        return "RecompLauncher manages updates for this installation."
    try:
        info = release_info(RELEASE)
    except FileNotFoundError:
        return OFFLINE
    if not info or not info[0]:
        return OFFLINE
    repo, current, installed = info
    try:
        release = latest_release(repo, installed)
    except HTTPException:
        return UNAVAILABLE
    tag, note = release["tag_name"], release["note"]
    if not tag:
        if note:
            return note + " No newer package found on the other service. Retry later."
        if release["empty"]:
            return "No numbered release is available for this platform."
        return f"Version {current.removeprefix('v')} is up to date."
    payload = RELEASE.parent
    if payload.name == "payload" and not release["item"]["name"].endswith(".AppImage"):
        return "update|" + tag + ("|" + note if note else "")
    return manual_update(release)


def main():
    try:
        print(check())
    except (ValueError, OSError, HTTPException, RecursionError):
        print("Check unavailable. Verify release settings and package integrity, then try again.")
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
