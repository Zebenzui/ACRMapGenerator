using System.Globalization;
using System.Security.Cryptography;
using AcrPlay;
using AcrRef;

// acr-play session: the five game assets that start one session straight at its service park (docs/play-session.md).
// Exit codes: 0 done; 1 an error; 4 the game's assets are not the ones this was checked with (nothing is written).
if (args.Length == 0 || args[0] != "session")
{
    Console.Error.WriteLine("usage: acr-play session --legacy <retoc to-legacy root> --out <root> --track <DT_TracksVariants row> --car <DT_Cars row>\n" +
                            "                        --weather <EWeatherType, 0-10> --hour <0-24> [--wetness <0-1>] [--snow <0-1>]");
    return 1;
}
var opt = new Dictionary<string, string>();
for (int i = 1; i + 1 < args.Length; i += 2) opt[args[i]] = args[i + 1];
string Need(string k) => opt.TryGetValue(k, out var v) && v.Length > 0 ? v : throw new ArgumentException($"{k} is missing");
float Number(string k, float min, float max, float? without = null)
{
    if (without is { } w && !opt.ContainsKey(k)) return w;
    var v = float.Parse(Need(k), NumberStyles.Float, CultureInfo.InvariantCulture);
    return v >= min && v <= max ? v : throw new ArgumentException($"{k} {v}: from {min} to {max}");
}
try
{
    string legacy = Need("--legacy"), dst = Need("--out");
    var s = new Session(Need("--track"), Need("--car"), (byte)Number("--weather", 0, 10), Number("--hour", 0, 24),
                        Number("--wetness", 0, 1, 0), Number("--snow", 0, 1, 0));

    // The edits rely on what each state machine does, not only on its layout, so only the assets they were tested on are
    // changed. The .uexp alone: it is the game's own data as cooked, the .uasset's header is written by retoc.
    foreach (var (asset, known) in Session.Assets)
    {
        var got = Convert.ToHexStringLower(SHA256.HashData(File.ReadAllBytes(Path.Combine(legacy, asset + ".uexp"))));
        if (known.Contains(got)) continue;
        Console.WriteLine($"{asset}: not a version this was checked with ({got})");
        return 4;
    }
    var packages = Session.Assets.Keys.ToDictionary(a => a, a => new LegacyPackage(Path.Combine(legacy, a + ".uasset")));
    s.Apply(packages);
    foreach (var (asset, p) in packages)
    {
        var f = Path.Combine(dst, asset + ".uasset");
        Directory.CreateDirectory(Path.GetDirectoryName(f)!);
        p.SaveTo(f);
    }
    Console.WriteLine($"session: {s}");
    return 0;
}
catch (Exception e)
{
    Console.Error.WriteLine($"FAIL {e.Message}");
    return 1;
}
