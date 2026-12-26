using System;
using System.Windows;

namespace Wet
{
    static class PlayShortcut
    {
        [STAThread]
        internal static int Main(string[] args)
        {
            try
            {
                if (args.Length != 0)
                {
                    if (args[0] == "prepare" && (args.Length == 1 ||
                        (args.Length == 2 && args[1].StartsWith("--game=") && args[1].Length > 7)))
                    {
                        string source = args.Length == 2 ? args[1].Substring(7) : null;
                        return Runtime.Exclusive(delegate {
                            Runtime.RunHelper("prepare", source, null, Console.WriteLine);
                            Runtime.RunHelper("ready", null, null, Console.WriteLine);
                            return 0;
                        });
                    }
                    if (args.Length != 1 || args[0] != "launch")
                        throw new ArgumentException("Use prepare [--game=<ISO or folder>] or launch.");
                }
                using (var process = Runtime.Play(false))
                {
                    process.WaitForExit();
                    return process.ExitCode;
                }
            }
            catch (Exception error)
            {
                if (args.Length > 0) Console.Error.WriteLine(error.GetBaseException().Message);
                else MessageBox.Show(error.Message, "Play WET", MessageBoxButton.OK, MessageBoxImage.Warning);
                return 1;
            }
        }
    }
}
