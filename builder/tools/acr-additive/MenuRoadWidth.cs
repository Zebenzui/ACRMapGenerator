using System.Buffers.Binary;
using Newtonsoft.Json.Linq;

namespace AcrAdditive;

/// fork extension (#418): the menu's "Road Width" of a stage that is its own, not its clone template's (Hafren South 4.5 m).
/// DT_TracksVariants.AverageRoadWidness, a float in metres, from the spec's Variants[].RoadWidth (gen-ir-spec.ps1 takes
/// the Stage IR's difficulty.width_m, the median width of the timed gates, to 0.1 m as the game shows it). The game's own
/// values are set by hand per location (Alsace 4.3, Wales 4.5, Monte Carlo 5.5 and 7.1, Greece 6 and 8, Sweden 5.5 and
/// 6.5, Livigno's test track 18); a measured value is often below them. The encoding is checked first by a round trip of
/// the template's own value: when it does not come back byte for byte the template's value stays, with a message.
internal static class MenuRoadWidth
{
    /// A width the registry writes: a road, not a car park (the game's widest is Livigno's 18).
    public static bool Valid(float w) => float.IsFinite(w) && w > 0 && w <= 50;

    /// A float property as the unversioned row stores it.
    public static byte[] Width(float w) => BitConverter.GetBytes(w);

    /// Is AverageRoadWidness a float, and does Width give back each template's own value byte for byte?
    public static bool SelfCheck(IEnumerable<string> templates, DbTable vars, Schema schema, int idx)
    {
        if (schema.Property("DBTrackVariant", idx).Type != "FloatProperty")
        {
            Console.WriteLine("menu road width: AverageRoadWidness is not a float in the mappings; road widths kept as the templates'");
            return false;
        }
        foreach (var row in templates.Distinct())
        {
            bool ok;
            try
            {
                var v = vars[row].Values.FirstOrDefault(x => x.Index == idx);
                ok = v is { Zero: false } && v.Bytes.Length == 4 && Valid(BinaryPrimitives.ReadSingleLittleEndian(v.Bytes))
                     && Width(BinaryPrimitives.ReadSingleLittleEndian(v.Bytes)).AsSpan().SequenceEqual(v.Bytes);
            }
            catch (Exception) { ok = false; }
            if (!ok) { Console.WriteLine($"menu road width: the encoding does not match the game's own ({row}); road widths kept as the templates'"); return false; }
        }
        return true;
    }

    /// The registry's part (Registry.Run, after the rows are added): each variant with a RoadWidth gets it.
    public static void Apply(IEnumerable<StageSpec> specs, Dictionary<string, DbTable> t, Schema schema)
    {
        var with = specs.SelectMany(s => s.Variants.Where(v => v.RoadWidth is not null)).ToList();
        foreach (var v in with.Where(v => !Valid(v.RoadWidth!.Value)))
            Console.WriteLine($"  menu {v.Row}: road width {v.RoadWidth} m is not 0-50; the template's kept");
        with = with.Where(v => Valid(v.RoadWidth!.Value)).ToList();
        if (with.Count == 0) return;
        var vars = t["TracksVariants"];
        int idx;
        try { idx = schema.IndexOf("DBTrackVariant", "AverageRoadWidness"); }
        catch (KeyNotFoundException) { Console.WriteLine("menu road width: no AverageRoadWidness in the mappings; road widths kept as the templates'"); return; }
        if (!SelfCheck(with.Select(v => v.Template), vars, schema, idx)) return;
        foreach (var v in with)
        {
            vars[v.Row].Set(idx, Width(v.RoadWidth!.Value));
            Console.WriteLine($"  menu {v.Row}: road width {v.RoadWidth:0.0} m");
        }
    }

    /// verify: a variant with a RoadWidth has it, or the template's when the registry left it (said on the line).
    public static void Check(StageSpec s, Dictionary<string, string> variants, Dictionary<string, string> vanVariants, Action<bool, string> C)
    {
        foreach (var v in s.Variants.Where(v => v.RoadWidth is not null))
        {
            static float? Of(string? json) => json is null ? null : (float?)JObject.Parse(json)["AverageRoadWidness"];
            var got = Of(variants.GetValueOrDefault(v.Row));
            bool own = Valid(v.RoadWidth!.Value) && got == v.RoadWidth, asTemplate = !own && got is not null && got == Of(vanVariants.GetValueOrDefault(v.Template));
            C(own || asTemplate, $"  {v.Row}: road width {got} m (want {v.RoadWidth})" + (asTemplate ? " (the template's: left by the registry, see its message)" : ""));
        }
    }
}
