using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;

namespace Wet
{
    sealed partial class Launcher
    {
        const string StableVersion = @"v?(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){1,2}";
        readonly bool managed = Environment.GetEnvironmentVariable("RECOMPLAUNCHER") == "1";
        string updateLog { get { return Path.Combine(Runtime.Data, "updates.log"); } }
        string updateTag;

        void ConfigureUpdates()
        {
            var button = Button("CheckUpdate");
            button.Visibility = Visibility.Visible;
            if (managed)
            {
                button.Content = "Updates via RecompLauncher";
                button.IsEnabled = false;
            }
            else button.Click += async delegate { await CheckUpdates(); };

            // Display only. The updater validates release metadata and checks the installed version.
            try
            {
                string info = File.ReadAllText(Path.Combine(Runtime.Payload, "release.json"));
                var version = Regex.Match(info, @"""version""\s*:\s*""(" + StableVersion + @")""");
                if (version.Success) Get<TextBlock>("Edition").Text += "   /   v" + version.Groups[1].Value.TrimStart('v');
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }

        void LogUpdate(string line)
        {
            // A log failure must never prevent closing after the installer takes over.
            try
            {
                Directory.CreateDirectory(Runtime.Data);
                File.AppendAllText(updateLog, line + Environment.NewLine);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }

        void HomeStatus(string normal)
        {
            Status(normal);
            if (managed) return;
            string file = Path.Combine(Runtime.Root, @"support\launcher\update-result.txt");
            if (!File.Exists(file)) return;
            Guard(() => {
                string message = File.ReadAllText(file).Trim();
                if (message.Length > 0)
                {
                    Status(message + "\n" + normal);
                    LogUpdate("Update result: " + message);
                }
                File.Delete(file);
            });
        }

        void ClearOffer()
        {
            updateTag = null;
            if (!managed) Button("CheckUpdate").Content = "Check for updates";
        }

        string RunUpdate(string tag)
        {
            if (Runtime.Running()) throw new InvalidOperationException("Close WET before updating.");
            string script = tag == null ? "check_updates.py" : "install_update.py";
            string args = "";
            if (tag != null)
                using (var current = Process.GetCurrentProcess())
                    args = "--install " + tag + " --wait-pid " + current.Id;
            LogUpdate(DateTime.Now.ToString("s") + " " + script + " " + args);
            // The installer itself acquires the same mutex as preparation and Play.
            return Runtime.RunPython(Path.Combine(Runtime.Payload, script), args, null, line => {
                LogUpdate(line);
                if (!line.StartsWith("PROGRESS ", StringComparison.Ordinal)) return;
                string[] parts = line.Split(new[] { ' ' }, 3);
                int value;
                if (parts.Length == 3 && Int32.TryParse(parts[1], out value) && value >= 0 && value <= 100)
                    Window.Dispatcher.Invoke(() => Status(value + "%   /   " + parts[2]));
            });
        }

        internal async Task CheckUpdates()
        {
            if (!Runtime.Portable || managed || busy || page != "Settings") return;
            if (running) { Status("Close WET before updating."); return; }
            var button = Button("CheckUpdate");
            string tag = updateTag;
            updateTag = null;
            bool restart = false;
            string state = "UPDATE FAILED";
            busy = true;
            Window.IsEnabled = false;
            button.Content = tag == null ? "Checking for updates…" : "Installing " + tag;
            Status(tag == null ? "Checking for updates…" : "Checking installed files…");
            try
            {
                string reply = await Task.Run(() => RunUpdate(tag));
                if (tag != null)
                {
                    if (reply != "restart")
                        throw new InvalidDataException("The updater did not confirm the restart. Check again.");
                    state = "RESTARTING";
                    restart = true;
                }
                else if (reply.StartsWith("update|", StringComparison.Ordinal))
                {
                    string[] fields = reply.Substring(7).Split('|');
                    string offer = fields[0];
                    if (!Regex.IsMatch(offer, @"\A" + StableVersion + @"\z"))
                        throw new InvalidDataException("Invalid update version. Check again.");
                    updateTag = offer;
                    state = "INSTALL READY " + offer;
                    Status((fields.Length > 1 ? fields[1] + " " : "") + "Update available. Installing it will restart the launcher.");
                }
                else
                {
                    if (String.IsNullOrWhiteSpace(reply) || reply.StartsWith("PROGRESS ", StringComparison.Ordinal))
                        throw new InvalidDataException("No update information received. Try again.");
                    state = "CHECK READY";
                    Status(reply);
                }
            }
            catch (Exception error)
            {
                Status(error.GetBaseException().Message);
                LogUpdate(error.GetBaseException().Message);
            }
            finally
            {
                busy = false;
                Window.IsEnabled = true;
                button.Content = updateTag == null ? "Check for updates" : "Install " + updateTag + " and restart";
                if (!restart) button.Focus();
                LogUpdate(state);
            }
            if (restart) Window.Close();
        }
    }
}
