using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

namespace Wet
{
    internal static class Runtime
    {
        static Runtime() { } // Resolve data paths on first access inside the startup error handler.
#if TESTING
        internal static readonly string Root = Environment.GetCommandLineArgs()[1];
#else
        internal static readonly string Root = Path.GetDirectoryName(typeof(Runtime).Assembly.Location);
#endif
        internal static readonly string Payload = Path.Combine(Root, @"support\payload");
        static readonly string Helper = Path.Combine(Payload, @"tools\portable.py");
#if SHIPPING
        internal const bool Portable = true;
        internal static readonly string ConfigRoot = Payload, LauncherRoot = Payload;
#else
        internal static readonly bool Portable = File.Exists(Helper) || Directory.Exists(Path.Combine(Root, "game"));
        internal static readonly string ConfigRoot = Portable ? Payload : Root;
        internal static readonly string LauncherRoot = Portable ? Payload : Path.Combine(Root, "launcher");
#endif
#if TESTING
        static readonly string DefaultData = Portable ? Path.Combine(Root, @"support\launcher") :
            Path.GetDirectoryName(typeof(Runtime).Assembly.Location);
#else
        static readonly string DefaultData = Path.Combine(Root, Portable ? @"support\launcher" : @"out\launcher");
#endif
        internal static readonly string Game = Path.Combine(Root, Portable ? "game" : @"out\build\release");
        static readonly string FolderFile = Path.Combine(DefaultData, "install-folder.txt");
        static string storage;
        internal static string Storage { get { return storage ?? (storage = StorageFolder()); } }
        internal static void LoadStorage() { storage = StorageFolder(); }
        internal static bool Relocated { get { return Storage != Game; } }
        internal static string Data
        {
            get
            {
                if (!Relocated) return DefaultData;
                if (!Directory.Exists(Storage))
                    throw new DirectoryNotFoundException("Reconnect the drive or change your install folder in Game files.");
                return Path.Combine(Storage, "launcher");
            }
        }
        static string Assets { get { return Path.Combine(Relocated ? Storage : Root, "assets"); } }
        static string Installed { get { return Path.Combine(Assets, "installed"); } }

        internal static bool CanChooseFolder
        {
            get
            {
                return Portable && Environment.GetEnvironmentVariable("RECOMPLAUNCHER") != "1" &&
                    String.IsNullOrEmpty(Environment.GetEnvironmentVariable("RECOMPLAUNCHER_DATA")) &&
                    String.IsNullOrEmpty(Environment.GetEnvironmentVariable("WET_DATA"));
            }
        }

        static void CheckFolderFile()
        {
            CheckDataPath(Path.Combine(Root, "support"));
            CheckDataPath(DefaultData);
            CheckDataPath(FolderFile);
        }

        internal static string StorageFolder()
        {
#if !SHIPPING
            if (!Portable) return Game;
#endif
            string path = Environment.GetEnvironmentVariable("RECOMPLAUNCHER_DATA");
            if (String.IsNullOrEmpty(path)) path = Environment.GetEnvironmentVariable("WET_DATA");
            if (!String.IsNullOrEmpty(path)) return ValidateFolder(path, true);
            if (!CanChooseFolder) return Game;
            CheckFolderFile();
            try { path = File.ReadAllText(FolderFile, new UTF8Encoding(false, true)); }
            catch (FileNotFoundException) { return Game; }
            catch (DirectoryNotFoundException) { return Game; }
            return ValidateFolder(path, false);
        }

        static string ValidateFolder(string path, bool create)
        {
            path = path.Replace('/', '\\').TrimEnd('\\');
            const StringComparison compare = StringComparison.OrdinalIgnoreCase;
            if (String.IsNullOrWhiteSpace(path) || !String.Equals(Path.GetFullPath(path), path, compare) ||
                String.Equals(Path.GetPathRoot(path).TrimEnd('\\'), path, compare) ||
                (Root + "\\").StartsWith(path + "\\", compare) ||
                new[] { "game", "support", "assets" }.Any(name =>
                    (path + "\\").StartsWith(Path.Combine(Root, name) + "\\", compare)))
                throw new InvalidDataException("Choose an absolute, separate WET data folder without redirects.");

            CheckDataPath(path);
            if (File.Exists(Path.Combine(path, "WET.exe")) || File.Exists(Path.Combine(path, @"game\WET.exe")))
                throw new InvalidDataException("Select a data folder separate from the WET program files.");
            foreach (string name in new[] { "assets", "launcher", "logs", "cache", "hdd", "settings.toml", "WET.dll",
                                             ".wet-ready.json", ".wet-compiled.json", @"assets\installed", "compiler",
                                             @"launcher\preferences.ini", @"launcher\setup.log", @"launcher\updates.log" })
                CheckDataPath(Path.Combine(path, name));
            if (create) Directory.CreateDirectory(path);
            else if (!Directory.Exists(path))
                throw new DirectoryNotFoundException("Reconnect the drive or open WET Launcher to change the install folder.\n" + path);
            return path;
        }

        internal static string Destination(string parent)
        {
            var dir = new DirectoryInfo(parent);
            if (!dir.Exists) throw new DirectoryNotFoundException("Choose a folder on a connected drive.");
            CheckDataPath(dir.FullName);
            const string name = "Wet-Wetter-Edition";
            if (dir.Parent != null && (String.Equals(dir.Name, name, StringComparison.OrdinalIgnoreCase) ||
                File.Exists(Path.Combine(dir.FullName, ".wet-ready.json")) ||
                File.Exists(Path.Combine(dir.FullName, @"assets\installed\disc\default.xex"))))
                return dir.FullName;
            return Path.Combine(dir.FullName, name);
        }

        // The pointer lives with this copy of the launcher, outside the updater's program inventory.
        internal static void SetFolder(string path)
        {
            if (!CanChooseFolder) throw new InvalidOperationException("The install folder is managed externally.");
            Exclusive(delegate {
                CheckFolderFile();
                if (path == null)
                {
                    File.Delete(FolderFile);
                    storage = Game;
                    return true;
                }
                string target = ValidateFolder(path, true);
                using (new FileStream(Path.Combine(target, Guid.NewGuid().ToString("N") + ".tmp"),
                    FileMode.CreateNew, FileAccess.Write, FileShare.None, 1, FileOptions.DeleteOnClose)) { }
                Directory.CreateDirectory(DefaultData);
                string temp = FolderFile + "." + Guid.NewGuid().ToString("N");
                try
                {
                    File.WriteAllText(temp, target);
                    if (File.Exists(FolderFile)) File.Replace(temp, FolderFile, null);
                    else File.Move(temp, FolderFile);
                }
                finally { File.Delete(temp); }
                storage = target;
                return true;
            });
        }

        static void CheckDataPath(string path)
        {
            try
            {
                if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException("Redirected WET data path: " + path);
            }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
        }

        // Re-evaluate after setup. A loose disc folder by itself is a source, not a prior install.
        internal static string Disc
        {
            get
            {
                string legacy = Path.Combine(Assets, "disc");
                if (!Portable || (!Relocated && !Directory.Exists(Installed) && File.Exists(Path.Combine(legacy, "default.xex")) &&
                    (File.Exists(Path.Combine(Game, ".wet-ready.json")) ||
                     File.Exists(Path.Combine(Assets, @"pc\shader-inputs.dat"))))) return legacy;
                return Path.Combine(Installed, "disc");
            }
        }
        internal static string Logs { get { return Path.Combine(Storage, "logs"); } }
        internal static string Saves { get { return Path.Combine(Storage, @"hdd\hdd\Content"); } }
        internal static string Preferences { get { return Path.Combine(Data, "preferences.ini"); } }
        const string Exe = "WET.exe";
#if !SHIPPING
        static readonly string[] Binaries = {
            Exe, "WET.dll", "dxcompiler.dll", "dxil.dll", "avcodec-62.dll", "avutil-60.dll", "swresample-6.dll"
        };

#endif
        // The portable helper owns media checks, installation and shader preparation.
        // Use an executable and a single quoted path argument, never a shell.
        internal static void RunHelper(string operation, string source, string cancel, Action<string> output)
        {
            string args = operation;
            if (!String.IsNullOrEmpty(source))
            {
                string path = Path.GetFullPath(source);
                args += " \"--game=" + path + (path.EndsWith("\\") ? "\\" : "") + "\"";
            }
            RunPython(Helper, args, cancel, output);
        }

        static void ApplyStorage(ProcessStartInfo start)
        {
            // Do not let a saved choice become an explicit override after an updater restart.
            if (CanChooseFolder && Relocated) start.EnvironmentVariables["WET_DATA"] = ValidateFolder(Storage, false);
        }

        internal static string RunPython(string script, string args, string cancel, Action<string> output)
        {
            string python = Path.Combine(Payload, @"python\python.exe");
#if !SHIPPING
            if (!Portable)
            {
                python = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                      @"Programs\Python\Python312\python.exe");
            }
#endif
            if (!File.Exists(script) || !File.Exists(python))
                throw new FileNotFoundException("Missing WET support files. Extract the complete portable archive again.");
            string command = "-I -B -u " + (script == Helper ? "" : "-X utf8 ") + "\"" + script + "\" " + args;
            var start = new ProcessStartInfo(python, command) {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Root,
                RedirectStandardOutput = true, RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
            };
            if (script == Helper) ApplyStorage(start);
            if (script != Path.Combine(Payload, "check_updates.py") && script != Path.Combine(Payload, "install_update.py"))
                start.EnvironmentVariables.Remove("WET_GITHUB_TOKEN");
            if (cancel == null) start.EnvironmentVariables.Remove("WET_CANCEL_FILE");
            else start.EnvironmentVariables["WET_CANCEL_FILE"] = cancel;
            using (var process = Process.Start(start))
            {
                var errors = process.StandardError.ReadToEndAsync();
                string line, last = "";
                while ((line = process.StandardOutput.ReadLine()) != null)
                {
                    if (!String.IsNullOrWhiteSpace(line)) last = line;
                    if (output != null) output(line);
                }
                process.WaitForExit();
                string error = errors.GetAwaiter().GetResult().Trim();
                if (error.Length > 0 && output != null) output(error);
                if (process.ExitCode != 0)
                {
                    if (cancel != null && File.Exists(cancel)) return "";
                    throw new InvalidOperationException(error.Length > 0 ? error : last.Length > 0 ? last :
                        "WET " + Path.GetFileNameWithoutExtension(script) + " failed. Check the installation and retry.");
                }
                return last;
            }
        }

        internal static string Ready()
        {
#if !SHIPPING
            if (!Portable) return CheckMedia(Disc) ?? CheckBuild(Game);
#endif
            try { RunHelper("ready", null, null, null); return CheckMedia(Disc); }
            catch (Exception error) { return error.GetBaseException().Message; }
        }

        static string Digest(Stream input)
        {
            using (var hash = SHA256.Create())
                return BitConverter.ToString(hash.ComputeHash(input)).Replace("-", "").ToLowerInvariant();
        }

        // Pin the same manifest as tools/prepare.py. Parse only the handle we verified.
        const string DiscHash = "6c4f86dae6c584ea2b6102dade061eb0f8f22b447a3518b8ea1b16b8772ff353";
        internal static string CheckMedia(string disc)
        {
            string path = Path.Combine(ConfigRoot, @"config\disc.sha256");
            if (!File.Exists(path)) return "Missing disc.sha256. Restore the original WET support files.";
            bool matched = false;
            using (var manifest = File.OpenRead(path))
            using (var rows = new StreamReader(manifest))
            {
                if (Digest(manifest) != DiscHash)
                    return "Invalid disc.sha256. Restore the original WET support files.";
                manifest.Position = 0;
                string line;
                while ((line = rows.ReadLine()) != null)
                {
                    string[] fields = line.Split(new[] { ' ' }, 3);
                    if (fields[2].StartsWith("$SystemUpdate/")) continue;
                    var file = new FileInfo(Path.Combine(disc, fields[2]));
                    if (!file.Exists) return "Missing " + fields[2] + ". Check your disc in Game files.";
                    if (file.Length != Int64.Parse(fields[1])) return "Incorrect file size. Verify " + fields[2] + ".";
                    if (fields[2] != "default.xex") continue;
                    using (var stream = file.OpenRead())
                        matched = Digest(stream) == fields[0];
                    if (!matched) return "Unsupported default.xex. Verify the disc in Game files.";
                }
            }
            return matched ? null : "Incomplete disc manifest. Restore the original WET support files.";
        }

#if !SHIPPING
        internal static string CheckBuild(string game)
        {
            // The host uses the closest assets directory above its executable.
            for (var dir = new DirectoryInfo(game); dir != null &&
                 !String.Equals(dir.FullName, Root, StringComparison.OrdinalIgnoreCase); dir = dir.Parent)
                if (Directory.Exists(Path.Combine(dir.FullName, "assets")))
                    return "Move the extra assets folder out of " + dir.FullName + " before playing.";
            foreach (string file in Binaries)
            {
                var info = new FileInfo(Path.Combine(game, file));
                if (!info.Exists || info.Length == 0) return "Missing " + file + ". Rebuild WET in Game files.";
            }
            return null;
        }

#endif
#if TESTING
        // The private fixture never starts WET and must not inspect a player's running game.
        internal static bool TestGameRunning { get; set; }
        internal static bool Running() { return TestGameRunning; }
#else
        internal static bool Running()
        {
            foreach (var process in Process.GetProcessesByName("WET"))
            using (process)
            {
                try
                {
                    if (String.Equals(process.MainModule.FileName, Path.Combine(Game, Exe),
                                      StringComparison.OrdinalIgnoreCase)) return true;
                }
                catch (InvalidOperationException) { } // Exited during enumeration.
                catch (Win32Exception error)
                {
                    if (error.NativeErrorCode == 5 || error.NativeErrorCode == 299) return true;
                    throw;
                }
            }
            return false;
        }
#endif

        internal static bool SkipIntro()
        {
            try { return File.Exists(Preferences) && File.ReadLines(Preferences).Contains("skip_intro=1"); }
            catch (IOException) { return false; }
            catch (UnauthorizedAccessException) { return false; }
        }

        internal static ProcessStartInfo StartInfo(bool diagnostics)
        {
            var start = new ProcessStartInfo(Path.Combine(Game, Exe)) {
                WorkingDirectory = Game, UseShellExecute = false
            };
            ApplyStorage(start);
            start.EnvironmentVariables.Remove("WET_GITHUB_TOKEN");
#if !SHIPPING
            start.EnvironmentVariables.Remove("WET_TEST");
            start.EnvironmentVariables.Remove("WET_PAD");
#endif
            if (SkipIntro()) start.EnvironmentVariables["WET_SKIP_INTRO"] = "1";
            else start.EnvironmentVariables.Remove("WET_SKIP_INTRO");
            if (diagnostics) start.EnvironmentVariables["WET_DIAGNOSTICS"] = "1";
            else start.EnvironmentVariables.Remove("WET_DIAGNOSTICS");
            return start;
        }

        // Hold across setup or the launch transaction, including the direct shortcut.
        internal static T Exclusive<T>(Func<T> action)
        {
#if TESTING
            const string gateName = @"Local\XEXRecomp.WET.Launch.Tests";
#else
            const string gateName = @"Local\XEXRecomp.WET.Launch";
#endif
            using (var gate = new Mutex(false, gateName))
            {
                bool acquired;
                try { acquired = gate.WaitOne(0); }
                catch (AbandonedMutexException) { acquired = true; }
                if (!acquired) throw new InvalidOperationException("Another launch or setup is in progress.");
                try
                {
                    if (Running()) throw new InvalidOperationException("WET is already running.");
                    return action();
                }
                finally { gate.ReleaseMutex(); }
            }
        }

        internal static Process Play(bool diagnostics)
        {
            return Exclusive(delegate {
                string issue = Ready();
                if (issue != null) throw new InvalidOperationException(issue);
                var process = Process.Start(StartInfo(diagnostics));
                if (process == null) throw new InvalidOperationException("Windows could not start WET.");
                return process;
            });
        }

        internal static string[] Sources(string source)
        {
#if !SHIPPING
            if (!Portable) return new[] { Root, Assets }.Where(Directory.Exists)
                .SelectMany(dir => Directory.GetFiles(dir, "*.iso")).ToArray();
#endif
            if (!String.IsNullOrEmpty(source)) return new[] { source };
            if (!Directory.Exists(Assets)) return new string[0];
            var images = Directory.GetFiles(Assets, "*.iso");
            if (images.Length > 0) return images;
            bool nested = Directory.Exists(Installed);
            return new[] { Disc, Assets }.Concat(Directory.GetDirectories(Assets).Where(path =>
                    !String.Equals(path, Installed, StringComparison.OrdinalIgnoreCase) &&
                    !(nested && String.Equals(Path.GetFileName(path), "disc", StringComparison.OrdinalIgnoreCase))))
                .Where(path => File.Exists(Path.Combine(path, "default.xex")))
                .Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
        }

        internal static string SourceStamp(string source = null)
        {
            return String.Join("|", Sources(source).OrderBy(path => path).Select(path =>
                new FileInfo(Directory.Exists(path) ? Path.Combine(path, "default.xex") : path))
                .Where(f => f.Exists).Select(f => f.FullName + ":" + f.Length + ":" + f.LastWriteTimeUtc.Ticks));
        }
    }
}

