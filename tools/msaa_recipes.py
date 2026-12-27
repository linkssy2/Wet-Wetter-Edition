"""Generate WET's scene PSO allowlist from measured D3D12 cache additions."""
import argparse
import json
import mmap
from pathlib import Path
import re
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_prepared import REFERENCE, records, wounded_draw
from seed_cache import IMAGE, PH, PIPELINE, ROOT, digest, hash64, require, shader_identity

PLAYTEST = ROOT / 'out/playtest-0.1.5-final/WET-Windows/game'
RUNS = [ROOT / 'out/tests' / name for name in ('resFinal4k', 'resCombat4k', 'hitchH', 'hitchI', 'startupFresh', 'pace14b', 'pace15')]
OUTPUT = ROOT / 'src/common/msaa_recipes.h'


def complete_prefix(stream):
    # Snapshot only complete records of the append-only playtest cache.
    with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        pos = len(PH)
        while pos + PIPELINE.size <= len(data):
            _, vs, ps, blob, _ = PIPELINE.unpack_from(data, pos)
            end = pos + PIPELINE.size + vs + ps + blob
            if end > len(data):
                break
            pos = end
        print(f'Playtest snapshot {pos} bytes, incomplete tail {len(data) - pos}')
        return pos


def keys(path, live=False):
    with path.open('rb') as stream:
        limit = complete_prefix(stream) if live else None
        for key, _, header, payload, _ in records(stream, False, limit):
            _, vs, ps, _, reserved = PIPELINE.unpack(header)
            v, p = struct.unpack_from('<QQ', key)
            require(not reserved and not any(key[-4:]), 'Unexpected PSO layout')
            require(vs and shader_identity(payload[:vs]) == (v, 1), 'Wrong VS identity')
            require(shader_identity(payload[vs:]) == (p, 0) if ps else p == 0, 'Wrong PS identity')
            yield key


def measured(run):
    log = (run / 'logs/wet.log').read_text(errors='replace')
    live = run == PLAYTEST
    require(f'default.xex SHA1 {IMAGE}' in log and (live or 'Exit (0)' in log), f'Unverified run {run}')
    loaded = re.findall(r'D3D12: (\d+) pipelines made from the cache', log)
    counts = set(re.findall(r'D3D12: MSAA (\d+)x', log))
    scales = set(re.findall(r'D3D12: .*render scale ([0-9.]+)', log))
    require(len(loaded) == len(counts) == len(scales) == 1, f'Expected one MSAA mode and scale in {run}')
    samples, scale = int(counts.pop()), float(scales.pop())
    require(samples in (2, 4) and scale > 0, 'Expected a multisample run')
    result = set()
    for i, key in enumerate(keys(run / 'cache/pipelines.bin', live)):
        # Existing warm entries are not evidence of a new draw.
        if i < int(loaded[0]):
            continue
        # PipelineKey is <QQ20I. Only the host samples and slope bias vary.
        if struct.unpack_from('<I', key, 36)[0] != samples:
            continue
        normalized = bytearray(key)
        struct.pack_into('<I', normalized, 36, 1)
        if key[76:80] == struct.pack('<f', 3.0 * scale):
            struct.pack_into('<f', normalized, 76, 3.0)
        elif key[76:80] != bytes(4):
            continue
        result.add(bytes(normalized))
    require(result, f'No measured multisample PSOs in {run}')
    return result


def generate(extra):
    manifest = json.loads((REFERENCE / 'manifest.json').read_bytes())
    spec = manifest['pipelines.bin']
    source = REFERENCE / 'pipelines.bin'
    require(manifest['image_sha1'] == IMAGE and digest(source) == spec['sha256'], 'Stale WET reference')
    ref = set(keys(source))
    require(len(ref) == spec['records'] and all(k[36:40] == struct.pack('<I', 1) for k in ref),
            'Expected a single-sample reference')
    excluded = set(spec['outside_setup'])
    prepared = {k for k in ref if f'{hash64(k):016x}' not in excluded}
    require(len(prepared) == spec['prepared'] and len(prepared) + len(excluded) == len(ref),
            'Unexpected prepared pipelines')
    _, triangles = wounded_draw(prepared)
    ref.add(triangles)
    prepared.add(triangles)
    selected = set()
    for run in [*RUNS, PLAYTEST, *extra]:
        seen = measured(run)
        selected.update(seen & ref)
        print(run, f'measured {len(seen)}, reference {len(seen & ref)}, prepared {len(seen & prepared)}')
    # Only verified additions from gameplay, normalized at the active scale.
    live = set((REFERENCE.parent / 'observed-4x.txt').read_text().splitlines())
    observed = {k for k in ref if f'{hash64(k):016x}' in live}
    require(len(live) == len(observed) == 1052, 'Invalid gameplay draw list')
    selected.update(observed)
    # Most chapter starts were recorded at 1x. Later rooms use other blend
    # and stencil settings on the same scene surfaces. Keep the full draw
    # key, but gate MSAA preparation on the observed attachment formats and
    # depth bias. The backend still negotiates supported samples per GPU.
    def attachments(key):
        return key[16:36], key[76:84]

    supported = {attachments(k) for k in selected}
    print(f'Measured {len(selected)} scene draws with {len(supported)} attachment and bias combinations')
    selected.update(k for k in ref if attachments(k) in supported)
    hashes = sorted({hash64(k) for k in selected})
    require(len(selected) == len(hashes) and len({hash64(k) for k in ref}) == len(ref), 'PSO hash collision')
    print(f'Selected {len(hashes)}/{len(ref)}, available at setup {len(selected & prepared)}/{len(prepared)}, '
          f'scaled slope {sum(any(k[76:80]) for k in selected)}')
    lines = ['// Generated by tools/msaa_recipes.py from compatible WET render states.', '#pragma once',
             '#include <cstdint>', '', 'namespace wet::warmup {', 'constexpr uint64_t kScenePipelines[] = {']
    for i in range(0, len(hashes), 4):
        lines.append('    ' + ', '.join(f'0x{h:016x}ULL' for h in hashes[i:i+4]) + ',')
    lines += ['};', '}  // namespace wet::warmup', '']
    return '\n'.join(lines).encode('ascii')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('extra', type=Path, nargs='*', help='additional trusted WET run directories')
    parser.add_argument('--check', action='store_true', help='verify the current header without writing it')
    args = parser.parse_args()
    header = generate(args.extra)
    if args.check:
        require(OUTPUT.read_bytes() == header, 'Stale MSAA recipes')
    else:
        OUTPUT.write_bytes(header)
    print('msaa_recipes.h SHA256', digest(OUTPUT))
