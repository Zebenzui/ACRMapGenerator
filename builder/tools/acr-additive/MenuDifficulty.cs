using System.Buffers.Binary;
using Newtonsoft.Json.Linq;

namespace AcrAdditive;

/// fork extension (#415): the menu's difficulty of a stage that is its own, not its clone template's.
///   - each variant with a DifficultyLevel (the spec's Variants[].DifficultyLevel, 1-10: gen-ir-spec.ps1 takes it from
///     the Stage IR's difficulty.level) gets it in DT_TracksVariants.DifficultyLevel (int32); without one, Hafren's 7;
///   - each new location (a spec with Location.Template) gets DifficultyLevelData {Value, Range}: the mean of its
///     variants' levels rounded half up, in the TracksDifficultiesRanges band that holds it (Easy 1-3, Medium 4-7,
///     Hard 8-10). This rule gives all six of the game's locations. A location none of whose stages has a level keeps
///     its template's. A game location our stages join is not touched (verify allows only its Tracks to change).
/// The encoding is checked first by a round trip of the templates' own values: when they do not come back byte for byte
/// the template's values stay, with a message.
internal static class MenuDifficulty
{
    /// DT_TracksDifficultiesRanges (the registry does not load it: its rows as the game has them, checked by verify).
    public static readonly (string row, int min, int max)[] Bands = [("Easy", 1, 3), ("Medium", 4, 7), ("Hard", 8, 10)];

    public static bool Valid(int level) => level >= 1 && level <= 10;

    public static string Band(int level) => Bands.First(b => b.min <= level && level <= b.max).row;

    /// The mean rounded half up (2.5 -> 3, 5.5 -> 6), as the game's locations are.
    public static int LocationLevel(IEnumerable<int> levels) => (int)Math.Floor(levels.Average() + 0.5);

    /// An int32 property as the unversioned row stores it.
    public static byte[] Level(int level) => BitConverter.GetBytes(level);

    /// DifficultyLevelData {Value int32, Range FDBReference} as an unversioned struct.
    public static byte[] Data(DbTable locs, int value, string range)
    {
        using var ms = new MemoryStream();
        using var w = new BinaryWriter(ms);
        AcrRef.Unv.WriteHeader(w, [new(0, value == 0), new(1, false)]);
        if (value != 0) w.Write(value);
        w.Write(locs.DbRef("TracksDifficultiesRanges", range));
        return ms.ToArray();
    }

    /// The (value, range row) of a DifficultyLevelData value.
    public static (int value, string range) ReadData(DbTable locs, byte[] b)
    {
        int p = 0, value = 0;
        string range = "None";
        foreach (var slot in AcrRef.Unv.ReadHeader(b, ref p))
        {
            if (slot.Zero) continue;
            if (slot.Index == 0) { value = BinaryPrimitives.ReadInt32LittleEndian(b.AsSpan(p)); p += 4; }
            else if (slot.Index == 1) range = locs.ReadDbRef(b, ref p).row;
            else throw new InvalidDataException($"DifficultyLevelData has no field {slot.Index}");
        }
        if (p != b.Length) throw new InvalidDataException("DifficultyLevelData has trailing bytes");
        return (value, range);
    }

    /// Do Level and Data give back the templates' own values byte for byte, with plausible levels and bands?
    public static bool SelfCheck(IEnumerable<string> variantRows, IEnumerable<string> locationRows, DbTable vars, int vIdx, DbTable locs, int lIdx)
    {
        foreach (var row in variantRows.Distinct())
        {
            bool ok;
            try
            {
                var v = vars[row].Values.FirstOrDefault(x => x.Index == vIdx);
                ok = v is { Zero: false } && v.Bytes.Length == 4 && Valid(BinaryPrimitives.ReadInt32LittleEndian(v.Bytes))
                     && Level(BinaryPrimitives.ReadInt32LittleEndian(v.Bytes)).AsSpan().SequenceEqual(v.Bytes);
            }
            catch (Exception) { ok = false; }
            if (!ok) { Console.WriteLine($"menu difficulty: the encoding does not match the game's own ({row}); difficulties kept as the templates'"); return false; }
        }
        foreach (var row in locationRows.Distinct())
        {
            bool ok;
            try
            {
                var v = locs[row].Values.FirstOrDefault(x => x.Index == lIdx);
                ok = v is { Zero: false } && ReadData(locs, v.Bytes) is var (value, range) && Valid(value) && range == Band(value)
                     && Data(locs, value, range).AsSpan().SequenceEqual(v.Bytes);
            }
            catch (Exception) { ok = false; }
            if (!ok) { Console.WriteLine($"menu difficulty: the encoding does not match the game's own ({row}); difficulties kept as the templates'"); return false; }
        }
        return true;
    }

    /// The registry's part (Registry.Run, after the rows are added).
    public static void Apply(IEnumerable<StageSpec> specs, Dictionary<string, DbTable> t, Schema schema)
    {
        var all = specs.ToList();
        var with = all.SelectMany(s => s.Variants.Where(v => v.DifficultyLevel is not null).Select(v => (s, v))).ToList();
        foreach (var (_, v) in with.Where(x => !Valid(x.v.DifficultyLevel!.Value)))
            Console.WriteLine($"  menu {v.Row}: difficulty {v.DifficultyLevel} is not 1-10; the template's kept");
        with = with.Where(x => Valid(x.v.DifficultyLevel!.Value)).ToList();
        if (with.Count == 0) return;
        var vars = t["TracksVariants"]; var locs = t["TracksLocations"];
        int vIdx, lIdx;
        try { vIdx = schema.IndexOf("DBTrackVariant", "DifficultyLevel"); lIdx = schema.IndexOf("DBTrackLocation", "DifficultyLevelData"); }
        catch (KeyNotFoundException) { Console.WriteLine("menu difficulty: no DifficultyLevel in the mappings; difficulties kept as the templates'"); return; }
        var newLocations = all.Where(s => s.Location.Template is not null).GroupBy(s => s.Location.Row).ToList();
        if (!SelfCheck(with.Select(x => x.v.Template), newLocations.Select(g => g.First().Location.Template!), vars, vIdx, locs, lIdx)) return;
        foreach (var (_, v) in with)
        {
            vars[v.Row].Set(vIdx, Level(v.DifficultyLevel!.Value));
            Console.WriteLine($"  menu {v.Row}: difficulty {v.DifficultyLevel}");
        }
        foreach (var g in newLocations)
        {
            var levels = StageLevels(all, g.Key);
            if (levels.Count == 0) continue;   // none of its stages has one: the template's
            int value = LocationLevel(levels);
            locs[g.Key].Set(lIdx, Data(locs, value, Band(value)));
            Console.WriteLine($"  menu location {g.Key}: difficulty {value} {Band(value)} (mean of {string.Join(", ", levels)})");
        }
    }

    /// A location's stages' levels, one per stage: its first row with one (the full stage; its variants' rows are not
    /// counted, so a stage with many variants weighs as much as one without).
    static List<int> StageLevels(IEnumerable<StageSpec> specs, string location) =>
        [.. specs.Where(s => s.Location.Row == location)
            .Select(s => s.Variants.Select(v => v.DifficultyLevel).FirstOrDefault(d => d is { } x && Valid(x)))
            .OfType<int>()];

    /// verify: a variant with a DifficultyLevel has it, or the template's when the registry left it (said on the line);
    /// a new location has the mean of its stages' levels in its band, or its template's.
    public static void Check(StageSpec s, Dictionary<string, string> variants, Dictionary<string, string> vanVariants, Action<bool, string> C)
    {
        foreach (var v in s.Variants.Where(v => v.DifficultyLevel is not null))
        {
            static int? Of(string? json) => json is null ? null : (int?)JObject.Parse(json)["DifficultyLevel"];
            var got = Of(variants.GetValueOrDefault(v.Row));
            bool own = got == v.DifficultyLevel, asTemplate = !own && got is not null && got == Of(vanVariants.GetValueOrDefault(v.Template));
            C(own || asTemplate, $"  {v.Row}: difficulty {got} (want {v.DifficultyLevel})" + (asTemplate ? " (the template's: left by the registry, see its message)" : ""));
        }
    }

    /// verify: a new location's DifficultyLevelData (specs: every spec of the registry; ranges: DT_TracksDifficultiesRanges' rows).
    public static void CheckLocation(StageSpec.LocationSpec l, IEnumerable<StageSpec> specs, JObject loc, JObject? template, Dictionary<string, string> ranges, Action<bool, string> C)
    {
        foreach (var (row, min, max) in Bands)
            C(ranges.TryGetValue(row, out var r) && (int?)JObject.Parse(r)["Min"] == min && (int?)JObject.Parse(r)["Max"] == max,
              $"  difficulty band {row}: {min}-{max} as the game's DT_TracksDifficultiesRanges");
        var levels = StageLevels(specs, l.Row);
        var d = loc["DifficultyLevelData"];
        int? value = (int?)d?["Value"];
        var range = (string?)d?["Range"]?["Row"];
        bool asTemplate = template is not null && JToken.DeepEquals(d, template["DifficultyLevelData"]);
        if (levels.Count == 0) { C(asTemplate, $"  location {l.Row}: difficulty {value} {range}, the template's (no stage has one)"); return; }
        int want = LocationLevel(levels);
        bool own = value == want && range == Band(want);
        C(own || asTemplate, $"  location {l.Row}: difficulty {value} {range} (want {want} {Band(want)}, mean of {string.Join(", ", levels)})" +
          (asTemplate && !own ? " (the template's: left by the registry, see its message)" : ""));
    }
}
