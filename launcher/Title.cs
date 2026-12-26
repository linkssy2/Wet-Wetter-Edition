using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;

namespace Wet
{
    sealed partial class Launcher
    {
        string titleStamp;
        bool loadingTitle, contrast;
        bool Native { get { return !contrast && Get<Image>("Sharp").Source != null; } }

        static BitmapSource Decode(string layer, int side)
        {
            using (var stream = new MemoryStream(Convert.FromBase64String(layer)))
            {
                BitmapSource image = BitmapFrame.Create(stream, BitmapCreateOptions.IgnoreColorProfile,
                                                        BitmapCacheOption.OnLoad);
                if (image.PixelWidth != side || image.PixelHeight != side)
                    throw new InvalidDataException("Unexpected WET menu texture size.");
                if (image.Format != PixelFormats.Pbgra32)
                    image = new FormatConvertedBitmap(image, PixelFormats.Pbgra32, null, 0);
                image.Freeze();
                return image;
            }
        }

        static BitmapSource TitleFrame(string layer)
        {
            // WET stores the rightmost 256 columns sideways under the first 1024.
            var atlas = Decode(layer, 1024);
            var pixels = new int[1280 * 720];
            var right = new int[720 * 256];
            atlas.CopyPixels(new Int32Rect(0, 0, 1024, 720), pixels, 1280 * 4, 0);
            atlas.CopyPixels(new Int32Rect(0, 768, 720, 256), right, 720 * 4, 0);
            for (int y = 0; y < 720; ++y)
                for (int x = 0; x < 256; ++x)
                    pixels[y * 1280 + 1279 - x] = right[x * 720 + y];
            var frame = BitmapSource.Create(1280, 720, 96, 96, PixelFormats.Pbgra32, null, pixels, 1280 * 4);
            frame.Freeze();
            return frame;
        }

        static BitmapSource[] ReadTitle(string[] paths)
        {
            string helper = Path.Combine(Runtime.Portable ? Runtime.Payload : Path.Combine(Runtime.Root, "launcher"),
                                         "title_art.py");
            string args = String.Join(" ", paths.Select(path => "\"" + path + (path.EndsWith("\\") ? "\\" : "") + "\""));
            var layers = Runtime.RunPython(helper, args, null, null).Split(' ');
            if (layers.Length != 11) return null;
            return layers.Select((s, i) => i < 2 ? TitleFrame(s) : Decode(s, 256)).ToArray();
        }

        static string SourcesForTitle(string selection, out string[] paths)
        {
            var candidates = new List<string>();
            var stamps = new List<string>();
            foreach (var path in new[] { Runtime.Disc }.Concat(Runtime.Sources(selection))
                         .Distinct(StringComparer.OrdinalIgnoreCase))
            {
                var files = Directory.Exists(path)
                    ? new[] { new FileInfo(Path.Combine(path, @"lu0\startmenu.lu")),
                              new FileInfo(Path.Combine(path, @"lu0\global.lu")) }
                    : new[] { new FileInfo(path) };
                if (files.Any(f => !f.Exists)) continue;
                candidates.Add(path);
                stamps.AddRange(files.Select(f => f.FullName + ":" + f.Length + ":" + f.LastWriteTimeUtc.Ticks));
            }
            paths = candidates.ToArray();
            return String.Join("|", stamps);
        }

        internal async Task RefreshTitle()
        {
            if (running || busy || loadingTitle || contrast) return;
            loadingTitle = true;
            BitmapSource[] layers = null;
            try
            {
                string[] paths;
                string stamp = SourcesForTitle(source, out paths);
                if (stamp == titleStamp) return;
                titleStamp = stamp;
                if (paths.Length > 0)
                {
                    layers = await Task.Run(() => ReadTitle(paths));
                    if (stamp != SourcesForTitle(source, out paths)) { titleStamp = null; return; }
                }
            }
            catch (Exception) { layers = null; } // Optional art must never block setup or repair.
            finally { loadingTitle = false; }
            Get<Image>("Sharp").Source = layers == null ? null : layers[0];
            Get<Image>("Soft").Source = layers == null ? null : layers[1];
            // PopupHolder uses staggered strips, with the upper seam farther right.
            var paper = Get<Canvas>("TornPaper");
            paper.Children.Clear();
            if (layers != null)
            {
                int[] offsets = { 557, 812, 1068, 514, 769, 1025, 515, 770, 1025 };
                for (int i = 0; i < offsets.Length; ++i)
                {
                    var tile = new Image { Source = layers[i + 2], Width = 256, Height = 258, Stretch = Stretch.Fill };
                    Canvas.SetLeft(tile, offsets[i]);
                    Canvas.SetTop(tile, i < 3 ? -1 : i < 6 ? 255 : 512);
                    paper.Children.Add(tile);
                }
            }
            TitleLayout();
        }

        void Hints()
        {
            Get<TextBlock>("Keys").Text = Window.ForceCursor ? "D-pad  Select     A  OK     B  Back" :
                (Native && page == "Home" ? "← →" : "↑ ↓") + "  Select    Enter  OK    Esc  Back";
        }

        void TitleLayout()
        {
            bool native = Native, home = native && page == "Home";
            Get<Canvas>("Poster").Visibility = contrast ? Visibility.Hidden :
                native ? Visibility.Collapsed : Visibility.Visible;
            Get<Grid>("TitleArt").Visibility = native ? Visibility.Visible : Visibility.Collapsed;
            Get<Grid>("PaperPanel").Visibility = native && !home ? Visibility.Visible : Visibility.Collapsed;
            Get<Grid>("TitleLabels").Visibility = home ? Visibility.Visible : Visibility.Collapsed;
            Get<Grid>("TitleFrames").Height = home ? 608 : 644;
            Hints();
            Get<StackPanel>("Brand").Visibility = home ? Visibility.Collapsed : Visibility.Visible;
            Get<StackPanel>("Footer").Visibility = home ? Visibility.Collapsed : Visibility.Visible;
            Get<StackPanel>("Side").Margin = new Thickness(native ? 644 : 49, 58, 0, 0);
            Get<StackPanel>("Footer").Margin = new Thickness(native ? 644 : 49, 506, 0, 0);
            var actions = Get<StackPanel>("Home");
            actions.Orientation = home ? Orientation.Horizontal : Orientation.Vertical;
            actions.Width = home ? Double.NaN : 333;
            actions.Margin = home ? new Thickness(28, 555, 0, 0) : new Thickness(53, 216, 0, 0);
            actions.RenderTransform = home ? new RotateTransform(-11) : Transform.Identity;
            var style = (Style)Window.Resources[home ? "TitleAction" : "Action"];
            foreach (Button action in actions.Children) action.Style = style;
            Motion();
        }

        static TimeSpan Frame(int number) { return TimeSpan.FromSeconds(number / 30.0); }

        void TitleMotion(bool animate)
        {
            // StartScreen_mc, sprites 84 and 88. The focus and gate weave run independently at 30 Hz.
            var soft = Get<Image>("Soft");
            soft.Opacity = page == "Home" ? 0 : .80;
            var gate = (TranslateTransform)Get<Grid>("TitleFrames").RenderTransform;
            if (!animate || page != "Home")
            {
                soft.BeginAnimation(UIElement.OpacityProperty, null);
                gate.BeginAnimation(TranslateTransform.YProperty, null);
                return;
            }
            var focus = new DoubleAnimationUsingKeyFrames { Duration = Frame(201), RepeatBehavior = RepeatBehavior.Forever };
            foreach (int frame in new[] { 0, 12, 19, 111, 116, 122, 201 })
                focus.KeyFrames.Add(new LinearDoubleKeyFrame(frame == 12 ? 1 : frame == 116 ? 141.0 / 256 : 0, Frame(frame)));
            var shift = new DoubleAnimationUsingKeyFrames { Duration = Frame(40), RepeatBehavior = RepeatBehavior.Forever };
            foreach (int frame in new[] { 7, 19, 22, 32 })
            {
                shift.KeyFrames.Add(new DiscreteDoubleKeyFrame(-1, Frame(frame)));
                shift.KeyFrames.Add(new DiscreteDoubleKeyFrame(0, Frame(frame + 1)));
            }
            soft.BeginAnimation(UIElement.OpacityProperty, focus);
            gate.BeginAnimation(TranslateTransform.YProperty, shift);
        }
    }
}
