r"""Measure a running private WET test on Windows 11.

Example: python tools/wet_loopback.py --pid 1234 --seconds 4
Optional --wav out/tests/RUN/effects.wav writes a new file in that run only.
Uses VAD\Process_Loopback exclusively. Windows includes descendants, so reject
test processes with children and discard the sample if a child is detected.
"""
from array import array
import argparse
from contextlib import ExitStack
import ctypes as c
import json
import math
from pathlib import Path
import struct
import threading
import time
import wave

from wet_audio import DWORD, P, _call, _check, _get, _guid, _initialize, _interface


TESTS = Path(__file__).resolve().parents[1] / "out/tests"
RATE = 48000
kernel = c.WinDLL("kernel32", use_last_error=True)
kernel.OpenProcess.restype = kernel.CreateEventW.restype = kernel.CreateToolhelp32Snapshot.restype = P
activate = c.WinDLL("Mmdevapi").ActivateAudioInterfaceAsync
activate.argtypes = (c.c_wchar_p, P, P, P, P)
CLIENT = _guid("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2")
CAPTURE = _guid("C8ADBD64-E71E-48A0-A4DE-185C395CD317")


class ProcessEntry(c.Structure):
    _fields_ = [("size", DWORD), ("usage", DWORD), ("pid", DWORD), ("heap", P), ("module", DWORD),
                ("threads", DWORD), ("parent", DWORD), ("priority", c.c_long), ("flags", DWORD),
                ("name", c.c_wchar * 260)]


def check_process(handle, pid):
    if kernel.WaitForSingleObject(handle, 0) != 258:
        raise RuntimeError("WET process ended")
    snapshot = P(kernel.CreateToolhelp32Snapshot(2, 0))  # TH32CS_SNAPPROCESS
    if snapshot.value == P(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        entry = ProcessEntry(size=c.sizeof(ProcessEntry))
        if not kernel.Process32FirstW(snapshot, c.byref(entry)):
            raise c.WinError(c.get_last_error())
        while True:
            if entry.parent == pid:
                raise RuntimeError("WET has child processes. Discarding process-tree loopback.")
            if not kernel.Process32NextW(snapshot, c.byref(entry)):
                if c.get_last_error() != 18:  # ERROR_NO_MORE_FILES
                    raise c.WinError(c.get_last_error())
                break
    finally:
        kernel.CloseHandle(snapshot)


def test_process(stack, pid, wav):
    process = P(kernel.OpenProcess(0x101000, 0, pid))  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
    if not process:
        raise c.WinError(c.get_last_error())
    stack.callback(kernel.CloseHandle, process)
    path = c.create_unicode_buffer(32768)
    if not kernel.QueryFullProcessImageNameW(process, 0, path, c.byref(DWORD(len(path)))):
        raise c.WinError(c.get_last_error())
    exe = Path(path.value)
    if exe.resolve(strict=True) != exe or exe.parent.parent != TESTS or exe.name.lower() != "wet.exe":
        raise ValueError("PID must be a running out/tests/RUN/WET.exe")
    if wav and (wav.parent.resolve() != exe.parent or wav.suffix.lower() != ".wav" or wav.exists()):
        raise ValueError(f"Choose a new .wav file under {exe.parent}")
    check_process(process, pid)
    return process


# One agile IActivateAudioInterfaceCompletionHandler for this one-shot CLI.
# Keep its vtable and callbacks alive while COM releases its references.
completed = threading.Event()
interfaces = {bytes(_guid(iid)) for iid in (
    "00000000-0000-0000-C000-000000000046",  # IUnknown
    "94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90",  # IAgileObject
    "41D949AB-9862-444A-80F6-C261334DA5EB",  # IActivateAudioInterfaceCompletionHandler
)}
refs = 1


@c.WINFUNCTYPE(DWORD, P)
def add_ref(this):
    global refs
    refs += 1
    return refs


@c.WINFUNCTYPE(DWORD, P)
def release(this):
    global refs
    refs -= 1
    return refs


@c.WINFUNCTYPE(c.c_long, P, P, c.POINTER(P))
def query(this, iid, out):
    if c.string_at(iid, 16) not in interfaces:
        out[0] = None
        return -2147467262  # E_NOINTERFACE
    out[0] = this
    add_ref(this)
    return 0


@c.WINFUNCTYPE(c.c_long, P, P)
def activated(this, operation):
    completed.set()
    return 0


vtable = (P * 4)(*(c.cast(fn, P) for fn in (query, add_ref, release, activated)))
handler = c.cast(vtable, P)


def loopback(stack, pid):
    # VT_BLOB pointing to AUDIOCLIENT_ACTIVATION_PARAMS with activation type
    # PROCESS_LOOPBACK (1), PID and INCLUDE_TARGET_PROCESS_TREE (0).
    params = (DWORD * 3)(1, pid, 0)
    variant = (c.c_uint64 * 3)(65, c.sizeof(params), c.addressof(params))
    operation, client, status = P(), P(), c.c_long()
    completed.clear()
    _check(activate(r"VAD\Process_Loopback", CLIENT, variant, c.byref(handler), c.byref(operation)))
    stack.callback(_call, operation, 2)
    if not completed.wait(5):
        raise TimeoutError("Process loopback activation timed out")
    _check(_call(operation, 3, c.byref(status), c.byref(client)))
    _check(status.value)
    stack.callback(_call, client, 2)
    fmt = struct.pack("<HHIIHHH", 1, 2, RATE, RATE * 4, 4, 16, 0)
    init = c.WINFUNCTYPE(c.c_long, P, DWORD, DWORD, c.c_int64, c.c_int64, P, P)
    methods = c.cast(client, c.POINTER(c.POINTER(P)))[0]
    # Shared, loopback, event-driven and auto-convert to 16-bit stereo.
    _check(init(methods[3])(client, 0, 0x80060000, 0, 0, fmt, None))
    ready = P(kernel.CreateEventW(None, False, False, None))
    if not ready:
        raise c.WinError(c.get_last_error())
    stack.callback(kernel.CloseHandle, ready)
    _check(_call(client, 13, ready))
    capture = _interface(stack, client, 14, CAPTURE)
    _check(_call(client, 10))  # Start
    stack.callback(_call, client, 11)  # Stop
    return capture, ready


def measure(pid, seconds, wav):
    if c.sizeof(P) != 8 or not (0 < pid < 2**32 and 0 < seconds <= 60):
        raise ValueError("Use 64-bit Python, a valid PID and a duration up to 60 seconds")
    pcm = bytearray()
    gaps = 0
    with ExitStack() as stack:
        process = test_process(stack, pid, wav)
        _initialize(stack)
        capture, ready = loopback(stack, pid)
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            wait = kernel.WaitForSingleObject(ready, 100)
            check_process(process, pid)
            if wait == 258:
                continue
            if wait:
                raise c.WinError(c.get_last_error())
            while _get(capture, 5, DWORD):
                data, frames, flags = P(), DWORD(), DWORD()
                _check(_call(capture, 3, c.byref(data), c.byref(frames), c.byref(flags), None, None))
                try:
                    if pcm and flags.value & 1:
                        gaps += 1
                    n = frames.value * 4
                    pcm += bytes(n) if flags.value & 2 else c.string_at(data, n)
                finally:
                    _check(_call(capture, 4, frames.value))
        check_process(process, pid)
    if not pcm:
        raise RuntimeError("Process loopback returned no samples")
    samples = array("h", pcm)
    if wav:
        with wav.open("xb") as output, wave.open(output, "wb") as stream:
            stream.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
            stream.writeframes(pcm)
    return {"pid": pid, "seconds": len(pcm) / (4 * RATE), "discontinuities": gaps,
            "peak": max(map(abs, samples)) / 32768,
            "rms": math.sqrt(sum(s * s for s in samples) / len(samples)) / 32768,
            "wav": str(wav) if wav else None}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", required=True, type=int)
    parser.add_argument("--seconds", type=float, default=4)
    parser.add_argument("--wav", type=Path)
    args = parser.parse_args()
    print(json.dumps(measure(args.pid, args.seconds, args.wav), indent=2))
