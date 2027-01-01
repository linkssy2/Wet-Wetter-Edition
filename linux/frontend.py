"""WET standalone launcher. Direct play and terminal setup do not require GTK."""
import argparse
import ctypes
import fcntl
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import threading

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2] if HERE.parent.name == "payload" else HERE.parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tools")]
import install_folder
from portable import ensure_storage, storage

BUNDLE = ROOT / "game"
GAME = ASSETS = None
TITLE = "Wet: Wetter Edition"
SETUP = [sys.executable, "-I", "-B", "-u", HERE / "setup.py"]
PAYLOAD = ROOT / "support/payload"


def game_environment():
    env = {k: v for k, v in os.environ.items() if k not in ("WET_DIAGNOSTICS", "WET_GITHUB_TOKEN")}
    if ASSETS == GAME / "assets":
        env["WET_DATA"] = str(GAME)
    return env


def use_folder(path, save=False):
    global GAME, ASSETS
    target = install_folder.default() if save and path is None else path
    if target is None:
        game, assets = storage(ROOT)
    else:
        game = target.parent.resolve() / target.name
        assets = game / "assets"
    if save and path is not None:
        if not path.parent.is_dir():
            raise ValueError("Reconnect the drive before choosing this folder.")
        if ASSETS and path.is_relative_to(ASSETS / "installed"):
            raise ValueError("Choose a folder outside the installed game files.")
    ensure_storage(ROOT, game, assets)
    if save:
        install_folder.remember(path)
    GAME, ASSETS = game, assets


def ready():
    return subprocess.run([*SETUP, "ready"], cwd=ROOT, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, env=game_environment()).returncode == 0


def launch(setup_if_needed=False, diagnostics=False):
    if not BUNDLE.is_dir() or BUNDLE.resolve() != BUNDLE:
        raise ValueError("The WET runtime is missing. Restore the Linux package before playing.")
    with os.fdopen(os.open(GAME / ".wet.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("WET or setup is already running.") from None
        if not ready():
            if setup_if_needed:
                return None
            raise ValueError("Open WET and choose Install, or run with --prepare --game /path/to/WET.iso first.")
        env = game_environment()
        if diagnostics:
            env["WET_DIAGNOSTICS"] = "1"
        return subprocess.Popen([BUNDLE / "WET"], cwd=BUNDLE, pass_fds=(lock.fileno(),), env=env)


def title_pixels(paths):
    """Reassemble the verified BC1 title atlas in memory, as in launcher/Title.cs."""
    sys.path.insert(0, str(ROOT / "support/payload"))
    import title_art
    layers = title_art.artwork(paths)
    if not layers or layers[0][84:88] != b"DXT1":
        return None
    pixels = bytearray(1280 * 720 * 3)

    def rgb(c):
        return bytes(((c >> 11) * 255 // 31, ((c >> 5) & 63) * 255 // 63, (c & 31) * 255 // 31))

    for i, (c0, c1, bits) in enumerate(struct.iter_unpack("<HHI", layers[0][128:])):
        y, x = (i // 256) * 4, (i % 256) * 4
        if y >= 720 and (y < 768 or x >= 720):
            continue
        a, b = rgb(c0), rgb(c1)
        if c0 > c1:
            colors = a, b, bytes((2*u+v)//3 for u, v in zip(a, b)), bytes((u+2*v)//3 for u, v in zip(a, b))
        else:
            colors = a, b, bytes((u+v)//2 for u, v in zip(a, b)), bytes(3)
        # The right edge is stored sideways in the bottom 256 rows.
        for n in range(16):
            u, v = x + n % 4, y + n // 4
            if y >= 768:
                u, v = 1279 - (v - 768), u
            pos = (1280 * v + u) * 3
            pixels[pos:pos+3] = colors[bits & 3]
            bits >>= 2
    return bytes(pixels)


def controller(window, buttons, navigate, loop):
    # Poll SDL2 only while the launcher has focus. GTK owns the window.
    try:
        sdl = ctypes.CDLL(str(BUNDLE / "lib/libSDL2-2.0.so.0"))
        sdl.SDL_GameControllerOpen.restype = ctypes.c_void_p
        sdl.SDL_GameControllerGetButton.restype = ctypes.c_uint8
        sdl.SDL_GameControllerGetAxis.restype = ctypes.c_int16
        if sdl.SDL_InitSubSystem(0x2000):
            return
    except (OSError, AttributeError):
        return
    pad = previous = None

    def release(*_):
        nonlocal pad, previous
        if pad:
            sdl.SDL_GameControllerClose(pad)
            pad = previous = None

    def poll():
        nonlocal pad, previous
        if not window.has_toplevel_focus() or not buttons.is_sensitive():
            release()
            return True
        sdl.SDL_GameControllerUpdate()
        if pad and not sdl.SDL_GameControllerGetAttached(pad):
            release()
        if not pad:
            for index in range(sdl.SDL_NumJoysticks()):
                if sdl.SDL_IsGameController(index):
                    pad = ctypes.c_void_p(sdl.SDL_GameControllerOpen(index))
                    if pad:
                        break
        if pad:
            key = next((action for button, action in ((0, "ok"), (1, "back"), (11, -1), (12, 1), (13, -1), (14, 1))
                        if sdl.SDL_GameControllerGetButton(pad, button)), 0)
            if not key:
                axis = max((sdl.SDL_GameControllerGetAxis(pad, axis) for axis in (0, 1)), key=abs)
                if abs(axis) > 18000:
                    key = 1 if axis > 0 else -1
            if previous == 0 and key:
                navigate(key)
            previous = key
        return True
    timer = loop.timeout_add(40, poll)
    window.connect("destroy", lambda *_: (loop.source_remove(timer), release(), sdl.SDL_QuitSubSystem(0x2000)))


CSS = b"""
#wet {background: linear-gradient(125deg, #ad2418, #461510 57%, #1b1512);}
#wet .title {font: bold italic 29px sans-serif; color: #f4e5c2;}
#wet .panel {background: rgba(22,18,15,0.94); border-top: 4px solid #bc3423; padding: 16px 22px;}
#wet button {background: #2c2721; border: 2px solid transparent; border-radius: 1px;
             color: #eadbbb; box-shadow: none; text-shadow: none; font: bold 16px sans-serif; padding: 6px 15px;}
#wet button:focus, #wet button:hover {background: #edddb7; color: #761f17; border-color: #c93721;}
#wet button:disabled {color: #b2a58d;}
#wet .status {color: #eadbbb; font: 15px sans-serif;}
"""


def gui(folder_error=None):
    recomp = os.environ.get("RECOMPLAUNCHER") == "1"
    managed = recomp
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import Gdk, GdkPixbuf, GLib, Gtk
    except (ImportError, ValueError):
        raise ValueError("Install GTK 3 and PyGObject, or run with --prepare --game /path/to/WET.iso and then --play.") from None
    if not Gtk.init_check()[0]:
        raise ValueError("A desktop is needed for the launcher. Run with --prepare --game /path/to/WET.iso in a terminal.")

    window = Gtk.Window(title=TITLE)
    window.set_resizable(False)
    window.set_name("wet")
    icon = BUNDLE / "linux/WET.png"
    window.set_icon_from_file(str(icon))
    high_contrast = "highcontrast" in Gtk.Settings.get_default().get_property("gtk-theme-name").lower()
    if not high_contrast:
        style = Gtk.CssProvider()
        style.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(window.get_screen(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    page = Gtk.Overlay()
    window.add(page)
    width = min(960, Gdk.Display.get_default().get_monitor(0).get_workarea().width)
    height = width * 9 // 16
    backdrop = Gtk.Image.new_from_file(str(icon))
    backdrop.set_size_request(width, height)
    page.add(backdrop)
    panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, valign=Gtk.Align.END)
    panel.get_style_context().add_class("panel")
    page.add_overlay(panel)
    release = json.loads((PAYLOAD / "release.json").read_text("utf-8"))
    if not isinstance(release, dict) or not isinstance(release.get("version"), str):
        raise ValueError("The WET release information is missing. Restore the Linux package.")
    title = Gtk.Label(label=TITLE + "   /   " + release["version"], xalign=0)
    title.get_style_context().add_class("title")
    panel.pack_start(title, False, False, 0)
    buttons = Gtk.Box(spacing=10)
    panel.pack_start(buttons, False, False, 0)
    location = Gtk.Label(xalign=0, ellipsize=2, max_width_chars=72)
    location.get_style_context().add_class("status")
    panel.pack_start(location, False, False, 0)
    status = Gtk.Label(xalign=0, ellipsize=3, max_width_chars=72)
    status.get_style_context().add_class("status")
    panel.pack_start(status, False, False, 0)
    source = None
    generation = 0
    offer = None

    def say(message):
        status.set_text(message)
        status.set_tooltip_text(message)

    def refresh_art():
        nonlocal generation
        if high_contrast:
            return
        generation += 1
        current = generation
        paths = [source] if source else [ASSETS / "installed/disc", ASSETS / "disc", ASSETS,
                                         *(p for p in sorted(ASSETS.iterdir()) if p.name not in ("installed", "disc", "pc"))]
        paths = [p for p in paths if (p / "default.xex").is_file() or p.suffix.lower() == ".iso"]

        def apply(pixels):
            if current == generation:
                frame = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(pixels), GdkPixbuf.Colorspace.RGB,
                                                        False, 8, 1280, 720, 1280 * 3)
                backdrop.set_from_pixbuf(frame.scale_simple(width, height, GdkPixbuf.InterpType.BILINEAR))

        def load():
            try:
                pixels = title_pixels(paths)
                if pixels:
                    GLib.idle_add(apply, pixels)
            except (ImportError, OSError, ValueError, struct.error) as error:
                print(f"Optional title artwork unavailable ({error})", file=sys.stderr)

        backdrop.set_from_file(str(icon))
        if paths:
            threading.Thread(target=load, daemon=True).start()

    def show_download(result):
        text, _, page = result.rpartition(" manually from ")
        dialog = Gtk.MessageDialog(transient_for=window, modal=True, message_type=Gtk.MessageType.INFO,
                                   buttons=Gtk.ButtonsType.CLOSE, text="Manual update")
        dialog.format_secondary_text(text + ". Back up saves and settings before replacing the package.")
        dialog.get_content_area().add(Gtk.LinkButton.new_with_label(page, "Open release page"))
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def finished(ok, message, installed):
        nonlocal offer
        fields = message.split("|", 2)
        offer = fields[1] if ok and message.startswith("update|") else None
        if not managed:
            updates.set_label(f"Install {offer} and restart" if offer else "Check for updates")
        if offer:
            message = (fields[2] + " " if len(fields) == 3 else "") + f"WET {offer} is available. Choose Install to restart."
        elif ok and " manually from https://" in message:
            show_download(message)
        window.show()
        buttons.set_sensitive(True)
        pending = not managed and (ROOT / "support/.prepare-required").exists() and not installed
        main.set_label("Play" if installed else "Prepare" if pending else "Install")
        repair.set_label("Verify files" if installed else "Verify source")
        (updates if updates.get_visible() and not managed else main).grab_focus()
        say("Choose Prepare to finish the update from your installed game files."
            if ok and pending and not updates.get_visible() else message)
        if not ok:
            dialog = Gtk.MessageDialog(transient_for=window, modal=True, message_type=Gtk.MessageType.ERROR,
                                       buttons=Gtk.ButtonsType.CLOSE, text=TITLE)
            dialog.format_secondary_text(message)
            dialog.run()
            dialog.destroy()

    def restart():
        try:
            os.execv(sys.executable, [sys.executable, "-I", "-B", "-u", str(HERE / "frontend.py")])
        except OSError as error:
            finished(False, f"Update installed. Reopen WET.sh to continue. {error}", False)

    def check_updates():
        if not managed:
            start("update" if offer else "check")

    def start(action):
        if not install_folder.fixed() and ASSETS == GAME / "assets":
            try:
                install_folder.available(GAME)
            except (OSError, ValueError) as error:
                say(str(error))
                return
        buttons.set_sensitive(False)
        updating = action in ("check", "update")
        say("Checking GitHub and GitLab…" if updating else "Starting WET…" if action == "play" else "Checking game files…")

        def worker():
            try:
                if action == "play":
                    child = launch()
                    GLib.idle_add(window.hide)
                    code = child.wait()
                    if code:
                        raise ValueError(f"WET exited with code {code}. Check {GAME / 'logs/wet.log'}.")
                    message = "Ready to play."
                else:
                    if updating:
                        args = [PAYLOAD / "install_update.py", "--install", offer] if offer else [PAYLOAD / "check_updates.py"]
                        command = [sys.executable, "-I", "-B", "-u", *args]
                    else:
                        command = [*SETUP, action]
                    if source and action != "verify-files" and not updating:
                        command.extend(["--game", source])
                    last = ""
                    with subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                          env=game_environment(),
                                          encoding="utf-8", errors="replace") as child:
                        for line in child.stdout:
                            if line.strip():
                                last = line.strip()
                                print(last, flush=True)
                                if last.startswith("PROGRESS "):
                                    _, percent, label = last.split(" ", 2)
                                    GLib.idle_add(say, f"{label}  {percent}%")
                                elif not last.startswith("update|"):
                                    GLib.idle_add(say, last)
                        if child.wait():
                            raise ValueError(last or f"Setup exited with code {child.returncode}.")
                    if action == "update" and last == "restart":
                        GLib.idle_add(restart)
                        return
                    message = last if updating else "Ready to play." if action == "prepare" else "Verification complete."
                GLib.idle_add(finished, True, message, ready())
            except (OSError, ValueError) as error:
                GLib.idle_add(finished, False, str(error), ready())

        threading.Thread(target=worker, daemon=True).start()

    def choose():
        nonlocal source
        dialog = Gtk.FileChooserDialog(title="Select your WET ISO or default.xex", transient_for=window,
                                       action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons("_Cancel", Gtk.ResponseType.CANCEL, "_Open", Gtk.ResponseType.OK)
        dialog.set_current_folder(str(ASSETS))
        media = Gtk.FileFilter()
        media.set_name("WET ISO or default.xex")
        for pattern in ("*.[iI][sS][oO]", "default.xex"):
            media.add_pattern(pattern)
        dialog.add_filter(media)
        if dialog.run() == Gtk.ResponseType.OK:
            path = Path(dialog.get_filename())
            source = path.parent if path.name == "default.xex" else path
            main.set_label("Install")
            repair.set_label("Verify source")
            say(f"Selected {source}")
            refresh_art()
        dialog.destroy()

    def refresh_folder():
        nonlocal folder_error
        for item in (main, files, repair, settings):
            item.set_sensitive(not folder_error)
        if folder_error:
            location.set_text("Install folder unavailable")
            say(folder_error)
            folder.grab_focus()
            return
        label = f"Install folder: {GAME}"
        if install_folder.fixed():
            label += " (RecompLauncher)" if recomp or os.getenv("RECOMPLAUNCHER_DATA") else " (WET_DATA)"
        location.set_text(label)
        location.set_tooltip_text(label)
        installed = ready()
        finished(True, "Ready to play." if installed else "Choose Game files to select your WET ISO or default.xex.", installed)
        if source:
            main.set_label("Install")
            repair.set_label("Verify source")
            say(f"Selected {source}")
        refresh_art()

    def choose_folder():
        nonlocal folder_error
        dialog = Gtk.MessageDialog(transient_for=window, modal=True, text="Install folder")
        dialog.format_secondary_text("Choose a drive or folder for game files, saves, settings and caches. "
                                     "Changing folders leaves existing files in place.")
        dialog.add_button("_Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Use _default", 1)
        dialog.add_button("_Browse…", Gtk.ResponseType.OK).grab_focus()
        response = dialog.run()
        dialog.destroy()
        if response not in (1, Gtk.ResponseType.OK):
            return
        try:
            target = None
            if response == Gtk.ResponseType.OK:
                picker = Gtk.FileChooserDialog(title="Choose a drive or folder", transient_for=window,
                                               action=Gtk.FileChooserAction.SELECT_FOLDER)
                picker.add_buttons("_Cancel", Gtk.ResponseType.CANCEL, "_Select", Gtk.ResponseType.OK)
                picker.set_local_only(True)
                picker.set_default_response(Gtk.ResponseType.OK)
                for root in (Path("/run/media"), Path("/run/media") / Path.home().name):
                    if root.is_dir():
                        try:
                            picker.add_shortcut_folder(str(root))
                        except GLib.Error:
                            pass  # Already listed by the desktop.
                try:
                    if picker.run() != Gtk.ResponseType.OK:
                        return
                    directory = picker.get_filename()
                    if not directory:
                        raise ValueError("Choose a local drive or folder.")
                    target = install_folder.destination(Path(directory))
                finally:
                    picker.destroy()
            actual = target or install_folder.default() or BUNDLE
            parent = actual
            while not parent.exists() and parent != parent.parent:
                parent = parent.parent
            free = shutil.disk_usage(parent).free / 2**30
            confirm = Gtk.MessageDialog(transient_for=window, modal=True, text="Use this install folder?")
            confirm.format_secondary_text(f"{actual}\n\n{free:.1f} GiB free. Existing files stay in their current folder.")
            confirm.add_buttons("_Cancel", Gtk.ResponseType.CANCEL, "_Use folder", Gtk.ResponseType.OK)
            confirm.set_default_response(Gtk.ResponseType.OK)
            result = confirm.run()
            confirm.destroy()
            if result != Gtk.ResponseType.OK:
                return
            use_folder(target, save=True)
            folder_error = None
            refresh_folder()
        except (OSError, ValueError) as error:
            say(str(error))
            folder.grab_focus()

    def button(label, action):
        item = Gtk.Button(label=label)
        item.connect("clicked", lambda *_: action())
        buttons.pack_start(item, True, True, 0)
        return item

    def change_language(step):
        try:
            name = game_language(GAME, step, PAYLOAD / "config/windows-defaults.txt")
        except (OSError, ValueError) as error:
            if not step:
                language.set_label("Game language unavailable")
            say(str(error))
            return
        language.set_label(f"Game language    {name}")
        language.grab_focus()
        say("Auto follows your system language and falls back to English." if name == "Auto" else
            f"WET will use {name} the next time you play.")

    def show_settings(opened):
        for item in buttons.get_children():
            item.set_visible((item not in home) == opened)
        if opened:
            language.grab_focus()
            change_language(0)
        else:
            settings.grab_focus()
            say("Ready to play." if main.get_label() == "Play" else "Choose Install to prepare WET.")

    def navigate(key):
        if not buttons.is_sensitive():
            return
        selected = window.get_focus()
        items = [item for item in buttons.get_children() if item.get_visible() and item.is_sensitive()]
        if key == "back":
            if language.get_visible():
                show_settings(False)
            else:
                window.close()
        elif key == "ok":
            (selected if selected in items else items[0]).activate()
        else:
            index = items.index(selected) if selected in items else 0
            items[(index + key) % len(items)].grab_focus()

    def key_press(_, event):
        if event.keyval == Gdk.KEY_Escape:
            navigate("back")
        elif (buttons.is_sensitive() and window.get_focus() == language and
              event.keyval in (Gdk.KEY_Left, Gdk.KEY_Right)):
            change_language(-1 if event.keyval == Gdk.KEY_Left else 1)
        else:
            return False
        return True

    from language import game_language
    main = button("Install", lambda: start("play" if main.get_label() == "Play" else "prepare"))
    files = button("Game files", choose)
    folder = button("Install folder", choose_folder)
    folder.set_sensitive(not install_folder.fixed())
    repair = button("Verify source", lambda: start("verify-files" if repair.get_label() == "Verify files"
                                                  else "verify-source"))
    settings = button("Settings", lambda: show_settings(True))
    button("Exit", window.close)
    home = buttons.get_children()
    button("‹", lambda: change_language(-1)).get_accessible().set_name("Previous game language")
    language = button("Game language", lambda: change_language(1))
    button("›", lambda: change_language(1)).get_accessible().set_name("Next game language")
    updates = button("Check for updates", check_updates)
    if managed:
        updates.set_label("Updates via RecompLauncher")
        updates.set_sensitive(False)
    button("Back", lambda: show_settings(False))
    window.connect("delete-event", lambda *_: not buttons.is_sensitive())
    window.connect("destroy", Gtk.main_quit)
    window.connect("key-press-event", key_press)
    controller(window, buttons, navigate, GLib)
    window.show_all()
    show_settings(False)
    refresh_folder()
    Gtk.main()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--play", action="store_true", help="launch the prepared game")
    parser.add_argument("--diagnostics", action="store_true", help="enable diagnostics for one --play session")
    parser.add_argument("--setup-if-needed", action="store_true", help="show setup on first run")
    args = parser.parse_args()
    if args.diagnostics and not args.play:
        parser.error("Use --diagnostics with --play.")
    try:
        try:
            use_folder(install_folder.selected())
        except (OSError, ValueError) as error:
            if install_folder.fixed() or (args.play and not args.setup_if_needed):
                raise
            return gui(str(error))
        if args.play:
            child = launch(args.setup_if_needed, args.diagnostics)
            if child:
                return child.wait()
        return gui()
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
