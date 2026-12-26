"""Check WET F3 channel order against a D3D12 replay of the same scene.

Pass explicit present.bmp paths or out/tests run names. Run names use the
last Chapter 1 capture, after the pause menu closes. This checks the game
image before window scaling and overlays, not a desktop screenshot.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct

TESTS = Path(__file__).resolve().parents[1] / "out/tests"


def capture(value, reference=False):
    path = Path(value)
    if not path.exists() and path.name == value:
        path = TESTS / value
    if path.is_dir():
        frames = sorted(path.glob("captures/frame_*/present.bmp"), key=lambda p: int(p.parent.name[6:]))
        if not frames:
            raise ValueError(f"No present.bmp captures in {path}")
        path = frames[-1]
    else:
        frames = None
    path = path.resolve(strict=True)
    renderer = "unlabelled BMP"
    if path.parent.parent.name == "captures":
        report = json.loads((path.parents[2] / "run.json").read_bytes())
        if report["status"] != "passed" or report["exit"] != 0 or report.get("forced"):
            raise ValueError(f"Incomplete replay at {path.parents[2]}")
        if frames and len(report["options"]["capture"]) != len(frames):
            raise ValueError(f"Missing replay frames in {path.parents[2]}")
        renderer = report["options"]["renderer"]
        if renderer not in ("d3d11", "d3d12", "vulkan") or reference and renderer != "d3d12":
            raise ValueError(f"Unexpected renderer {renderer} for {path}")

    return bmp(path, renderer)


def bmp(path, renderer):
    data = path.read_bytes()
    if len(data) < 54:
        raise ValueError(f"Truncated BMP header in {path}")
    tag, size, offset, header, w, h, planes, bits, compression = struct.unpack_from("<2sI4xIIiiHHI", data)
    if ((tag, size, offset, header, planes, bits, compression) != (b"BM", len(data), 54, 40, 1, 32, 0)
            or w <= 0 or h >= 0 or len(data) != offset + w * -h * 4):
        raise ValueError(f"Expected a complete top-down 32-bit WET capture at {path}")
    # The raw SDK BMP rows are B,G,R,A. Ignore alpha, which may differ across backends.
    rgb = tuple(data[offset + channel::4] for channel in (2, 1, 0))
    means = " ".join(f"{sum(c) / len(c):.3f}" for c in rgb)
    print(f"{renderer} {path}\n  sha256 {hashlib.sha256(data).hexdigest()}\n  {w}x{-h} mean RGB {means}")
    return path, (w, -h), rgb


def resolve_order(candidate):
    """Compare the final Chapter 1 colour resolve's source rectangle, before the copy."""
    path, (w, h), rgb = candidate
    draws = (path.parent / "draws.txt").read_text(encoding="utf-8")
    last = re.split(r"(?m)^(?=\d{4,} )", draws)[-1]
    match = re.match(r"(\d+) resolve colour \d+ to ([\dA-F]{8}) format 6\n"
                     rf" +rect 0 0 {w} {h} at 0 0 bias 0 clear 0 ", last)
    if not match:
        raise ValueError("Expected the final full-size, unscaled Chapter 1 colour resolve in draws.txt")
    source = path.with_name(f"{match[1]}_resolve_{match[2]}.bmp")
    _, (pitch, height), channels = bmp(source, "pre-copy source")
    if pitch < w or height < h:
        raise ValueError("Resolve rectangle outside its source")
    raw = tuple(b"".join(c[y*pitch:y*pitch+w] for y in range(h)) for c in channels)
    print(f"  {w*h*3} RGB bytes compared, exact match {raw == rgb}, exact R/B exchange {raw[::-1] == rgb}")
    if (raw == rgb) == (raw[::-1] == rgb):
        raise ValueError("No unique exact channel ordering between source and present")
    return raw == rgb


def compare(reference, candidate):
    path, size, (r, g, b) = reference
    other, dims, (tr, tg, tb) = candidate
    if other.samefile(path) or size != dims:
        raise ValueError("Use distinct captures of the same dimensions")

    direct = swapped = strong = same = reversed_rb = 0
    for red, blue, test_red, test_blue in zip(r, b, tr, tb):
        direct += abs(red - test_red) + abs(blue - test_blue)
        swapped += abs(red - test_blue) + abs(blue - test_red)
        diff = red - blue
        if abs(diff) >= 32:
            strong += 1
            order = diff * (test_red - test_blue)
            same += order > 0
            reversed_rb += order < 0
    green = sum(abs(a - b) for a, b in zip(g, tg))
    direct = (direct + green) / (3 * len(r))
    swapped = (swapped + green) / (3 * len(r))
    green /= len(r)
    print(f"  RGB mean absolute error as stored {direct:.3f}, R/B exchanged {swapped:.3f}, green {green:.3f}")
    print(f"  |R-B| >= 32 in {strong}/{len(r)} reference pixels, same order {same}, reversed {reversed_rb}")
    # Compare all pixels for scene similarity. Only vote on channel order
    # where the reference has clear colour. Grey pixels cannot decide it.
    if strong < max(256, len(r) // 20):
        raise ValueError("Too few reference pixels distinguish red from blue")
    print(f"  Channel agreement as stored {same/strong:.2%}, R/B exchanged {reversed_rb/strong:.2%}")
    if green > 10 or min(direct, swapped) > 10:
        raise ValueError("Frames differ too much. Select the same tutorial or menu in both runs")
    if abs(direct - swapped) < 4:
        raise ValueError("Neither channel ordering has a clear error advantage")
    if direct < swapped and same >= strong * 0.9:
        return True
    if swapped < direct and reversed_rb >= strong * 0.9:
        return False
    raise ValueError("Fewer than 90% of the colour samples support the lower-error ordering")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", help="D3D12 test name, run directory or present.bmp")
    parser.add_argument("replay", nargs="+", help="test name, run directory or present.bmp to compare")
    parser.add_argument("--resolve", action="store_true",
                        help="also check the exact final pre-copy RGB bytes in each full D3D11/Vulkan replay")
    args = parser.parse_args()
    errors = (ValueError, OSError, KeyError, TypeError)
    try:
        ref = capture(args.reference, reference=True)
    except errors as error:
        parser.exit(2, f"INCONCLUSIVE reference: {error}\n")
    result = 0
    for value in args.replay:
        try:
            candidate = capture(value)
            correct = compare(ref, candidate)
            if args.resolve and resolve_order(candidate) != correct:
                raise ValueError("The D3D12 and pre-copy comparisons disagree")
            if correct:
                print("PASS channel order matches D3D12")
            else:
                print("FAIL red and blue exchanged relative to D3D12")
                result = 1
        except errors as error:
            print(f"INCONCLUSIVE {value}: {error}")
            if not result:
                result = 2
    return result


if __name__ == "__main__":
    raise SystemExit(main())
