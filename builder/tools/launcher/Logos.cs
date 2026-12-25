using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Runtime.InteropServices;
using System.Text.Json.Nodes;

namespace AcrExtraStages;

/// scripts/menu-location-logos.ps1: the rally-plate logo (485x218 PNG) of every new location with Location.GenLogo,
/// read by `acr-additive menu-locations --logo-dir`. The round banner of the location's LogoStyle
/// (assets/rally-plate/banner-round-<style>.png, 800x352, default charcoal-gold) with
/// "RALLY" and the location name in white Barlow Bold (SIL OFL 1.1, assets/rally-plate/OFL.txt) over a soft shadow,
/// scaled into the logo.
/// The assets are embedded in the exe (AcrExtraStages.csproj).
internal static class Logos
{
    // the round banner's text, in its own pixels (docs/menu-images.md)
    const float RallyPx = 56, RallyBaseline = 120, NamePx = 120, NameBaseline = 241, NameMaxWidth = 667, CentreX = 400;
    const float WarnScale = 0.8f;
    const string DefaultStyle = "charcoal-gold";

    public static void Write(IEnumerable<string> specFiles, string outDir, TextWriter log)
    {
        Directory.CreateDirectory(outDir);
        var done = new HashSet<string>();
        foreach (var f in specFiles)
        {
            var loc = JsonNode.Parse(File.ReadAllText(f))?["Location"];
            if (loc?["GenLogo"]?.GetValue<bool>() != true) continue;
            var row = loc["Row"]!.ToString();
            if (!done.Add(row)) continue;
            var png = Path.Combine(outDir, row + ".png");
            var style = loc["LogoStyle"]?.ToString() ?? DefaultStyle;
            if (!HasAsset($"banner-round-{style}.png"))
            {
                log.WriteLine($"WARN {row}: no logo style '{style}' (assets/rally-plate/banner-round-{style}.png); using {DefaultStyle}");
                style = DefaultStyle;
            }
            var scale = Draw(loc["Name"]!.ToString().ToUpperInvariant(), style, png);
            log.WriteLine($"logo {row} -> {png}");
            if (scale < WarnScale)
                log.WriteLine($"WARN {row}: the location name is squeezed to {scale:P0} of its width to fit the logo; " +
                              "a shorter name or an own logo.png reads better");
        }
    }

    static bool HasAsset(string name) => typeof(Logos).Assembly.GetManifestResourceInfo("rally-plate/" + name) is not null;

    static Stream Asset(string name) =>
        typeof(Logos).Assembly.GetManifestResourceStream("rally-plate/" + name)
        ?? throw new FileNotFoundException("embedded asset missing: rally-plate/" + name);

    static PrivateFontCollection? _fonts;

    /// Barlow Bold (Barlow-Bold.ttf loads as the family "Barlow", style Bold).
    static FontFamily Barlow()
    {
        if (_fonts is null)
        {
            _fonts = new PrivateFontCollection();
            foreach (var file in new[] { "Barlow-Bold.ttf" })
            {
                using var s = Asset(file);
                using var ms = new MemoryStream();
                s.CopyTo(ms);
                var bytes = ms.ToArray();
                // GDI+ reads the font from this memory for as long as the collection lives: never freed
                var p = Marshal.AllocCoTaskMem(bytes.Length);
                Marshal.Copy(bytes, 0, p, bytes.Length);
                _fonts.AddMemoryFont(p, bytes.Length);
            }
        }
        return _fonts.Families.FirstOrDefault(x => x.Name == "Barlow" && x.IsStyleAvailable(FontStyle.Bold))
            ?? throw new InvalidOperationException("font Barlow Bold not found in the embedded Barlow-Bold.ttf");
    }

    /// `text` as a path centred on x with its baseline at `baseline`; wider than maxWidth, it is squeezed horizontally
    /// (the size stays). Returns the horizontal scale.
    static float Text(GraphicsPath path, string text, float px, float x, float baseline, float maxWidth)
    {
        var fam = Barlow();
        using var p = new GraphicsPath();
        var ascent = px * fam.GetCellAscent(FontStyle.Bold) / fam.GetEmHeight(FontStyle.Bold);
        p.AddString(text, fam, (int)FontStyle.Bold, px, new PointF(0, baseline - ascent), StringFormat.GenericTypographic);
        var b = p.GetBounds();
        var scale = b.Width > maxWidth ? maxWidth / b.Width : 1f;
        using var m = new Matrix(scale, 0, 0, 1, x - scale * (b.X + b.Width / 2), 0);
        p.Transform(m);
        path.AddPath(p, false);
        return scale;
    }

    /// The text's soft shadow: the path in black 50%, 4 px down, blurred by scaling to a quarter and back.
    static void Shadow(Graphics g, GraphicsPath text, int w, int h)
    {
        using var sharp = new Bitmap(w, h, PixelFormat.Format32bppArgb);
        using (var sg = Graphics.FromImage(sharp))
        {
            sg.SmoothingMode = SmoothingMode.AntiAlias;
            sg.TranslateTransform(0, 4);
            using var b = new SolidBrush(Color.FromArgb(128, 0, 0, 0));
            sg.FillPath(b, text);
        }
        using var small = new Bitmap(w / 4, h / 4, PixelFormat.Format32bppArgb);
        using var wrap = new ImageAttributes();
        wrap.SetWrapMode(WrapMode.TileFlipXY);
        using (var sg = Graphics.FromImage(small))
        {
            sg.InterpolationMode = InterpolationMode.HighQualityBicubic;
            sg.PixelOffsetMode = PixelOffsetMode.HighQuality;
            sg.DrawImage(sharp, new Rectangle(0, 0, small.Width, small.Height), 0, 0, w, h, GraphicsUnit.Pixel, wrap);
        }
        var im = g.InterpolationMode; var po = g.PixelOffsetMode;
        g.InterpolationMode = InterpolationMode.HighQualityBicubic;
        g.PixelOffsetMode = PixelOffsetMode.HighQuality;
        g.DrawImage(small, new Rectangle(0, 0, w, h), 0, 0, small.Width, small.Height, GraphicsUnit.Pixel, wrap);
        g.InterpolationMode = im; g.PixelOffsetMode = po;
    }

    static float Draw(string name, string style, string png)
    {
        float scale;
        using var banner = new Bitmap(Asset($"banner-round-{style}.png"));
        using (var g = Graphics.FromImage(banner))
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            using var text = new GraphicsPath();
            Text(text, "RALLY", RallyPx, CentreX, RallyBaseline, float.MaxValue);
            scale = Text(text, name, NamePx, CentreX, NameBaseline, NameMaxWidth);
            Shadow(g, text, banner.Width, banner.Height);
            g.FillPath(Brushes.White, text);
        }
        // the 800x352 banner scaled to the logo's width (485x213), centred in its height
        using var bmp = new Bitmap(485, 218, PixelFormat.Format32bppArgb);
        using (var g = Graphics.FromImage(bmp))
        {
            g.Clear(Color.Transparent);
            g.InterpolationMode = InterpolationMode.HighQualityBicubic;
            g.PixelOffsetMode = PixelOffsetMode.HighQuality;
            g.CompositingQuality = CompositingQuality.HighQuality;
            var h = 352f * 485 / 800;
            using var wrap = new ImageAttributes();
            wrap.SetWrapMode(WrapMode.TileFlipXY); // no dark fringe at the edges
            g.DrawImage(banner, new Rectangle(0, (int)MathF.Round((218 - h) / 2), 485, (int)MathF.Round(h)),
                0, 0, banner.Width, banner.Height, GraphicsUnit.Pixel, wrap);
        }
        bmp.Save(png, ImageFormat.Png);
        return scale;
    }
}
