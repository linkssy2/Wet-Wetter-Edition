using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;

namespace Wet
{
    sealed partial class Launcher
    {
        readonly Dictionary<string, Brush> original = new Dictionary<string, Brush>();
        readonly TranslateTransform flight = new TranslateTransform();
        readonly TranslateTransform dust = new TranslateTransform();
        Cursor dagger;

        void DrawPoster()
        {
            var rng = new Random(360);
            var paper = (Brush)Window.Resources["Paper"];
            var ink = (Brush)Window.Resources["Ink"];
            var red = new SolidColorBrush(Color.FromRgb(206, 38, 28));
            foreach (string name in new[] { "Paper", "Ink", "Muted", "Active", "Selected" })
                original[name] = (Brush)Window.Resources[name];
            try
            {
                dagger = Art("wet.cur", "Wet.Cursor", stream => new Cursor(stream));
            }
            catch (Exception) { dagger = null; } // System pointer on unsupported cursor formats.
            Layer("Spray", c => {
                for (int i = 0; i < 410; i++)
                {
                    double theta = rng.NextDouble() * 2 * Math.PI;
                    double range = 224 + rng.NextDouble() * 70;
                    double size = .6 + Math.Pow(rng.NextDouble(), 4) * (302 - range) / 5;
                    c.DrawEllipse(i % 14 == 0 ? ink : red, null,
                        new Point(785 + Math.Cos(theta) * range, 289 + Math.Sin(theta) * range), size, size);
                }
            });
            Layer("Towers", c => {
                for (int x = 414; x < 1080; x += rng.Next(14, 27))
                {
                    int y = rng.Next(432, 511) - Math.Max(0, x - 956) / 2;
                    if (x > 765 && x < 975) y += 57;
                    c.DrawRectangle(ink, null, new Rect(x, y, 34, 640 - y));
                    c.DrawRectangle(ink, null, new Rect(x + 5, y - 6, 8, 8));
                    if (x % 3 == 0) c.DrawRectangle(ink, null, new Rect(x + 8, y - 40, 2, 40));
                    for (int j = 0; j < 15; j++)
                        if (rng.Next(3) == 0) c.DrawRectangle(red, null, new Rect(x + 3 + 6 * (j % 3), y + 7 + 8 * (j / 3), 3, 4));
                }
            });
            Layer("Distress", c => {
                for (int i = 0; i < 1200; i++)
                {
                    int x = rng.Next(-25, 463), y = rng.Next(0, 207);
                    if (x + .5 * y > 479) continue;
                    double r = Math.Pow(rng.NextDouble(), 4) * 2.2 + .3;
                    c.DrawEllipse(i % 9 == 0 ? red : ink, null, new Point(x,y), r * (i % 19 == 0 ? 7 : 1), r);
                }
            });
            Layer("Dust", c => {
                c.PushOpacity(.30);
                for (int i = 0; i < 2100; i++)
                {
                    int x = rng.Next(522, 1140), y = rng.Next(-75, 704);
                    c.DrawRectangle(i % 2 == 0 ? ink : paper, null,
                        new Rect(x, y, .5 + rng.NextDouble(), i % 140 == 0 ? 130 : rng.Next(1, 5)));
                }
                c.Pop();
            });
            Layer("Reel", c => {
                for (int x = 9; x < 1080; x += 27)
                    c.DrawRoundedRectangle(paper, null, new Rect(x, 623, 13, 9), 1.5, 1.5);
            });
            Get<Canvas>("Flight").RenderTransform = flight;
            Get<Canvas>("Dust").RenderTransform = dust;
        }

        void Layer(string name, Action<DrawingContext> draw)
        {
            var group = new DrawingGroup();
            using (var dc = group.Open()) draw(dc);
            group.Freeze();
            var canvas = Get<Canvas>(name);
            var image = new Image { Source = new DrawingImage(group), Stretch = Stretch.None };
            Canvas.SetLeft(image, group.Bounds.Left);
            Canvas.SetTop(image, group.Bounds.Top);
            canvas.Children.Add(image);
        }

        void SystemChanged(object sender, PropertyChangedEventArgs args)
        {
            if (args.PropertyName == "HighContrast") ApplyContrast(SystemParameters.HighContrast);
            if (args.PropertyName == "ClientAreaAnimation") Motion();
        }

        internal void ApplyContrast(bool contrast)
        {
            mouseCursor = contrast ? null : dagger;
            if (!Window.ForceCursor) Window.Cursor = mouseCursor;
            this.contrast = contrast;
            if (contrast)
            {
                Window.Resources["Ink"] = SystemColors.WindowBrush;
                Window.Resources["Paper"] = Window.Resources["Muted"] = SystemColors.WindowTextBrush;
                Window.Resources["Active"] = SystemColors.HighlightBrush;
                Window.Resources["Selected"] = SystemColors.HighlightTextBrush;
            }
            else foreach (var item in original) Window.Resources[item.Key] = item.Value;
            Window.Foreground = (Brush)Window.Resources["Paper"];
            TitleLayout();
        }

        void Motion()
        {
            bool animate = Window.IsActive && Window.WindowState != WindowState.Minimized && !running &&
                !On("Reduce") && SystemParameters.ClientAreaAnimation && !contrast;
            TitleMotion(animate && Native);
            animate = animate && !Native;
            flight.BeginAnimation(TranslateTransform.XProperty, animate ? new DoubleAnimation(-88, 91, TimeSpan.FromSeconds(10)) {
                RepeatBehavior = RepeatBehavior.Forever, AutoReverse = true, EasingFunction = new SineEase()
            } : null);
            flight.BeginAnimation(TranslateTransform.YProperty, animate ? new DoubleAnimation(-6, 11, TimeSpan.FromSeconds(3)) {
                RepeatBehavior = RepeatBehavior.Forever, AutoReverse = true, EasingFunction = new SineEase()
            } : null);
            dust.BeginAnimation(TranslateTransform.YProperty, animate ? new DoubleAnimation(0, -55, TimeSpan.FromSeconds(3)) {
                RepeatBehavior = RepeatBehavior.Forever
            } : null);
        }
    }
}
