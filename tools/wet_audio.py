"""Read Windows render endpoints or a single process's Core Audio peak meter.

Run with no arguments for a device report, or --pid PID to probe a running
WET instance. No capture streams are opened and no audio settings change.
"""
import argparse
from contextlib import ExitStack
import ctypes as c
import json
import threading
import time
from uuid import UUID


P = c.c_void_p
DWORD = c.c_uint32
ole = c.WinDLL("ole32")
ole.CoInitializeEx.argtypes = (P, DWORD)
ole.CoCreateInstance.argtypes = (P, P, DWORD, P, P)
ole.CoTaskMemFree.argtypes = (P,)
ole.CoTaskMemFree.restype = ole.CoUninitialize.restype = None
ole.PropVariantClear.argtypes = (P,)

# Interface identifiers from MMDeviceAPI.h, AudioPolicy.h and EndpointVolume.h.
def _guid(text):
    return (c.c_ubyte * 16).from_buffer_copy(UUID(text).bytes_le)


ENUMERATOR = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
IMM_DEVICE_ENUMERATOR = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
ENDPOINT_VOLUME = _guid("5CDF2C82-841E-4546-9722-0CF74078229A")
SESSION_MANAGER = _guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
SESSION_CONTROL = _guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")
METER = _guid("C02216F6-8C67-4B5B-9D00-D008E73E0064")
SIMPLE_VOLUME = _guid("87CE5498-68D6-44E5-9215-6DA47EF883D8")
FRIENDLY_NAME = bytes(_guid("A45C254E-DF1C-4EFD-8020-67D146A850E0")) + (14).to_bytes(4, "little")


def _check(hr):
    if hr != 0:
        raise OSError(f"Core Audio result 0x{hr & 0xffffffff:08X}")


def _call(obj, slot, *args):
    # All input arguments below are pointers or 32-bit integers. COM indices
    # include the three leading IUnknown methods on every interface.
    vtable = c.cast(obj, c.POINTER(c.POINTER(P)))[0]
    types = [DWORD if isinstance(a, int) else P for a in args]
    method = c.WINFUNCTYPE(c.c_long, P, *types)(vtable[slot])
    return method(obj, *args)


def _get(obj, slot, kind, *args):
    value = kind()
    _check(_call(obj, slot, *args, c.byref(value)))
    return value.value


def _interface(stack, obj, slot, *args):
    ptr = P(_get(obj, slot, P, *args))
    if not ptr:
        raise OSError("No Core Audio interface")
    stack.callback(_call, ptr, 2)  # IUnknown::Release
    return ptr


def _initialize(stack):
    hr = ole.CoInitializeEx(None, 0)
    if hr in (0, 1):
        stack.callback(ole.CoUninitialize)
    elif hr & 0xffffffff != 0x80010106:  # Existing apartment on the caller's thread
        _check(hr)


def _devices(stack, mask):
    enum = P()
    _check(ole.CoCreateInstance(ENUMERATOR, None, 1, IMM_DEVICE_ENUMERATOR, c.byref(enum)))
    stack.callback(_call, enum, 2)
    collection = _interface(stack, enum, 3, 0, mask)  # EnumAudioEndpoints(eRender, ...)
    return [_interface(stack, collection, 4, i) for i in range(_get(collection, 3, DWORD))]


def _name(stack, device):
    store = _interface(stack, device, 4, 0)  # OpenPropertyStore(STGM_READ)
    variant = (c.c_uint64 * 3)()  # PROPVARIANT, vt at 0 and pwszVal at 8
    _check(_call(store, 5, FRIENDLY_NAME, c.byref(variant)))
    try:
        if variant[0] & 65535 == 31:  # VT_LPWSTR
            return c.c_wchar_p.from_buffer(variant, 8).value
    finally:
        ole.PropVariantClear(c.byref(variant))


def render_devices():
    """Report active and inactive render endpoints. Volume is a scalar from 0 to 1."""
    states = {1: "active", 2: "disabled", 4: "not present", 8: "unplugged"}
    result = []
    with ExitStack() as stack:
        _initialize(stack)
        for device in _devices(stack, 15):
            info = dict(name=None, state=None, mute=None, volume=None)
            try:
                state = _get(device, 6, DWORD)
                info["state"] = states.get(state, str(state))
                info["name"] = _name(stack, device)
                if state == 1:
                    volume = _interface(stack, device, 3, ENDPOINT_VOLUME, 23, None)
                    info["mute"] = bool(_get(volume, 15, c.c_int))
                    info["volume"] = _get(volume, 9, c.c_float)
            except OSError as exc:
                info["error"] = str(exc)
            result.append(info)
    return result


class _Meter:
    def __init__(self):
        self._thread = threading.get_ident()
        self._stack = ExitStack()
        self._meters = []
        self.sessions = []

    def attach(self, pid):
        _initialize(self._stack)
        with ExitStack() as scan:
            for device in _devices(scan, 1):
                try:
                    manager = _interface(scan, device, 3, SESSION_MANAGER, 23, None)
                    sessions = _interface(scan, manager, 5)  # GetSessionEnumerator
                    count = _get(sessions, 3, c.c_int)
                except OSError:
                    continue
                for i in range(count):
                    try:
                        with ExitStack() as refs:
                            control = _interface(refs, sessions, 4, i)
                            extended = _interface(refs, control, 0, SESSION_CONTROL)
                            # A shared/multiprocess session returns a nonzero status.
                            if _get(extended, 14, DWORD) != pid or _get(control, 3, c.c_int) != 1:
                                continue
                            meter = _interface(refs, control, 0, METER)
                            self._stack.enter_context(refs.pop_all())
                            self._meters.append((control, meter))
                            info = dict(device=None, mute=None, volume=None)
                            self.sessions.append(info)
                            info["device"] = _name(scan, device)
                            volume = _interface(scan, control, 0, SIMPLE_VOLUME)
                            info["mute"] = bool(_get(volume, 6, c.c_int))
                            info["volume"] = _get(volume, 4, c.c_float)
                    except OSError:
                        continue

    def _check_thread(self):
        if threading.get_ident() != self._thread:
            raise RuntimeError("Poll and close the session meter on the thread that opened it")

    def __call__(self):
        self._check_thread()
        peak = None
        for control, meter in self._meters:
            try:
                if _get(control, 3, c.c_int) == 1:
                    value = _get(meter, 3, c.c_float)  # IAudioMeterInformation::GetPeakValue
                    peak = value if peak is None else max(peak, value)
            except OSError:
                continue
        if peak is None:
            self.close()
        return peak

    def close(self):
        self._check_thread()
        self._meters.clear()
        self._stack.close()


def session_meter(pid):
    """Return a callable for active render sessions owned exclusively by pid.

    Retry on None from this function or the callable. A float of 0.0 means
    measured silence. Close the callable on its original thread after polling.
    """
    if not 0 < pid < 2**32:
        raise ValueError("Expected a positive Windows process ID")
    meter = _Meter()
    try:
        meter.attach(pid)
        if meter._meters:
            return meter
    except OSError:
        pass
    meter.close()
    return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", type=int, help="only sample render sessions belonging to this PID")
    parser.add_argument("--seconds", type=float, default=2, help="sampling duration with --pid")
    args = parser.parse_args()
    result = {"render_devices": render_devices()}
    if args.pid is not None:
        if not 0 < args.seconds <= 3600 or not 0 < args.pid < 2**32:
            parser.error("Provide a positive PID and duration up to 3600 seconds")
        meter = peak = None
        samples = 0
        until = time.monotonic() + args.seconds
        try:
            while time.monotonic() < until:
                if meter is None:
                    meter = session_meter(args.pid)
                if meter is not None:
                    value = meter()
                    if value is None:
                        meter = None
                    else:
                        result["sessions"] = meter.sessions
                        samples += 1
                        peak = value if peak is None else max(peak, value)
                time.sleep(0.02 if meter else 0.2)
        finally:
            if meter is not None:
                meter.close()
        result.update(pid=args.pid, peak=peak, samples=samples)
    print(json.dumps(result, indent=2))
