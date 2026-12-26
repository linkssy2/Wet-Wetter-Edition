"""Focused, normal-host checks. No global key presses, clicks or audio capture."""
import ctypes as c
from ctypes import wintypes as w
import time

from wet_audio import session_meter

user = c.WinDLL("user32", use_last_error=True)
user.GetForegroundWindow.restype = w.HWND


class Mouse(c.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG),
                ("data", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD),
                ("extra", c.c_size_t)]


# INPUT's anonymous union is pointer-aligned on 64-bit Windows.
class Packet(c.Structure):
    _fields_ = [("kind", w.DWORD), ("mouse", Mouse)]


def rect(r):
    return [r.left, r.top, r.right, r.bottom]


class Foreground:
    def __init__(self, report):
        self.report = report
        self.start = time.monotonic()
        self.next = self.start
        self.meter = None
        self.samples = report["audio_peaks"] = []
        self.moves = report["raw_requests"] = []

    def sample(self, pid):
        now = time.monotonic()
        if now < self.next:
            return
        if self.meter is None:
            self.meter = session_meter(pid)
            if self.meter:
                self.report["audio_sessions"] = self.meter.sessions
        if self.meter:
            peak = self.meter()
            if peak is None:
                self.meter.close()
                self.meter = None
            else:
                self.samples.append([round(now - self.start, 4), peak])
        self.next = now + (.02 if self.meter else .25)

    def motion(self, hwnd, kind, x, y):
        # Windows sends raw mouse data only on the input desktop. Refuse to
        # move the pointer unless this run owns focus and has confined it.
        owner, area, clip = w.DWORD(), w.RECT(), w.RECT()
        user.GetWindowThreadProcessId(hwnd, c.byref(owner))
        if owner.value != self.report["pid"] or user.GetForegroundWindow() != hwnd.value:
            raise RuntimeError("WET lost focus before motion")
        if not user.GetClientRect(hwnd, c.byref(area)) or not user.GetClipCursor(c.byref(clip)):
            raise c.WinError(c.get_last_error())
        user.MapWindowPoints(hwnd, None, c.byref(area), 2)
        if rect(area) != rect(clip) or area.right <= area.left or area.bottom <= area.top:
            raise RuntimeError(f"Mouse is not confined to WET: client {rect(area)}, clip {rect(clip)}")
        dx, dy, flags = x, y, 1
        if kind == "absolute":
            px = area.left + (area.right - area.left) * x / 1280
            py = area.top + (area.bottom - area.top) * y / 720
            dx = round((px - user.GetSystemMetrics(76)) * 65535 / user.GetSystemMetrics(78))
            dy = round((py - user.GetSystemMetrics(77)) * 65535 / user.GetSystemMetrics(79))
            flags |= 0xC000
        elif abs(x) > 384 or abs(y) > 240:
            raise ValueError("Excessive relative test motion")
        pkt = Packet()
        pkt.mouse.dx, pkt.mouse.dy, pkt.mouse.flags = dx, dy, flags
        if user.GetForegroundWindow() != hwnd.value or user.SendInput(1, c.byref(pkt), c.sizeof(pkt)) != 1:
            raise RuntimeError("Foreground mouse input was not accepted")
        self.moves.append(dict(type=kind, x=x, y=y, clip=rect(clip), time=time.monotonic() - self.start))

    def close(self):
        if self.meter:
            self.meter.close()
        self.report["peak"] = max((p for _, p in self.samples), default=None)
        print("WET session peak", self.report["peak"], "samples", len(self.samples))

