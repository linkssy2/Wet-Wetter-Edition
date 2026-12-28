using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace Wet
{
    internal static class Tests
    {
        static void Assert(bool ok, string name)
        {
            if (!ok) throw new InvalidOperationException(name);
        }

        static void Capture(Launcher ui, string page, string name, bool select = true)
        {
            if (select) ui.Show(page);
            var panel = (FrameworkElement)ui.Window.Content;
            panel.Measure(new Size(1080, 644));
            panel.Arrange(new Rect(0, 0, 1080, 644));
            panel.UpdateLayout();
            var bitmap = new RenderTargetBitmap(1080, 644, 96, 96, PixelFormats.Pbgra32);
            bitmap.Render(panel);
            var encoder = new PngBitmapEncoder();
            encoder.Frames.Add(BitmapFrame.Create(bitmap));
            using (var file = File.Create(Path.Combine(Runtime.Data, name + ".png"))) encoder.Save(file);
            double last = ui.Get<StackPanel>(page).TranslatePoint(new Point(0, ui.Get<StackPanel>(page).ActualHeight), panel).Y;
            if (page != "Home") last += ui.Get<Button>("Back").ActualHeight + 6;
            bool title = ui.Get<Grid>("TitleLabels").Visibility == Visibility.Visible && page == "Home";
            Assert(last < (title ? 608 : 506), name + " controls overlap the status line at " + last);
        }

        static void Wait(Task task)
        {
            var frame = new DispatcherFrame();
            task.GetAwaiter().OnCompleted(() => frame.Continue = false);
            Dispatcher.PushFrame(frame);
            task.GetAwaiter().GetResult();
        }

        static int Helper(string[] args)
        {
            var root = Environment.CurrentDirectory;
            if (args.Length >= 6 && args[1] == "-B" && args[2] == "-u" && args[3] == "-X" && args[4] == "utf8")
            {
                if (args.Length == 6 && args[5] == Path.Combine(root, @"support\payload\check_updates.py"))
                {
                    Console.WriteLine(File.ReadAllText(args[5]));
                    return 0;
                }
                int pid;
                if (args.Length != 10 || args[5] != Path.Combine(root, @"support\payload\install_update.py") ||
                    args[6] != "--install" || args[7] != "v0.2.0" || args[8] != "--wait-pid" ||
                    !Int32.TryParse(args[9], out pid) || pid <= 0) return 3;
                Console.WriteLine("PROGRESS 50 Checking download");
                string result = File.ReadAllText(args[5]);
                if (result == "bad hash") { Console.Error.WriteLine(result); return 1; }
                Console.WriteLine(result);
                return 0;
            }
            if (args.Length < 5 || args[1] != "-B" || args[2] != "-u" ||
                args[3] != Path.Combine(root, @"support\payload\tools\portable.py")) return 3;
            File.WriteAllText("helper-folder.test", Environment.GetEnvironmentVariable("WET_DATA") ?? "");
            string iso = Path.Combine(root, @"assets\WET (disc) & test.iso");
            Console.WriteLine("Checking WET 50%");
            switch (args[4])
            {
                case "verify-source":
                    Console.WriteLine("Source: " + iso);
                    return 0;
                case "prepare":
                    if (args.Length == 6 && args[5] == "--game=" + Path.Combine(root, @"assets\installed\disc"))
                    {
                        File.Delete(@"support\.prepare-required");
                        File.WriteAllText("ready.test", "");
                        return 0;
                    }
                    if (args.Length != 6 || args[5] != "--game=" + iso) { Console.Error.WriteLine("Bad source"); return 4; }
                    File.WriteAllText("ready.test", "");
                    return 0;
                case "verify-files":
                    if (File.Exists(Environment.GetEnvironmentVariable("WET_CANCEL_FILE"))) return 1;
                    return 0;
                case "ready":
                    if (File.Exists("stale.test"))
                    {
                        Console.Error.WriteLine("WET setup: WET game code is missing or stale. Run Install again.");
                        return 1;
                    }
                    if (File.Exists("ready.test")) return 0;
                    Console.Error.WriteLine("Missing installation");
                    return 1;
                default: return 5;
            }
        }

        static int Portable(string root, bool handoff)
        {
            Environment.SetEnvironmentVariable("RECOMPLAUNCHER", null);
            Environment.SetEnvironmentVariable("RECOMPLAUNCHER_DATA", null);
            Environment.SetEnvironmentVariable("WET_DATA", null);
            string payload = Path.Combine(root, @"support\payload");
            Directory.CreateDirectory(Path.Combine(payload, "python"));
            Directory.CreateDirectory(Path.Combine(payload, "tools"));
            Directory.CreateDirectory(Path.Combine(payload, "config"));
            File.Copy(Path.Combine(Path.GetDirectoryName(typeof(Tests).Assembly.Location), @"..\..\config\disc.sha256"),
                      Path.Combine(payload, @"config\disc.sha256"));
            Directory.CreateDirectory(Path.Combine(root, "assets"));
            File.Copy(typeof(Tests).Assembly.Location, Path.Combine(payload, @"python\python.exe"));
            File.WriteAllText(Path.Combine(payload, @"tools\portable.py"), "");
            File.WriteAllText(Path.Combine(payload, "release.json"), "{\"repo\":null,\"version\":\"0.1.0\"}");
            string iso = Path.Combine(root, @"assets\WET (disc) & test.iso");
            File.WriteAllText(iso, "test");
            // Load Runtime only after portable detection files exist.
            return handoff ? TestHandoff() : PortableChecks(root, iso);
        }

        // Run this live window on a private desktop with a fresh portable fixture.
        static int TestHandoff()
        {
            var app = new Application();
            SynchronizationContext.SetSynchronizationContext(new DispatcherSynchronizationContext());
            Directory.CreateDirectory(Runtime.Game);
            Directory.CreateDirectory(Path.Combine(Runtime.Payload, "config"));
            File.WriteAllText(Path.Combine(Runtime.Payload, @"config\windows-defaults.txt"), "fps_cap = 60\n");
            Directory.CreateDirectory(Runtime.Data);
            var ui = new Launcher();
            ui.Window.Show();
            ui.Window.Activate();
            for (int i = 0; i < 100; ++i)
            {
                Wait(Task.Delay(40));
                if (ui.Window.IsActive && (string)ui.Get<Button>("Play").Content == "INSTALL") break;
            }
            ui.ApplyContrast(false);
            var dagger = ui.Window.Cursor;
            var hints = ui.Get<TextBlock>("Keys");
            var language = ui.Get<Button>("Language");
            Func<Cursor> cursor = () => {
                var query = new QueryCursorEventArgs(Mouse.PrimaryDevice, Environment.TickCount) {
                    RoutedEvent = Mouse.QueryCursorEvent };
                language.RaiseEvent(query);
                return query.Cursor;
            };
            var pad = new Controller.Navigation();
            Action<int> tap = buttons => {
                ui.Gamepad(pad.Input(buttons, 0, 0), true);
                ui.Gamepad(pad.Input(0, 0, 0), true);
            };
            Assert(ui.Window.IsActive && dagger != null && ui.Get<Button>("Play").Focus(), "active private WPF window");
            ui.Gamepad(pad.Input(0x1000, 0, 0), true);
            ui.Gamepad(pad.Input(0, 6000, -7000), true);
            Assert(hints.Text.Contains("Enter") && ui.Get<Button>("Play").IsFocused, "held A or drift took over");
            tap(2); tap(2);
            Assert(ui.Get<Button>("Preferences").IsFocused && ui.Window.Cursor == Cursors.None &&
                hints.Text.Contains("D-pad"), "D-pad selection and hints");
            tap(0x1000);
            ui.Pointer(Mouse.GetPosition(ui.Window), false);
            Assert(ui.Get<CheckBox>("Minimize").IsFocused && ui.Window.ForceCursor, "stationary mouse took focus");
            ui.Pointer(Mouse.GetPosition(ui.Window) + new Vector(6, 0), false);
            Assert(ui.Window.Cursor == dagger && hints.Text.Contains("Enter"), "mouse restores dagger and hints");
            ui.Gamepad(pad.Input(0, 0, -23000), true);
            ui.Gamepad(pad.Input(0, 0, -21000), true);
            Assert(ui.Get<CheckBox>("SkipIntro").IsFocused && ui.Window.ForceCursor, "held stick moves once");
            tap(0); tap(2); tap(2); tap(2); tap(8);
            Assert(language.IsFocused && language.Content.ToString().Contains("English") &&
                cursor() == Cursors.None, "controller language change");
            Capture(ui, "Settings", "language-pad", false);
            language.RaiseEvent(new MouseButtonEventArgs(Mouse.PrimaryDevice, Environment.TickCount, MouseButton.Left) {
                RoutedEvent = Mouse.PreviewMouseDownEvent });
            language.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            ui.Gamepad(Key.None, true);
            Assert(language.Content.ToString().Contains("Français") && cursor() == dagger &&
                hints.Text.Contains("Enter"), "click with idle pad connected");
            Capture(ui, "Settings", "language-mouse", false);
            tap(4);
            language.RaiseEvent(new MouseButtonEventArgs(Mouse.PrimaryDevice, Environment.TickCount, MouseButton.Right) {
                RoutedEvent = Mouse.MouseUpEvent });
            Assert(language.IsFocused && language.Content.ToString().Contains("English") &&
                File.ReadAllText(Path.Combine(Runtime.Game, "settings.toml")).Contains("language = 1"), "pad after click");
            language.RaiseEvent(new MouseWheelEventArgs(Mouse.PrimaryDevice, Environment.TickCount, 120) {
                RoutedEvent = Mouse.PreviewMouseWheelEvent });
            Assert(cursor() == dagger && hints.Text.Contains("Enter"), "wheel restores pointer");
            tap(8);
            ui.Window.RaiseEvent(new KeyEventArgs(Keyboard.PrimaryDevice, PresentationSource.FromVisual(ui.Window),
                Environment.TickCount, Key.Up) { RoutedEvent = Keyboard.PreviewKeyDownEvent });
            Assert(ui.Get<CheckBox>("Diagnostics").IsFocused && ui.Window.Cursor == dagger, "keyboard after pad");
            tap(0x1000);
            Assert(ui.Get<CheckBox>("Diagnostics").IsChecked == true, "A toggles checkbox");
            tap(0x2000); tap(1); tap(0x1000);
            Assert(ui.Get<Button>("Verify").IsFocused, "back, then Game files");
            tap(2); tap(2);
            Assert(ui.Get<Button>("Build").IsFocused, "skip hidden install");
            ui.ApplyContrast(true);
            ui.Gamepad(Key.None, false);
            Assert(ui.Window.Cursor == null && !ui.Window.ForceCursor && hints.Text.Contains("Enter"), "high contrast unplug");
            ui.ApplyContrast(false);
            tap(0x2000);
            ui.Gamepad(Key.None, false);
            Assert(ui.Get<Button>("Files").IsFocused && ui.Window.Cursor == dagger, "restore on unplug");
            Console.WriteLine("PASS · private WPF Settings, Game language, Game files, simulated controller, mouse, keyboard and disconnect");
            ui.Window.Close();
            return 0;
        }

        static int PortableChecks(string root, string iso)
        {
            Assert(Runtime.Portable && Runtime.Game == Path.Combine(root, "game"), "portable detection");
            Assert(Runtime.Data == Path.Combine(root, @"support\launcher"), "portable preferences");
            Assert(Runtime.Storage == Runtime.Game && !Runtime.Relocated, "default storage");
            string custom = Path.Combine(root, "Custom data");
            string managed = Path.Combine(root, "Managed data");
            Environment.SetEnvironmentVariable("WET_DATA", custom);
            Assert(Runtime.StorageFolder() == custom, "custom storage");
            Environment.SetEnvironmentVariable("RECOMPLAUNCHER_DATA", managed + "\\");
            Assert(Runtime.StorageFolder() == managed && Directory.Exists(managed), "managed storage takes priority");
            foreach (string invalid in new[] { "relative", root, Runtime.Game, Runtime.Payload })
            {
                Environment.SetEnvironmentVariable("RECOMPLAUNCHER_DATA", invalid);
                try { Runtime.StorageFolder(); throw new Exception("Accepted invalid storage: " + invalid); }
                catch (InvalidDataException) { }
            }
            Environment.SetEnvironmentVariable("RECOMPLAUNCHER_DATA", null);
            Environment.SetEnvironmentVariable("WET_DATA", null);
            Assert(Runtime.Ready() == "Missing installation", "helpful readiness failure");
            Assert(PlayShortcut.Main(new[] { "launch" }) != 0, "managed launch rejects missing installation");
            Assert(PlayShortcut.Main(new[] { "prepare", "--game=bad" }) != 0, "bad managed source");
            var app = new Application();
            SynchronizationContext.SetSynchronizationContext(new DispatcherSynchronizationContext());
            var ui = new Launcher();
            ui.ApplyContrast(false);
            Environment.SetEnvironmentVariable("WET_SKIP_INTRO", "1");
            var skip = ui.Get<CheckBox>("SkipIntro");
            Assert(skip.IsChecked == false && !Runtime.StartInfo(false).EnvironmentVariables.ContainsKey("WET_SKIP_INTRO"),
                "skip intro defaults off even if inherited");
            skip.IsChecked = true;
            skip.RaiseEvent(new RoutedEventArgs(CheckBox.ClickEvent));
            Assert(Runtime.StartInfo(false).EnvironmentVariables["WET_SKIP_INTRO"] == "1" &&
                Runtime.StartInfo(true).EnvironmentVariables["WET_SKIP_INTRO"] == "1" &&
                new Launcher().Get<CheckBox>("SkipIntro").IsChecked == true, "skip intro saved for both launch paths");
            Capture(ui, "Settings", "portable-settings");
            TestLanguage(ui);
            TestFolders(ui, root, custom, managed, iso);
            skip.IsChecked = false;
            skip.RaiseEvent(new RoutedEventArgs(CheckBox.ClickEvent));
            Assert(!Runtime.StartInfo(false).EnvironmentVariables.ContainsKey("WET_SKIP_INTRO"), "skip intro disabled");
            Environment.SetEnvironmentVariable("WET_SKIP_INTRO", null);
            ui.Show("GameFiles");
            var install = ui.Get<Button>("Install");
            Wait(ui.Prepare("scan"));
            Assert(install.Visibility == Visibility.Visible && !File.Exists(Path.Combine(root, "ready.test")), "check before install");
            ui.Get<Button>("ResetSource").Visibility = Visibility.Visible;
            Capture(ui, "GameFiles", "portable");
            File.AppendAllText(iso, "changed");
            Wait(ui.Prepare("install"));
            Assert(install.Visibility == Visibility.Collapsed && Runtime.Ready() != null, "changed source rejected");
            Wait(ui.Prepare("scan"));
            Wait(ui.Prepare("install"));
            Assert(File.Exists(Path.Combine(root, "ready.test")), "second click prepares");
            string manifest = Path.Combine(Runtime.ConfigRoot, @"config\disc.sha256");
            byte[] original = File.ReadAllBytes(manifest);
            File.Delete(manifest);
            Assert(Runtime.Ready().StartsWith("Missing disc.sha256"), "missing shared manifest");
            byte[] changed = (byte[])original.Clone();
            changed[0] ^= 1;
            File.WriteAllBytes(manifest, changed);
            Assert(Runtime.Ready().StartsWith("Invalid disc.sha256"), "same-size manifest change");
            File.WriteAllBytes(manifest, original);
            Assert(Runtime.Ready().StartsWith("Missing default.xex"),
                   "restored manifest still rejects missing disc after a positive helper receipt");
            Wait(ui.Prepare("verify"));
            Assert(ui.Get<TextBlock>("Status").Text == "Installed files verified.", "portable verification");
            var verify = ui.Prepare("verify");
            ui.Get<Button>("Cancel").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            Wait(verify);
            Assert(ui.Get<TextBlock>("Status").Text.StartsWith("Cancelled"), "portable cancellation");
            Assert(PlayShortcut.Main(new[] { "prepare", "--game=" + iso }) == 0, "managed preparation");
            Assert(Runtime.StartInfo(false).WorkingDirectory == Path.Combine(root, "game"), "portable working directory");
            Console.WriteLine("PASS · isolated portable helper, source checks, confirmation, cancellation, manager commands");
            TestInstalledDisc(root, iso);
            TestUpdates(ui);
            app.Shutdown();
            return 0;
        }

        static void TestFolders(Launcher ui, string root, string parent, string managed, string iso)
        {
            var original = Path.Combine(Runtime.Storage, "settings.toml");
            string settings = File.ReadAllText(original);
            string drive = Path.GetPathRoot(parent);
            Assert(Runtime.Destination(drive) == Path.Combine(drive, "Wet-Wetter-Edition"), "drive root selection");
            string folder = Runtime.Destination(Directory.CreateDirectory(Path.Combine(parent, "SD & 保存")).FullName);
            ui.Show("GameFiles");
            ui.ChangeFolder(folder);
            Assert(Runtime.Storage == folder && Runtime.StorageFolder() == folder && Runtime.Destination(folder) == folder,
                "persistent install directory");
            Assert(Runtime.Disc == Path.Combine(folder, @"assets\installed\disc") &&
                Runtime.Logs == Path.Combine(folder, "logs") && Runtime.Saves == Path.Combine(folder, @"hdd\hdd\Content") &&
                Runtime.Preferences == Path.Combine(folder, @"launcher\preferences.ini"), "new storage layout");
            Assert(!ui.Get<CheckBox>("SkipIntro").IsChecked.Value && !File.Exists(Path.Combine(folder, "settings.toml")),
                "no automatic preference or settings migration");
            Assert(Runtime.StartInfo(false).EnvironmentVariables["WET_DATA"] == folder &&
                Environment.GetEnvironmentVariable("WET_DATA") == null, "game override stays local to child process");
            Assert(PlayShortcut.Main(new[] { "prepare", "--game=" + iso }) == 0 &&
                File.ReadAllText(Path.Combine(root, "helper-folder.test")) == folder, "direct shortcut setup folder");
            File.Delete(Path.Combine(root, "ready.test"));
            Directory.CreateDirectory(Runtime.Disc);
            File.WriteAllText(Path.Combine(Runtime.Disc, "default.xex"), "fixture");
            File.WriteAllText(Path.Combine(root, "stale.test"), "");
            ui.Show("Home");
            var play = ui.Get<Button>("Play");
            for (int i = 0; i < 100 && (string)play.Content == "CHECKING"; ++i) Wait(Task.Delay(40));
            Assert((string)play.Content == "PREPARE", "rebuild an external install after an update");
            File.Delete(Path.Combine(root, "stale.test"));
            ui.Show("Settings");
            ui.Get<Button>("Language").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            Assert(File.ReadAllText(Path.Combine(folder, "settings.toml")).Contains("language = 1") &&
                File.ReadAllText(original) == settings, "independent game settings");
            Directory.CreateDirectory(Runtime.Data);
            ui.Show("GameFiles");
            ui.Get<Button>("ResetSource").Visibility = ui.Get<Button>("Install").Visibility = Visibility.Visible;
            Capture(ui, "GameFiles", "custom-folder");
            ui.Get<Button>("ResetSource").Visibility = Visibility.Collapsed;
            foreach (string invalid in new[] { root, Runtime.Game, Runtime.Payload, Path.Combine(root, "assets"), "relative" })
            {
                try { ui.ChangeFolder(invalid); throw new Exception("Accepted invalid install location"); }
                catch (InvalidDataException) { }
                Assert(Runtime.StorageFolder() == folder, "bad path kept previous selection");
            }
            Environment.SetEnvironmentVariable("WET_DATA", parent);
            Assert(Runtime.StorageFolder() == parent && !Runtime.CanChooseFolder, "explicit override");
            Environment.SetEnvironmentVariable("RECOMPLAUNCHER_DATA", managed);
            Assert(Runtime.StorageFolder() == managed, "manager override");
            Environment.SetEnvironmentVariable("RECOMPLAUNCHER_DATA", null);
            Environment.SetEnvironmentVariable("WET_DATA", null);
            Environment.SetEnvironmentVariable("RECOMPLAUNCHER", "1");
            Assert(Runtime.StorageFolder() == Runtime.Game && !Runtime.CanChooseFolder &&
                new Launcher().Get<Button>("ChooseFolder").Visibility == Visibility.Collapsed,
                "ignore standalone setting in managed mode");
            Environment.SetEnvironmentVariable("RECOMPLAUNCHER", null);
            string offline = folder + "-offline";
            File.WriteAllText(Path.Combine(root, @"support\launcher\install-folder.txt"), offline);
            try { Runtime.StorageFolder(); throw new Exception("Created a replacement storage location"); }
            catch (DirectoryNotFoundException) { }
            Assert(!Directory.Exists(offline) && PlayShortcut.Main(new[] { "prepare", "--game=" + iso }) != 0,
                "missing drive blocks setup");
            ui.ChangeFolder(null);
            Assert(Runtime.StorageFolder() == Runtime.Game && ui.Get<CheckBox>("SkipIntro").IsChecked.Value &&
                !Runtime.StartInfo(false).EnvironmentVariables.ContainsKey("WET_DATA") &&
                File.Exists(Path.Combine(folder, "settings.toml")), "portable reset leaves data in place");
            Console.WriteLine("PASS · drive root, custom install, direct setup, settings, overrides, missing drive and portable reset");
        }

        static void TestInstalledDisc(string root, string iso)
        {
            string nested = Path.Combine(root, @"assets\installed\disc");
            string legacy = Path.Combine(root, @"assets\disc");
            string receipt = Path.Combine(Runtime.Game, ".wet-ready.json");
            Assert(Runtime.Disc == nested, "new portable install uses assets/installed/disc");
            Directory.CreateDirectory(legacy);
            File.WriteAllText(Path.Combine(legacy, "default.xex"), "source");
            Assert(Runtime.Sources(null).Length == 1 && Runtime.Sources(null)[0] == iso, "ISO has priority");
            File.Move(iso, iso + ".bak");
            Assert(Runtime.Disc == nested && Runtime.Sources(null)[0] == legacy, "loose disc is only a source");
            File.WriteAllText(receipt, "{}");
            Assert(Runtime.Disc == legacy, "recognize prior install receipt");
            File.Delete(receipt);
            Directory.CreateDirectory(Path.Combine(root, @"assets\pc"));
            File.WriteAllText(Path.Combine(root, @"assets\pc\shader-inputs.dat"), "old");
            Assert(Runtime.Disc == legacy, "recognize prior shader inputs");
            Directory.CreateDirectory(nested);
            Assert(Runtime.Disc == nested && Runtime.SourceStamp() == "", "partial new install does not mix layouts");
            File.WriteAllText(Path.Combine(nested, "default.xex"), "nested");
            var sources = Runtime.Sources(null);
            Assert(sources.Length == 1 && sources[0] == nested && Runtime.SourceStamp().Contains(nested),
                "prefer installed disc and track it after setup");
            Assert(Runtime.Sources(legacy)[0] == legacy, "manual source still selectable");
            Console.WriteLine("PASS · installed disc preference, legacy fallback, source detection and refresh");
        }

        static void TestLanguage(Launcher ui)
        {
            Directory.CreateDirectory(Runtime.Game);
            Directory.CreateDirectory(Path.Combine(Runtime.Payload, "config"));
            string path = Path.Combine(Runtime.Game, "settings.toml");
            string defaults = "fps_cap = 60\nfilm_grain = false\n";
            File.WriteAllText(Path.Combine(Runtime.Payload, @"config\windows-defaults.txt"), defaults);
            var button = ui.Get<Button>("Language");
            Action click = () => button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            Assert(button.Content.ToString().Contains("Auto") && !File.Exists(path), "language defaults to Auto");
            foreach (int id in new[] { 1, 4, 3, 5, 6, 0 })
            {
                click();
                Assert(File.ReadAllText(path) == "language = " + id + Environment.NewLine + defaults,
                    "language round trip " + id);
            }
            string edited = "language = 4  # selected\n" + defaults + "[other]\nlanguage = 3\n";
            File.WriteAllText(path, edited);
            var restart = new Launcher();
            restart.Show("Settings");
            Assert(restart.Get<Button>("Language").Content.ToString().Contains("Français"), "override after restart");
            Runtime.TestGameRunning = true;
            click();
            Assert(File.ReadAllText(path) == edited, "no language write while playing");
            Runtime.TestGameRunning = false;
            click();
            Assert(File.ReadAllText(path) == edited.Replace("4  #", "3  #"), "preserve comments and other sections");
            string malformed = "language = 1\nlanguage = 3\n";
            File.WriteAllText(path, malformed);
            click();
            Assert(File.ReadAllText(path) == malformed, "ambiguous language setting left untouched");
            File.WriteAllText(path, edited);
            Console.WriteLine("PASS · game language choices, defaults, persistence, live-game and file guards");
        }

        static void TestUpdates(Launcher ui)
        {
            string check = Path.Combine(Runtime.Payload, "check_updates.py");
            string install = Path.Combine(Runtime.Payload, "install_update.py");
            string log = Path.Combine(Runtime.Data, "updates.log");
            var button = ui.Get<Button>("CheckUpdate");
            var status = ui.Get<TextBlock>("Status");
            ui.Show("Settings");
            Assert(button.Visibility == Visibility.Visible && ui.Window.Title == "Wet: Wetter Edition" &&
                ui.Get<TextBlock>("Edition").Text == ui.Window.Title + "   /   v0.1.0",
                "portable update control and version");
            Runtime.TestGameRunning = true;
            Wait(ui.CheckUpdates());
            Assert(status.Text == "Close WET before updating." && !File.ReadAllText(log).Contains("check_updates.py"),
                "running game blocks update");
            Runtime.TestGameRunning = false;
            File.WriteAllText(check, "No release feed.");
            var checking = ui.CheckUpdates();
            Assert(!ui.Window.IsEnabled && ui.CheckUpdates().IsCompleted, "update excludes duplicate actions");
            Wait(checking);
            Assert(status.Text == "No release feed." && ui.Window.IsEnabled, "offline message");
            File.WriteAllText(check, "update|v0.2.0 --other");
            Wait(ui.CheckUpdates());
            Assert(status.Text.StartsWith("Invalid update version"), "reject untrusted tag");
            File.WriteAllText(check, "update|v0.2.0");
            Wait(ui.CheckUpdates());
            Assert((string)button.Content == "Install v0.2.0 and restart" && !File.Exists(install), "explicit offer");
            Capture(ui, "Settings", "offer");
            File.WriteAllText(install, "bad hash");
            Wait(ui.CheckUpdates());
            Assert(status.Text == "bad hash" && (string)button.Content == "Check for updates", "retry damaged download");
            Wait(ui.CheckUpdates());
            File.WriteAllText(install, "");
            Wait(ui.CheckUpdates());
            Assert(status.Text.Contains("did not confirm"), "reject missing restart acknowledgement");
            Environment.SetEnvironmentVariable("RECOMPLAUNCHER", "1");
            var managed = new Launcher();
            Assert(!managed.Get<Button>("CheckUpdate").IsEnabled, "manager owns updates");
            Environment.SetEnvironmentVariable("RECOMPLAUNCHER", null);
            string notice = Path.Combine(Runtime.Data, "update-result.txt");
            File.WriteAllText(notice, "Installed v0.2.0");
            Directory.CreateDirectory(Runtime.Disc);
            File.WriteAllText(Path.Combine(Runtime.Disc, "default.xex"), "");
            string marker = Path.Combine(Runtime.Root, @"support\.prepare-required");
            File.WriteAllText(marker, "");
            ui.Show("Home");
            Assert((string)ui.Get<Button>("Play").Content == "PREPARE" &&
                status.Text.Contains("Installed v0.2.0") && !File.Exists(notice), "restarted update result");
            ui.Show("GameFiles");
            Wait(ui.Prepare("reprepare"));
            Assert(!File.Exists(marker) && status.Text.Contains("ready"), "reuse installed disc");
            ui.Show("Settings");
            Wait(ui.CheckUpdates());
            File.WriteAllText(install, "restart");
            bool closed = false;
            ui.Window.Closed += delegate { closed = true; };
            Wait(ui.CheckUpdates());
            Assert(closed && File.ReadAllText(log).Contains("RESTARTING"), "confirmed handoff closes launcher");
            Console.WriteLine("PASS · update offer, recovery, managed mode, installed disc reuse and restart handoff");
        }

        [STAThread]
        static int Main(string[] args)
        {
            try
            {
                if (args[0] == "-I") return Helper(args);
                if (args.Length == 2 && (args[1] == "portable" || args[1] == "handoff"))
                    return Portable(args[0], args[1] == "handoff");
                var nav = new Controller.Navigation();
                Assert(nav.Input(0x1000, 0, 0) == Key.None, "ignore held A on connect");
                Assert(nav.Input(0, 0, 0) == Key.None, "release");
                Assert(nav.Input(0x1000, 0, 0) == Key.Return, "confirm");
                Assert(nav.Input(0x1000, 0, 0) == Key.None, "no auto-repeat");
                Assert(nav.Input(0x2000, 0, 0) == Key.Escape, "back");
                Assert(nav.Input(0, 0, -28000) == Key.Down, "stick");
                Assert(nav.Input(0, 0, -28000) == Key.None, "stick held");
                Assert(nav.Input(0, 0, 0) == Key.None && nav.Input(1, 0, 0) == Key.Up, "D-pad");
                var start = Runtime.StartInfo(false);
                Assert(start.WorkingDirectory == Runtime.Game && start.FileName == Path.Combine(Runtime.Game, "WET.exe")
                    && start.Arguments == "" && !start.UseShellExecute, "direct play command");
                Assert(!start.EnvironmentVariables.ContainsKey("WET_DIAGNOSTICS") &&
                    Runtime.StartInfo(true).EnvironmentVariables["WET_DIAGNOSTICS"] == "1" &&
                    !Runtime.StartInfo(false).EnvironmentVariables.ContainsKey("WET_DIAGNOSTICS"), "single-run diagnostics");
                Assert(Runtime.CheckMedia(Runtime.Data).StartsWith("Missing "), "missing files");
                Assert(Runtime.Disc == Path.Combine(Runtime.Root, @"assets\disc"), "development media path");
                var timer = System.Diagnostics.Stopwatch.StartNew();
                string issue = Runtime.CheckMedia(Runtime.Disc) ?? Runtime.CheckBuild(Runtime.Game);
                Assert(issue == null, issue);
                Console.WriteLine("PASS · WET XEX, file sizes, binaries ({0} ms), play command, diagnostics isolation, controller navigation", timer.ElapsedMilliseconds);
                var app = new Application();
                SynchronizationContext.SetSynchronizationContext(new DispatcherSynchronizationContext());
                var ui = new Launcher();
                ui.ApplyContrast(false);
                Assert(ui.Get<Button>("CheckUpdate").Visibility == Visibility.Collapsed, "developer update control hidden");
                Assert(ui.Window.Cursor != null, "dagger cursor");
                ui.Show("GameFiles");
                var install = ui.Get<Button>("Install");
                Assert(install.Visibility == Visibility.Collapsed, "no installation without verification");
                Wait(ui.Prepare("install"));
                Assert(ui.Get<TextBlock>("Status").Text.StartsWith("Disc changed"), "reject unverified installation");
                var verify = ui.Prepare("verify");
                ui.Get<Button>("Cancel").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                Wait(verify);
                Assert(ui.Get<TextBlock>("Status").Text.StartsWith("Cancelled"), "cancel verification");
                Capture(ui, "GameFiles", "files");
                Wait(ui.Prepare("scan"));
                Assert(install.Visibility == Visibility.Visible, "verified ISO unlocks install");
                Console.WriteLine("PASS · unverified install refused, cancellation and read-only ISO verification");
                Capture(ui, "GameFiles", "verified");
                Capture(ui, "Settings", "settings");
                ui.ApplyContrast(true);
                Assert(ui.Window.Cursor == null && ui.Get<Canvas>("Poster").Visibility == Visibility.Hidden,
                    "high contrast cursor and artwork");
                Capture(ui, "Home", "contrast");
                ui.ApplyContrast(false);
                Capture(ui, "Home", "home");
                Wait(ui.RefreshTitle());
                Assert(ui.Get<Image>("Sharp").Source != null && ui.Get<Image>("Soft").Source != null &&
                    ui.Get<Canvas>("TornPaper").Children.Count == 9, "decoded both title frames and menu paper");
                Assert(ui.Get<StackPanel>("Home").Orientation == Orientation.Horizontal &&
                    ui.Get<Canvas>("Poster").Visibility == Visibility.Collapsed, "native home");
                Capture(ui, "Home", "native-home");
                Capture(ui, "GameFiles", "native-files");
                Capture(ui, "Settings", "native-settings");
                ui.ApplyContrast(true);
                Assert(ui.Get<Grid>("TitleArt").Visibility == Visibility.Collapsed &&
                    ui.Get<StackPanel>("Home").Orientation == Orientation.Vertical, "native high contrast");
                ui.ApplyContrast(false);
                Capture(ui, "Home", "native-restored");
                Console.WriteLine("PASS · native WET title, menu paper and high contrast recovery");
                Assert((string)ui.Get<Button>("Play").Content == "PLAY", "play available");
                Console.WriteLine("PASS · WPF layouts, cursor, high contrast, stills");
                app.Shutdown();
                return 0;
            }
            catch (Exception error)
            {
                Console.Error.WriteLine(error);
                return 1;
            }
        }
    }
}

