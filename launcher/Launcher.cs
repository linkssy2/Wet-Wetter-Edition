using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

[assembly: AssemblyTitle("WET Launcher")]
[assembly: AssemblyProduct("Wet: Wetter Edition")]

namespace Wet
{
    sealed partial class Launcher : System.Windows.Forms.IWin32Window
    {
        internal readonly Window Window;
        IntPtr System.Windows.Forms.IWin32Window.Handle { get { return new System.Windows.Interop.WindowInteropHelper(Window).Handle; } }
        readonly DispatcherTimer poll = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(20) };
        readonly DispatcherTimer watch = new DispatcherTimer { Interval = TimeSpan.FromSeconds(1) };
        string setupLog { get { return Path.Combine(Runtime.Data, "setup.log"); } }
        string page = "Home", verified, marker, source, matched;
        Process game;
        bool running, restore, busy;
        bool keyboard;
        Point lastPointer;
        Cursor mouseCursor;
        int revision;

        [STAThread]
        static int Main()
        {
            bool first;
            using (var gate = new Mutex(true, @"Local\XEXRecomp.WET.Launcher", out first))
            using (var raise = new EventWaitHandle(false, EventResetMode.AutoReset, @"Local\XEXRecomp.WET.Raise"))
            {
                if (!first) { raise.Set(); return 0; }
                try
                {
                    var app = new Application();
                    while (true)
                    {
                        try { Runtime.LoadStorage(); break; }
                        catch (Exception error)
                        {
                            if (!Runtime.CanChooseFolder) throw;
                            var choice = MessageBox.Show(error.GetBaseException().Message +
                                "\n\nReconnect your drive and choose Yes to retry. Choose No to use the portable folders instead. No files will be moved.",
                                "WET install folder unavailable", MessageBoxButton.YesNoCancel,
                                MessageBoxImage.Warning, MessageBoxResult.Cancel);
                            if (choice == MessageBoxResult.Cancel) return 1;
                            if (choice == MessageBoxResult.No) { Runtime.SetFolder(null); break; }
                        }
                    }
                    var ui = new Launcher();
                    ui.watch.Tick += delegate {
                        if (!raise.WaitOne(0)) return;
                        ui.Window.WindowState = WindowState.Normal;
                        ui.Window.Activate();
                    };
                    return app.Run(ui.Window);
                }
                catch (Exception error)
                {
                    MessageBox.Show(error.GetBaseException().Message, "WET Launcher", MessageBoxButton.OK, MessageBoxImage.Error);
                    return 1;
                }
            }
        }

        internal T Get<T>(string name) where T : class { return (T)Window.FindName(name); }
        Button Button(string name) { return Get<Button>(name); }
        CheckBox Option(string name) { return Get<CheckBox>(name); }
        bool On(string name) { return Option(name).IsChecked == true; }
        void Click(string name, Action action) { Button(name).Click += delegate { Guard(action); }; }
        void Status(string message)
        {
            var label = Get<TextBlock>("Status");
            label.Text = message;
            label.ToolTip = message;
        }
        void Guard(Action action)
        {
            try { action(); }
            catch (Exception error) { Status(error.GetBaseException().Message); }
        }

        static T Art<T>(string name, string fallback, Func<Stream, T> read)
        {
            if (Runtime.Portable)
            {
                try { using (var file = File.OpenRead(Path.Combine(Runtime.Payload, name))) return read(file); }
                catch (Exception) { } // Missing or invalid external art falls back to the embedded original.
            }
            using (var stream = typeof(Launcher).Assembly.GetManifestResourceStream(fallback))
                return read(stream);
        }

        internal Launcher()
        {
            var assembly = typeof(Launcher).Assembly;
            using (var stream = assembly.GetManifestResourceStream("Wet.MainWindow"))
                Window = (Window)XamlReader.Load(stream);
            Window.Icon = Art("wet.ico", "Wet.Icon", stream =>
                BitmapFrame.Create(stream, BitmapCreateOptions.None, BitmapCacheOption.OnLoad));
            var area = SystemParameters.WorkArea;
            double scale = Math.Min(1, Math.Min(area.Width / Window.Width, area.Height / Window.Height));
            Window.Width *= scale;
            Window.Height *= scale;
            DrawPoster();
            Click("Min", () => Window.WindowState = WindowState.Minimized);
            Click("Close", Window.Close);
            Click("Quit", Window.Close);
            Get<Grid>("Bar").MouseLeftButtonDown += delegate(object sender, MouseButtonEventArgs e) {
                if (e.OriginalSource == sender && e.LeftButton == MouseButtonState.Pressed) Window.DragMove();
            };
            Click("Play", Play);
            Click("Files", () => Show("GameFiles"));
            Click("Preferences", () => Show("Settings"));
            Click("Back", () => Show("Home"));
            Click("Saves", () => Open(Runtime.Saves));
            Click("Logs", () => {
                var log = Directory.Exists(Runtime.Logs) ? new DirectoryInfo(Runtime.Logs)
                    .GetFiles("wet*.log").OrderByDescending(f => f.LastWriteTimeUtc).FirstOrDefault() : null;
                if (log == null) throw new FileNotFoundException("No game log yet. Enable diagnostics and play WET.");
                View(log.FullName);
            });
            Click("Open", () => Open(Runtime.Relocated ? Runtime.Storage : Runtime.Root));
            Click("Scan", () => Setup("scan"));
            Click("Verify", () => Setup("verify"));
            Click("Install", () => Setup("install"));
            foreach (var item in Get<StackPanel>("Settings").Children.OfType<Button>())
                item.Padding = new Thickness(13, 1, 13, 1);
            Click("Language", () => ChangeLanguage(1));
            if (Runtime.Portable)
            {
                ConfigureUpdates();
                foreach (var button in Get<StackPanel>("GameFiles").Children.OfType<Button>())
                    if (button != Button("Install")) button.Padding = new Thickness(13, 1, 13, 1);
                Button("Install").Height = 46;
                Button("Install").FontSize = 29;
                Button("Build").Content = "Choose ISO or extracted game…";
                Button("Scan").Content = "Check source";
                Button("Refresh").Visibility = Visibility.Visible;
                Click("ChooseFolder", ChooseFolder);
                Click("DefaultFolder", () => ConfirmFolder(null));
                FolderLabel();
                Click("Build", ChooseSource);
                Click("ResetSource", () => SelectSource(null));
                Click("Refresh", () => Setup("ready"));
            }
#if !SHIPPING
            else Click("Build", () => Setup("build"));
#endif
            Click("Cancel", Cancel);
            Click("SetupLog", () => View(setupLog));
            Guard(LoadPreferences);
            foreach (string name in new[] { "Minimize", "SkipIntro", "Reduce" })
                Option(name).Click += delegate {
                    Motion();
                    Guard(() => {
                        Directory.CreateDirectory(Runtime.Data);
                        File.WriteAllLines(Runtime.Preferences, new[] { On("Minimize") ? "minimize=1" : "minimize=0",
                                                        On("SkipIntro") ? "skip_intro=1" : "skip_intro=0",
                                                        On("Reduce") ? "reduce=1" : "reduce=0" });
                    });
                };
            Window.PreviewKeyDown += delegate(object sender, KeyEventArgs e) {
                if (Keyboard.Modifiers != ModifierKeys.None) return;
                if (e.IsRepeat && (!keyboard || e.Key == Key.Return || e.Key == Key.Escape)) { e.Handled = true; return; }
                keyboard = true;
                lastPointer = Mouse.GetPosition(Window);
                PadCursor(false);
                e.Handled = Navigate(e.Key);
            };
            Window.PreviewMouseMove += delegate(object sender, MouseEventArgs e) { Pointer(e.GetPosition(Window), false); };
            Window.PreviewMouseDown += delegate { Pointer(Mouse.GetPosition(Window), true); };
            Window.PreviewMouseWheel += delegate { Pointer(Mouse.GetPosition(Window), true); };
            Window.MouseRightButtonUp += delegate { if (!Window.ForceCursor) Navigate(Key.Escape); };
            poll.Tick += delegate {
                var key = Controller.Poll(Window.IsActive && Window.IsEnabled && Window.WindowState != WindowState.Minimized);
                Gamepad(key, Controller.Connected);
            };
            watch.Tick += async delegate { Guard(Refresh); await RefreshTitle(); };
            Window.Loaded += async delegate {
                SystemParameters.StaticPropertyChanged += SystemChanged;
                Guard(Refresh);
                Show("Home");
                poll.Start();
                watch.Start();
                Motion();
                await RefreshTitle();
            };
            Window.Activated += delegate { lastPointer = Mouse.GetPosition(Window); Motion(); };
            Window.Deactivated += delegate { Controller.Poll(false); PadCursor(false); keyboard = false; Motion(); };
            Window.StateChanged += delegate { Motion(); };
            Window.Closing += delegate(object sender, CancelEventArgs e) {
                if (busy)
                {
                    e.Cancel = true;
                    if (marker != null) Guard(Cancel);
                    else Status(Runtime.Portable ? "Finishing the current operation…" : "Finishing the build. View the setup log for progress.");
                }
            };
            Window.Closed += delegate {
                poll.Stop();
                watch.Stop();
                SystemParameters.StaticPropertyChanged -= SystemChanged;
                if (game != null) game.Dispose();
            };
            ApplyContrast(SystemParameters.HighContrast);
        }

        void PadCursor(bool pad)
        {
            if (Window.ForceCursor == pad) return;
            Window.Cursor = pad ? Cursors.None : mouseCursor;
            Window.ForceCursor = pad;
            Hints();
            Mouse.UpdateCursor();
        }

        internal void Pointer(Point position, bool pressed)
        {
            // Layout changes can deliver another move under a stationary pointer.
            if (!Window.IsActive || (!pressed && position == lastPointer)) return;
            lastPointer = position;
            keyboard = false;
            PadCursor(false);
            if (!Window.IsMouseCaptureWithin)
                foreach (var target in Choices())
                    if (target.IsMouseOver && !target.IsFocused) target.Focus();
        }

        internal void Gamepad(Key key, bool connected)
        {
            if (!connected) { PadCursor(false); return; }
            if (key == Key.None) return;
            keyboard = false;
            lastPointer = Mouse.GetPosition(Window);
            if (Window.IsMouseCaptureWithin) Mouse.Capture(null);
            PadCursor(true);
            Navigate(key);
        }

        void LoadPreferences()
        {
            string prefs = Runtime.Preferences;
            var lines = File.Exists(prefs) ? File.ReadAllLines(prefs) : new string[0];
            Option("Minimize").IsChecked = !lines.Contains("minimize=0");
            Option("SkipIntro").IsChecked = lines.Contains("skip_intro=1");
            Option("Reduce").IsChecked = lines.Contains("reduce=1");
        }

        void FolderLabel()
        {
            var label = Get<TextBlock>("Location");
            label.Text = Runtime.Relocated ? Runtime.Storage : "Portable · " + Runtime.Root;
            label.Visibility = Visibility.Visible;
            Button("ChooseFolder").Visibility = Runtime.CanChooseFolder ? Visibility.Visible : Visibility.Collapsed;
            Button("DefaultFolder").Visibility = Runtime.CanChooseFolder && Runtime.Relocated ?
                Visibility.Visible : Visibility.Collapsed;
        }

        void ChooseFolder()
        {
            using (var picker = new System.Windows.Forms.FolderBrowserDialog {
                Description = "Choose a drive or folder for Wet-Wetter-Edition, or select an existing WET installation.",
                SelectedPath = Runtime.Relocated ? Runtime.Storage : ""
            })
            {
                if (picker.ShowDialog(this) == System.Windows.Forms.DialogResult.OK)
                    ConfirmFolder(Runtime.Destination(picker.SelectedPath));
            }
        }

        void ConfirmFolder(string path)
        {
            if (MessageBox.Show(Window, "Use this location for installed game files, saves and settings?\n\n" +
                (path ?? Runtime.Root) + "\n\nExisting files stay where they are. You may need to install WET again.",
                "WET install folder", MessageBoxButton.OKCancel, MessageBoxImage.Question) != MessageBoxResult.OK) return;
            ChangeFolder(path);
        }

        internal void ChangeFolder(string path)
        {
            if (busy || running) return;
            Runtime.SetFolder(path);
            ++revision;
            FolderLabel();
            // An automatically detected ISO in the old assets folder remains a valid source.
            if (source == null && verified != null) source = matched;
            verified = matched = null;
            Button("Install").Visibility = Visibility.Collapsed;
            Button("ChooseFolder").Focus();
            LoadPreferences();
            Motion();
            Status("Install folder saved. No files moved. Check your source or go back to play.");
            if (source != null) SelectSource(source);
        }

        void ChooseSource()
        {
            var picker = new Microsoft.Win32.OpenFileDialog {
                Title = "Select the WET disc ISO or default.xex inside the extracted game",
                Filter = "WET ISO or extracted default.xex|*.iso;default.xex"
            };
            if (picker.ShowDialog(Window) != true) return;
            SelectSource(String.Equals(Path.GetFileName(picker.FileName), "default.xex", StringComparison.OrdinalIgnoreCase)
                ? Path.GetDirectoryName(picker.FileName) : picker.FileName);
        }

        void SelectSource(string path)
        {
            source = path;
            Button("ResetSource").Visibility = source == null ? Visibility.Collapsed : Visibility.Visible;
            Button("Scan").ToolTip = source;
            Setup("scan");
        }

        string Confirmation()
        {
            return Runtime.Portable ? "Ready to install. Select Install to prepare WET.\n" + Path.GetFileName(matched) :
                "Ready to install. Select Install to extract and build WET.";
        }

        static void Open(string dir)
        {
            if (!Directory.Exists(dir)) throw new DirectoryNotFoundException("Folder not created yet. Play WET first.");
            using (Process.Start(new ProcessStartInfo(dir) { UseShellExecute = true })) { }
        }

        static void View(string path)
        {
            if (!File.Exists(path)) throw new FileNotFoundException("No log written yet.");
            using (Process.Start(new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "notepad.exe"),
                "\"" + path + "\"") { UseShellExecute = false })) { }
        }

        ButtonBase[] Choices()
        {
            return Get<StackPanel>(page).Children.OfType<ButtonBase>().Concat(new[] { Button("Back") })
                .Where(b => b.IsEnabled && b.Visibility == Visibility.Visible).ToArray();
        }

        // The SDK reads this numeric Xbox language at boot on all launch paths.
        static readonly int[] LanguageIds = { 0, 1, 4, 3, 5, 6 };
        static readonly string[] Languages = { "Auto", "English", "Français", "Deutsch", "Español", "Italiano" };

        void ChangeLanguage(int step)
        {
            int index = step == 0 ? GameLanguage(0) : Runtime.Exclusive(() => GameLanguage(step));
            Button("Language").Content = "Game language     ‹  " + Languages[index] + "  ›";
            if (step != 0) Status(index == 0 ? "Auto follows Windows. Unsupported languages use English." :
                "Game language saved. WET will use " + Languages[index] + " on its next launch.");
        }

        static int GameLanguage(int step)
        {
            string path = Path.Combine(Runtime.Storage, "settings.toml");
            bool existing = File.Exists(path);
            if (!existing && step == 0) return 0;
            string source = existing ? path : Path.Combine(Runtime.ConfigRoot,
                @"config\windows-defaults.txt");
            string text = File.ReadAllText(source, new UTF8Encoding(false, true));
            // Only edit the root key in the game's flat settings. Preserve other fields and comments.
            var table = Regex.Match(text, @"(?m)^[ \t]*\[");
            string root = table.Success ? text.Substring(0, table.Index) : text;
            var rows = Regex.Matches(root, @"(?m)^[ \t]*(?:language|'language'|""language"")[ \t]*=[ \t]*([^\r\n#]*)");
            int id = 0;
            if (root.Contains("'''") || root.Contains("\"\"\"") || rows.Count > 1 ||
                (rows.Count == 1 && !Int32.TryParse(rows[0].Groups[1].Value, out id)))
                throw new InvalidDataException("Check the language setting in settings.toml before changing it.");
            int index = Array.IndexOf(LanguageIds, id);
            if (index < 0) index = 1; // Unsupported console languages resolve to English.
            if (step == 0) return index;
            index = (index + step + Languages.Length) % Languages.Length;
            string value = LanguageIds[index].ToString();
            if (rows.Count == 0) text = "language = " + value + Environment.NewLine + text;
            else
            {
                var field = rows[0].Groups[1];
                text = text.Remove(field.Index, field.Value.TrimEnd().Length).Insert(field.Index, value);
            }
            string temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try
            {
                File.WriteAllText(temp, text);
                if (existing) File.Replace(temp, path, null);
                else File.Move(temp, path);
            }
            finally { File.Delete(temp); }
            return index;
        }

        internal bool Navigate(Key key)
        {
            if (key == Key.Escape)
            {
                if (page == "Home") Window.Close();
                else if (!busy) Show("Home");
                else if (marker != null) Guard(Cancel);
                return true;
            }
            var items = Choices();
            var selected = Keyboard.FocusedElement as ButtonBase;
            if (key == Key.Return)
            {
                if (selected == null || !selected.IsEnabled) return false;
                var check = selected as CheckBox;
                if (check != null) check.IsChecked = check.IsChecked != true;
                selected.RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent));
                return true;
            }
            int step = key == Key.Down || key == Key.Right ? 1 : key == Key.Up || key == Key.Left ? -1 : 0;
            if (selected == Button("Language") && selected.IsEnabled && (key == Key.Left || key == Key.Right))
            {
                Guard(() => ChangeLanguage(step));
                return true;
            }
            if (step == 0 || items.Length == 0) return false;
            int index = Array.IndexOf(items, selected);
            items[index == -1 ? 0 : (index + step + items.Length) % items.Length].Focus();
            return true;
        }

        internal void Show(string target)
        {
            ++revision;
            if (page == "Settings" && target != page) ClearOffer();
            Get<StackPanel>(page).Visibility = Visibility.Collapsed;
            string previous = page;
            page = target;
            Get<StackPanel>(page).Visibility = Visibility.Visible;
            TitleLayout();
            Button("Back").Visibility = page == "Home" ? Visibility.Collapsed : Visibility.Visible;
            Get<TextBlock>("Page").Text = page == "Settings" ? "LAUNCHER SETTINGS" :
                page == "GameFiles" ? "GAME FILES" : "MAIN MENU";
            Status(page == "GameFiles" ? (verified != null ? Confirmation() :
                Runtime.Portable ? "Place your disc in assets and check the source, or choose an ISO or extracted game." :
                "Place your WET disc ISO in assets, then check the source.") :
                "Diagnostics apply to one launch. Your other preferences are saved automatically.");
            if (page == "Settings") Guard(() => ChangeLanguage(0));
            if (page == "Home") Guard(Readiness);
            var preferred = page != "Home" ? null : previous == "GameFiles" ? Button("Files") :
                previous == "Settings" ? Button("Preferences") : null;
            (preferred ?? Choices().First()).Focus();
        }

        async void Readiness()
        {
            if (running) { Status("WET is running."); return; }
            if (Runtime.Portable)
            {
                if (!managed && File.Exists(Path.Combine(Runtime.Root, @"support\.prepare-required")) &&
                    File.Exists(Path.Combine(Runtime.Disc, "default.xex")))
                {
                    Button("Play").IsEnabled = true;
                    Button("Play").Content = "PREPARE";
                    HomeStatus("Select Prepare to update WET using your installed disc files.");
                    return;
                }
                int request = ++revision;
                Button("Play").IsEnabled = false;
                Button("Play").Content = "CHECKING";
                Status("Checking installation…");
                string issue = await Task.Run(() => Runtime.Ready());
                if (revision != request || running || busy) return;
                Button("Play").IsEnabled = true;
                Button("Play").Content = issue == null ? "PLAY" : "INSTALL";
                if (issue == "WET setup: WET game code is missing or stale. Run Install again.")
                {
                    // The standalone updater can only invalidate the bundled game's receipt.
                    if (Runtime.Relocated && !managed && File.Exists(Path.Combine(Runtime.Disc, "default.xex")))
                    {
                        Button("Play").Content = "PREPARE";
                        issue = "Select Prepare to update WET using your installed disc files.";
                    }
                    else if (!File.Exists(Path.Combine(Runtime.Storage, "WET.dll")) &&
                             !File.Exists(Path.Combine(Runtime.Storage, ".wet-ready.json")))
                        issue = "Select Install to verify your WET disc.";
                }
                HomeStatus(issue ?? "Ready to play");
                if (Keyboard.FocusedElement == Button("Files")) Button("Play").Focus();
                return;
            }
#if !SHIPPING
            Guard(() => {
                string media = Runtime.CheckMedia(Runtime.Disc);
                string build = Runtime.CheckBuild(Runtime.Game);
                Button("Play").Content = media != null ? "INSTALL" : build != null ? "GAME SETUP" : "PLAY";
                Status(media ?? build ?? "Ready to play");
            });
#endif
        }

        async void Play()
        {
            if (busy || running) return;
            string action = (string)Button("Play").Content;
            if (action != "PLAY")
            {
                Show("GameFiles");
                if (action == "INSTALL") Setup("scan");
                else if (action == "PREPARE") Setup("reprepare");
#if !SHIPPING
                else { Status(Runtime.CheckBuild(Runtime.Game) ?? "Build ready. Go back to play."); Button("Build").Focus(); }
#endif
                return;
            }
            bool diagnostics = On("Diagnostics");
            busy = true;
            Get<StackPanel>("Home").IsEnabled = false;
            Status("Checking files and starting WET…");
            try
            {
                game = await Task.Run(() => Runtime.Play(diagnostics));
                Option("Diagnostics").IsChecked = false;
                restore = On("Minimize");
                if (restore) Window.WindowState = WindowState.Minimized;
            }
            catch (Exception error) { Status(error.GetBaseException().Message); }
            finally
            {
                busy = false;
                Get<StackPanel>("Home").IsEnabled = true;
                Guard(Refresh);
            }
        }

        void Refresh()
        {
            if (busy) return;
            if (verified != null && Runtime.SourceStamp(source) != verified)
            {
                verified = null;
                Button("Install").Visibility = Visibility.Collapsed;
                if (page == "GameFiles" && !running)
                {
                    if (Runtime.Portable) { Setup("scan"); return; }
#if !SHIPPING
                    Status("Disc changed. Check the source ISO again.");
#endif
                }
            }
            bool active = (game != null && !game.HasExited) || Runtime.Running();
            if (running == active && (game == null || active)) return;
            running = active;
            Button("Play").IsEnabled = !active;
            EnableSetup();
            Motion();
            if (page == "Home") Guard(Readiness);
            if (active || game == null) return;
            int code = game.ExitCode;
            game.Dispose();
            game = null;
            if (restore) Window.WindowState = WindowState.Normal;
            if (code != 0) Status(String.Format("WET exited with code 0x{0:X8}. View the game log in Settings.", code));
            if (page == "Home") Button("Play").Focus();
        }

        void EnableSetup()
        {
            Button("Language").IsEnabled = !running && !busy;
            foreach (string name in new[] { "Scan", "Verify", "Install", "Build", "ResetSource", "Refresh",
                                            "ChooseFolder", "DefaultFolder" })
                Button(name).IsEnabled = !running && !busy;
            Button("Back").IsEnabled = !busy;
        }

        void Cancel()
        {
            if (marker == null) return;
            File.WriteAllText(marker, "");
            Button("Cancel").IsEnabled = false;
            Status("Cancelling after the current file…");
        }

#if !SHIPPING
        // Only fixed local commands are passed to cmd.exe. The scripts resolve and verify player files.
        int Run(string command)
        {
            var start = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "cmd.exe"),
                "/d /c " + command + " 2>&1") {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Runtime.Root,
                RedirectStandardOutput = true
            };
            start.EnvironmentVariables.Remove("WET_GITHUB_TOKEN");
            if (marker != null) start.EnvironmentVariables["WET_CANCEL_FILE"] = marker;
            else start.EnvironmentVariables.Remove("WET_CANCEL_FILE");
            using (var log = new StreamWriter(setupLog, true))
            {
                log.AutoFlush = true;
                log.WriteLine(Environment.NewLine + DateTime.Now.ToString("s") + " " + command);
                using (var process = Process.Start(start))
                {
                    string line, last = "";
                    while ((line = process.StandardOutput.ReadLine()) != null)
                    {
                        log.WriteLine(line);
                        if (!String.IsNullOrWhiteSpace(line)) last = line;
                        if (line.EndsWith("%") && marker != null)
                            Window.Dispatcher.Invoke(() => { if (!File.Exists(marker)) Status(line); });
                    }
                    process.WaitForExit();
                    log.WriteLine("Exit code " + process.ExitCode);
                    if (process.ExitCode != 0 && marker != null && !File.Exists(marker) && last != "")
                        throw new InvalidOperationException(last);
                    return process.ExitCode;
                }
            }
        }

#endif
        async void Setup(string operation) { await Prepare(operation); }

        int PortableSetup(string operation)
        {
            bool prepare = operation == "install" || operation == "reprepare";
            string command = operation == "scan" ? "verify-source" : prepare ? "prepare" :
                operation == "verify" ? "verify-files" : "ready";
            string path = operation == "reprepare" ? Runtime.Disc : operation == "install" ? matched :
                operation == "scan" ? source : null;
            using (var log = new StreamWriter(setupLog, true))
            {
                log.AutoFlush = true;
                log.WriteLine(Environment.NewLine + DateTime.Now.ToString("s") + " " + command);
                Action<string> write = line => {
                    log.WriteLine(line);
                    if (operation == "scan" && line.StartsWith("Source: ")) matched = line.Substring(8).Trim();
                    if (line.EndsWith("%") || line.StartsWith("Compiling ") || line.StartsWith("Preparing "))
                        Window.Dispatcher.Invoke(() => { if (!File.Exists(marker)) Status(line); });
                };
                try
                {
                    Runtime.RunHelper(command, path, marker, write);
                    if (prepare && !File.Exists(marker))
                        Runtime.RunHelper("ready", null, null, write);
                }
                catch (Exception error) { log.WriteLine(error.Message); throw; }
            }
            return 0;
        }

        internal async Task Prepare(string operation)
        {
            if (busy || running) return;
            busy = true;
            EnableSetup();
            Button("Install").Visibility = Visibility.Collapsed;
            Button("SetupLog").Focus();
            try
            {
                Directory.CreateDirectory(Runtime.Data);
                bool scan = operation == "scan", install = operation == "install";
                string previous = verified;
                verified = null;
                if (scan) matched = null;
                string stamp = scan || install ? Runtime.SourceStamp(source) : "";
                if (install && (stamp == "" || previous != stamp))
                    throw new InvalidOperationException("Disc changed. Check the source again.");
                if (operation != "build" && operation != "ready")
                {
                    marker = Path.Combine(Runtime.Data, Guid.NewGuid().ToString("N") + ".cancel");
                    Button("Cancel").Content = operation == "reprepare" ? "Cancel preparation" :
                        install ? "Cancel installation" : "Cancel verification";
                    Button("Cancel").Visibility = Visibility.Visible;
                    Button("Cancel").IsEnabled = true;
                }
                Status(operation == "ready" ? "Checking installation…" : scan ? "Checking your disc…" :
                       operation == "reprepare" ? "Preparing the update from your installed disc files…" :
                       install && Runtime.Portable ? "Installing WET and preparing shaders…" :
                       install ? "Installing and building WET. This can take several minutes." :
                       operation == "verify" ? "Verifying all extracted files…" : "Building WET. View setup log for progress.");
                int code = await Task.Run(() => Runtime.Exclusive(delegate {
#if SHIPPING
                    return PortableSetup(operation);
#else
                    if (Runtime.Portable) return PortableSetup(operation);
                    if (scan) return Run("prepare.cmd --verify");
                    if (operation == "verify") return Run("prepare.cmd --verify-files");
                    if (install)
                    {
                        int result = Run("prepare.cmd");
                        if (result != 0) return result;
                        bool cancelled = Window.Dispatcher.Invoke(() => {
                            if (File.Exists(marker)) return true;
                            marker = null;
                            Button("Cancel").Visibility = Visibility.Collapsed;
                            Status("Building WET. View the setup log for progress.");
                            return false;
                        });
                        if (cancelled) return 1;
                    }
                    return Run("build.cmd");
#endif
                }));
                if (File.Exists(marker)) { Status("Cancelled. You can safely retry setup."); return; }
                if (code != 0) throw new InvalidOperationException("Setup stopped (" + code + "). View the setup log, correct the problem and retry.");
                if (scan)
                {
                    if (stamp == "" || stamp != Runtime.SourceStamp(source))
                        throw new InvalidOperationException("Disc changed. Check the source again.");
                    if (Runtime.Portable && String.IsNullOrEmpty(matched))
                        throw new InvalidOperationException("No verified source returned. Choose a WET ISO or extracted game.");
                    verified = stamp;
                    Button("Install").ToolTip = matched;
                    Button("Install").Visibility = Visibility.Visible;
                    Status(Confirmation());
                }
                else if (operation == "verify") Status("Installed files verified.");
                else if (Runtime.Portable) Status("WET is ready. Go back to play.");
#if !SHIPPING
                else Status(Runtime.CheckMedia(Runtime.Disc) ?? Runtime.CheckBuild(Runtime.Game) ?? "Build complete. Go back to play.");
#endif
            }
            catch (Exception error) { Status(error.GetBaseException().Message); }
            finally
            {
                if (marker != null) Guard(() => File.Delete(marker));
                marker = null;
                Button("Cancel").Visibility = Visibility.Collapsed;
                busy = false;
                EnableSetup();
                (verified == null ? Button("Back") : Button("Install")).Focus();
            }
        }
    }
}
