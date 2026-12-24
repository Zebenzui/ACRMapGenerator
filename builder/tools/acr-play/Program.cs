using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using AcrPlay;
using AcrRef;

// acr-play session: the five game assets that start one session straight at its service park (docs/play-session.md).
// Exit codes: 0 done; 1 an error; and with the game's assets not the ones this was checked with, nothing written: 4 it
// cannot be done with them, 5 every edit still fits, so it may be tried (--try).
// The version printed stands for the five assets together: one tried and found good is let through with --accept.
// acr-play names <name> ...: each as the game keeps it, its text and its number (tests/test_play.py).
if (args.Length > 1 && args[0] == "names")
{
    foreach (var (text, number) in args.Skip(1).Select(StateMachine.Split)) Console.WriteLine($"{text} {number}");
    return 0;
}
if (args.Length == 0 || args[0] != "session")
{
    Console.Error.WriteLine("usage: acr-play session --legacy <retoc to-legacy root> --out <root> --track <DT_TracksVariants row> --car <DT_Cars row>\n" +
                            "                        --weather <EWeatherType, 0-10> --hour <0-24> [--wetness <0-1>] [--snow <0-1>] [--accept <version,...>] [--try 1]");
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

    // The edits rely on what each state machine does, not only on its layout, so without being asked only the assets they
    // were tested on are changed.
    var packages = new Dictionary<string, LegacyPackage>();
    var changed = new List<string>();
    var all = new StringBuilder();
    bool known = false;   // whether these are the assets it was checked with: then what goes wrong is an error of ours
    try
    {
        foreach (var (asset, checkedWith) in Session.Assets)
        {
            var got = Session.Fingerprint(asset, legacy, packages[asset] = new LegacyPackage(Path.Combine(legacy, asset + ".uasset")));
            all.Append(got);
            if (checkedWith.Contains(got)) continue;
            Console.WriteLine($"{asset}: not a version this was checked with ({got})");
            changed.Add(asset);
        }
        known = changed.Count == 0;
        s.Apply(packages);
    }
    catch (Exception e) when (!known && e is not UnauthorizedAccessException)
    {
        Console.WriteLine($"the session does not fit this version of the game: {e.Message}");
        return 4;
    }
    var version = Convert.ToHexStringLower(SHA256.HashData(Encoding.ASCII.GetBytes(all.ToString())));
    Console.WriteLine($"version: {version}");
    if (changed.Contains(Session.Login)) return 4;
    if (changed.Count > 0 && !opt.ContainsKey("--try") && !opt.GetValueOrDefault("--accept", "").Split(',').Contains(version)) return 5;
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
