using System.Numerics;
using System.Text.Json.Nodes;
using CUE4Parse.MappingsProvider;
using static AcrRef.Splines;

namespace AcrRef;

/// fork extension (IR stages): a template with `acr_strip` and `acr_tape` {poles, ties, class, material, tension}
/// (ACRMapGenerator's red and white tape, its barbed wire): the game's own tape, which waves and breaks when a car runs
/// into it, instead of a band drawn still.
///
/// The game's stages (Hafren South has 636) stretch one BC_NarrowTapeActor_C between two poles, TapePoleActor actors:
/// its TapeComponent is attached to the first pole's mesh and, by AttachEndToActor, to the second's, so both ends go
/// with the poles when they fall. The length at rest is the distance times 1.2 - 0.4 tension (the blueprint's
/// Min/MaxTapeTensionLengthPercentage). Here the knock_over instances a tape names as its poles become TapePoleActor
/// instead of BC_PhysicsActor_C, and each two neighbours get a tape, with the exports, properties and native data of
/// Hafren's (cell BV7Q2G4FSCIY1Q41JK32W2AKJ). The level's BC_TapesManager_C is the host's.
///
/// `class` names another of the game's tapes: BC_LargeTapeActorBarbedWireFence_C, Munster's barbed wire on branches
/// (695 in its cells, e.g. 2PIRBG16TEXORG8V8UO8AO4SM). Its height, rows, tension and material are the blueprint's; each
/// TapeComponent has only its two ties, its end pole and its length (0.96 times the distance: tension 0.6), with the
/// exports and data of Munster's. The narrow class is in the usmap, the barbed one is not, so its
/// actor's slots are its native class's, TapeActor's (Munster's: TapeComponent 0, RootComponent 63).
///
/// BC_LargeTapeActor_C, the parent of the barbed wire, is the game's safety netting (2820 lengths in ten stages, most of
/// them orange, its own material): written as the barbed wire, with its InitialParticlesPositions too, as every one of
/// the game's has (three rows of 11 points, 40 cm apart, from the tie down).
///
/// A tape whose poles are not all actors (no placing by reference, a pole outside the physics bounds) is drawn as the
/// strip it also is (VisualObjects.Strips.cs).
internal sealed partial class GameMeshInstances
{
    const string PoleClass = "TapePoleActor", PoleActor = "AcrMgTapePole";
    const int TapePoints = 11;   // as Hafren's
    const double Slack = 1.2, Taut = 0.8;   // the blueprint's length over distance at tension 0 and 1

    /// A tape class the fork writes: its blueprint, its export name, the class its actor's slots are found on, and whether
    /// it is written as Hafren's (points, tension, tiling, material) or as Munster's barbed wire (ties and length only;
    /// Netting: and its rows' points, as the game's safety netting).
    sealed record TapeKind(string Package, string Export, string Slots, bool Narrow, bool Netting = false)
    {
        public string Class => Package[(Package.LastIndexOf('/') + 1)..] + "_C";
        public string Label => Package[(Package.LastIndexOf('/') + 1)..];
    }

    static readonly TapeKind Narrow = new("/Game/Data/Environments/Common/BC_NarrowTapeActor", "AcrMgTape", "BC_NarrowTapeActor_C", true);
    static readonly TapeKind Barbed = new("/Game/Data/Environments/Common/BC_LargeTapeActorBarbedWireFence", "AcrMgBarbedWire", "TapeActor", false);
    static readonly TapeKind Net = new("/Game/Data/Environments/Common/BC_LargeTapeActor", "AcrMgSafetyNet", "TapeActor", false, true);
    static readonly Dictionary<string, TapeKind> TapeKinds = new[] { Narrow, Barbed, Net }.ToDictionary(k => k.Package);
    const int NetRows = 3;
    const double NetRowGap = 40;   // cm between the netting's rows: its TapeHeight 80 over two

    /// acr_tape's class (absent: the narrow tape); an unknown one is an error.
    static TapeKind KindOf(string template, JsonNode tape) => tape["class"]?.GetValue<string>() is not { } path ? Narrow
        : TapeKinds.GetValueOrDefault(path) ?? throw new InvalidDataException($"{template}: acr_tape's class {path} is not one the fork knows ({string.Join(", ", TapeKinds.Keys)})");

    sealed record Tape(string Template, string[] Poles, V3[] Ties, TapeKind Kind, string? Material, double Tension);
    readonly List<Tape> _tapes = new();
    readonly HashSet<string> _knockIds = new(), _poleIds = new();
    readonly Dictionary<string, (int actor, int comp, double[] m)> _poles = new();   // written: an instance's actor, its mesh and place

    /// Takes a tape (after its poles were offered); false: its poles are not all the game's, draw it as a strip. ue: the
    /// template's frame to UE cm.
    public bool TakeTape(string template, JsonNode tape, Func<Vector3, V3> ue)
    {
        var poles = tape["poles"]!.AsArray().Select(p => p!.GetValue<string>()).ToArray();
        var ties = tape["ties"]!.AsArray().Select(p => ue(new Vector3(p![0]!.GetValue<float>(), p[1]!.GetValue<float>(), p[2]!.GetValue<float>()))).ToArray();
        if (ties.Length != poles.Length) throw new InvalidDataException($"{template}: acr_tape has {poles.Length} poles and {ties.Length} ties");
        var kind = KindOf(template, tape);
        var material = tape["material"]?.GetValue<string>();
        if (kind.Narrow && material is null) throw new InvalidDataException($"{template}: acr_tape of {kind.Class} needs a material");
        if (poles.Length < 2 || !poles.All(_knockIds.Contains)) return false;
        _poleIds.UnionWith(poles);
        _tapes.Add(new(template, poles, ties, kind, material, tape["tension"]!.GetValue<double>()));
        return true;
    }

    /// One tape actor of its class between each two neighbouring poles; the report (null: no tape), the actors added.
    JsonArray? WriteTapes(LegacyPackage cell, Props props, int level, List<int> actors)
    {
        if (_tapes.Count == 0) return null;
        foreach (var name in _tapes.Select(t => t.Kind.Export).Distinct().Append("Tape")) cell.AddExportName(name);
        int Package(string path) => cell.FindOrAddImport("/Script/CoreUObject", "Package", 0, path);
        int tapeClass = 0;
        var classes = new Dictionary<TapeKind, (int actorClass, int actorCdo, int template)>();   // per class used: as each of the game's cells has them
        foreach (var kind in _tapes.Select(t => t.Kind).Distinct())
        {
            int bp = Package(kind.Package), actorClass = cell.FindOrAddImport("/Script/Engine", "BlueprintGeneratedClass", bp, kind.Class);
            int actorCdo = cell.FindOrAddImport(kind.Package, kind.Class, bp, "Default__" + kind.Class);
            tapeClass = cell.FindOrAddImport("/Script/CoreUObject", "Class", Package("/Script/acr"), "TapeComponent");   // after the first class, as before there were two
            classes[kind] = (actorClass, actorCdo, cell.FindOrAddImport("/Script/acr", "TapeComponent", actorCdo, "Tape"));
        }
        var count = new Dictionary<TapeKind, int>();
        var list = new JsonArray();
        foreach (var t in _tapes)
        {
            var c = classes[t.Kind];
            int? material = t.Material is { } path ? cell.FindOrAddImport("/Script/Engine", MaterialClass(path), Package(path), path[(path.LastIndexOf('/') + 1)..]) : null;
            for (int k = 0; k + 1 < t.Poles.Length; k++)
            {
                var (a, b) = (_poles[t.Poles[k]], _poles[t.Poles[k + 1]]);
                var span = t.Ties[k + 1] - t.Ties[k];
                if (span.Length < 1) continue;
                int n = count[t.Kind] = count.GetValueOrDefault(t.Kind) + 1;
                double length = span.Length * (Slack + (Taut - Slack) * t.Tension);   // the distance in the world, as the game's
                V3 at = Local(a.m, t.Ties[k], 1), end = Local(b.m, t.Ties[k + 1], 1);
                int actor = cell.AddExport(c.actorClass, c.actorCdo, level + 1, t.Kind.Export, n, 0x8, false, []);
                int comp = cell.AddExport(tapeClass, c.template, actor, "Tape", 0, 0x40008, false, t.Kind.Narrow
                    ? props.TapeMesh(material!.Value, a.comp, b.actor, at, end, Local(a.m, span, 0), t.Tension, length)
                    : props.BarbedTapeMesh(material, a.comp, b.actor, at, end, length, t.Kind.Netting ? Local(a.m, span, 0) : null));
                cell.SetExportData(actor - 1, props.TapeActorData(t.Kind, comp, $"{t.Template}_{k}"));
                cell.SetExportDeps(actor - 1, [], [comp], [c.actorClass, c.actorCdo, c.template], [level + 1]);
                cell.SetExportDeps(comp - 1, [], material is { } mat ? [b.actor, mat, a.comp] : [b.actor, a.comp], [c.template, tapeClass], [actor]);
                actors.Add(actor - 1);
                list.Add(new JsonObject { ["export"] = cell.ExportName(actor - 1), ["class"] = t.Kind.Class, ["template"] = t.Template, ["from"] = t.Poles[k], ["to"] = t.Poles[k + 1] });
            }
        }
        return list;
    }

    /// A point (w 1) or a vector (w 0) of UE in an instance's mesh's own frame, not scaled (where the game's ties are:
    /// world = place + turn x scale x tie): its turn's inverse is its transpose, and a pole is scaled the same in x, y
    /// and z, so a row's length squared takes the scale out. A pole not scaled (the narrow tape's: 1 but for its turn's
    /// last bits) is taken as it is, its ties to the bit as before poles could be scaled.
    static V3 Local(double[] m, V3 v, int w)
    {
        double x = v.X - w * m[12], y = v.Y - w * m[13], z = v.Z - w * m[14], s2 = m[0] * m[0] + m[1] * m[1] + m[2] * m[2];
        var l = new V3(x * m[0] + y * m[1] + z * m[2], x * m[4] + y * m[5] + z * m[6], x * m[8] + y * m[9] + z * m[10]);
        return Math.Abs(s2 - 1) < 1e-9 ? l : l * (1 / s2);
    }

    /// Local's tie on a scaled, turned pole is the one it was placed from (stage-selftest).
    internal static string? SelfTestLocal()
    {
        var m = Compose(new TrsValue(new V3(1200, -340, 75), 9.5, 131, -2.7, new V3(1.3, 1.3, 1.3)));
        var tie = new V3(0, 0, 53.240955);
        var back = Local(m, Apply(m, tie.X, tie.Y, tie.Z), 1);
        var dir = Local(m, Apply(m, 0, 0, 100) - Apply(m, 0, 0, 0), 0);
        return (back - tie).Length < 1e-6 && (dir - new V3(0, 0, 100)).Length < 1e-6 ? null : $"tie {back.X:0.###} {back.Y:0.###} {back.Z:0.###}, up {dir.X:0.###} {dir.Y:0.###} {dir.Z:0.###}";
    }

    /// Munster's barbed wire (a legacy cell of its, `stage-selftest --barbed-cell`) written again from its own values: each
    /// tape's component and actor are its bytes (but for the actor's guid), so BarbedTapeMesh writes what the game has.
    internal static string? SelfTestBarbed(string cellPath, string usmap)
    {
        var cell = new LegacyPackage(cellPath);
        var props = new Props(ReplayCameras.Mappings(usmap));
        var kind = Barbed;
        var children = Enumerable.Range(0, cell.ExportCount).ToLookup(cell.ExportOuter);
        int n = 0;
        foreach (int a in Enumerable.Range(0, cell.ExportCount).Where(e => cell.ExportClass(e) == kind.Class))
        {
            if (children[a + 1].ToList() is not [int c] || cell.ExportName(c) != "Tape") return $"{cell.ExportName(a)}: not one Tape";
            var d = cell.GetExportData(c);
            int p = 0;
            var at = new Dictionary<int, int>();
            foreach (var s in Unv.ReadHeader(d, ref p)) { at[s.Index] = p; if (!s.Zero) p += props.TapeValueSize(s.Index, d, p); }
            int At(string prop) => at[props.SlotAny("TapeComponent", prop)];
            V3 D(int o) => new(BitConverter.ToDouble(d, o), BitConverter.ToDouble(d, o + 8), BitConverter.ToDouble(d, o + 16));
            var mine = props.BarbedTapeMesh(null, BitConverter.ToInt32(d, At("AttachParent")), BitConverter.ToInt32(d, At("AttachEndToActor")),
                                            D(At("RelativeLocation")), D(At("EndLocation")), BitConverter.ToSingle(d, At("TapeLength")));
            if (!mine.AsSpan().SequenceEqual(d)) return $"{cell.ExportName(c)} of {cell.ExportName(a)}: {d.Length} bytes, written again {mine.Length}, not the same";
            var actor = cell.GetExportData(a);
            var mineActor = props.TapeActorData(kind, c + 1, "selftest");
            if (mineActor.Length != actor.Length || !mineActor.AsSpan(0, actor.Length - 32).SequenceEqual(actor.AsSpan(0, actor.Length - 32)) || !mineActor.AsSpan(actor.Length - 16).SequenceEqual(actor.AsSpan(actor.Length - 16)))
                return $"{cell.ExportName(a)}: its data written again is not the same";
            n++;
        }
        return n > 0 ? null : $"no {kind.Class} in {Path.GetFileName(cellPath)}";
    }

    sealed partial class Props
    {
        /// A pole's PhysicsActorComponent (TapePoleActor's own, not a blueprint's): no properties, two empty int32.
        public byte[] PoleComponent() => [.. new Block(this, "PhysicsActorComponent").Bytes(), .. new byte[8]];

        public byte[] PoleActorData(int phys, int comp, string id) => ActorData(id, PoleClass,
            new(Slot(PoleClass, "PhysicsActorComponent", "ObjectProperty").slot, I32(phys)), new(Slot(PoleClass, "StaticMeshComponent", "ObjectProperty").slot, I32(comp)),
            new(Slot(PoleClass, "RootComponent", "ObjectProperty").slot, I32(comp)));

        public byte[] TapeActorData(TapeKind kind, int comp, string id) => ActorData(id, kind.Label,
            new(Slot(kind.Slots, "TapeComponent", "ObjectProperty").slot, I32(comp)), new(Slot(kind.Slots, "RootComponent", "ObjectProperty").slot, I32(comp)));

        /// The tape tied at `at` of the first pole's mesh and at `end` of the second's actor, span between them (the
        /// first's frame): its points where they hang before the game has moved them.
        public byte[] TapeMesh(int material, int attach, int endActor, V3 at, V3 end, V3 span, double tension, double length)
        {
            var points = Enumerable.Range(0, TapePoints).Select(i => span * (i / (TapePoints - 1.0))).SelectMany(v => new[] { (float)v.X, (float)v.Y, (float)v.Z });
            return [.. new Block(this, "TapeComponent")
                .Set("InitialParticlesPositions", "ArrayProperty", [.. I32(TapePoints), .. points.SelectMany(BitConverter.GetBytes)])
                .Set("AttachEndToActor", "ObjectProperty", I32(endActor)).Set("AttachEndToPathToComponent", "StrProperty", Str("StaticMeshComponent0"))
                .Set("EndLocation", "StructProperty", Doubles(end.X, end.Y, end.Z)).Set("TapeTension", "FloatProperty", BitConverter.GetBytes((float)tension))
                .Set("TapeLength", "FloatProperty", BitConverter.GetBytes((float)length))
                .Set("AutoTileMaterialSize", "StructProperty", Doubles(300, 40)).Set("bAutoTileMaterial", "BoolProperty", [1])
                .Set("OverrideMaterials", "ArrayProperty", Ints([material])).Set("AttachParent", "ObjectProperty", I32(attach))
                .Set("RelativeLocation", "StructProperty", Doubles(at.X, at.Y, at.Z)).Bytes(), .. new byte[8]];
        }

        /// Munster's barbed wire: its two ties, its end pole and its length, the rest the blueprint's (and a material
        /// in place of its own if the IR names one), then two empty int32. span (the first pole's frame): the safety
        /// netting's, its rows' points too, each row from the tie to the other, NetRowGap below the one above.
        public byte[] BarbedTapeMesh(int? material, int attach, int endActor, V3 at, V3 end, double length, V3? span = null)
        {
            var b = new Block(this, "TapeComponent");
            if (span is { } s)
            {
                var points = Enumerable.Range(0, NetRows * TapePoints).Select(k => s * (k % TapePoints / (TapePoints - 1.0)) - new V3(0, 0, NetRowGap * (k / TapePoints)))
                    .SelectMany(v => new[] { (float)v.X, (float)v.Y, (float)v.Z });
                b.Set("InitialParticlesPositions", "ArrayProperty", [.. I32(NetRows * TapePoints), .. points.SelectMany(BitConverter.GetBytes)]);
            }
            b
                .Set("AttachEndToActor", "ObjectProperty", I32(endActor)).Set("AttachEndToPathToComponent", "StrProperty", Str("StaticMeshComponent0"))
                .Set("EndLocation", "StructProperty", Doubles(end.X, end.Y, end.Z)).Set("TapeLength", "FloatProperty", BitConverter.GetBytes((float)length))
                .Set("AttachParent", "ObjectProperty", I32(attach)).Set("RelativeLocation", "StructProperty", Doubles(at.X, at.Y, at.Z));
            if (material is { } m) b.Set("OverrideMaterials", "ArrayProperty", Ints([m]));
            return [.. b.Bytes(), .. new byte[8]];
        }
    }

    // ---------------- offline check (stage-check) ----------------

    /// Reads the tapes back: each in the level, of the class the IR names, tied to its two poles where the IR ties it, as
    /// long as its tension makes it; a narrow one's points from one end to the other.
    static int CheckTapes(LegacyPackage cell, StageBuild.Ir ir, Props props, JsonNode report, HashSet<int> inLevel, Func<Vector3, V3> ue, TextWriter w)
    {
        if (report["tapes"] is not JsonArray listed) return 0;
        var exports = Enumerable.Range(0, cell.ExportCount).ToList();
        var byClass = TapeKinds.Values.ToDictionary(k => k.Class);
        var actors = exports.Where(e => byClass.ContainsKey(cell.ExportClass(e))).ToDictionary(cell.ExportName);
        var children = exports.ToLookup(cell.ExportOuter);
        var poles = report["list"]!.AsArray().ToDictionary(x => x!["id"]!.GetValue<string>(), x => x!["export"]!.GetValue<string>());
        var place = ir.Objects["instances"]!.AsArray().Where(i => ir.Objects["templates"]![i!["template"]!.GetValue<string>()]?["acr_tape"] is not null)
            .ToDictionary(i => i!["template"]!.GetValue<string>(), i => ObjectColliders.Trs(i!["transform"]));
        double worst = 0, longest = 0;
        var problems = new List<string>();
        var kinds = new SortedDictionary<string, int>();
        foreach (var x in listed)
        {
            string name = x!["export"]!.GetValue<string>(), template = x["template"]!.GetValue<string>(), from = x["from"]!.GetValue<string>(), to = x["to"]!.GetValue<string>();
            if (!actors.TryGetValue(name, out int a) || !inLevel.Contains(a + 1) || children[a + 1].ToList() is not [int c]) { problems.Add($"{name}: not in the level with its tape"); continue; }
            var tape = ir.Objects["templates"]![template]!["acr_tape"]!;
            var kind = KindOf(template, tape);
            if (cell.ExportClass(a) != kind.Class) { problems.Add($"{name}: a {cell.ExportClass(a)}, the IR has {kind.Class}"); continue; }
            var d = cell.GetExportData(c);
            int p = 0;
            var at = new Dictionary<int, int>();   // slot -> where its value is
            foreach (var s in Unv.ReadHeader(d, ref p)) { at[s.Index] = p; if (!s.Zero) p += props.TapeValueSize(s.Index, d, p); }
            if (p + 8 != d.Length) { problems.Add($"{name}: {d.Length - p} bytes after its properties"); continue; }
            int At(string prop) => at[props.SlotAny("TapeComponent", prop)];
            bool Has(string prop) => at.ContainsKey(props.SlotAny("TapeComponent", prop));
            if (Has("InitialParticlesPositions") != (kind.Narrow || kind.Netting) || Has("TapeTension") != kind.Narrow) { problems.Add($"{name}: not the properties of a {kind.Class}"); continue; }
            V3 D(int o) => new(BitConverter.ToDouble(d, o), BitConverter.ToDouble(d, o + 8), BitConverter.ToDouble(d, o + 16));
            int parent = BitConverter.ToInt32(d, At("AttachParent")) - 1, end = BitConverter.ToInt32(d, At("AttachEndToActor")) - 1;
            if (cell.ExportName(end) != poles[to] || cell.ExportName(cell.ExportOuter(parent) - 1) != poles[from]) { problems.Add($"{name}: not tied to {from} and {to}"); continue; }
            double[] A = Compose(ReadTrs(props, cell.GetExportData(parent))), B = Compose(ReadTrs(props, cell.GetExportData(children[end + 1].Single(e => cell.ExportClass(e) == SmcClass))));
            var ids = tape["poles"]!.AsArray().Select(i => i!.GetValue<string>()).ToList();
            V3 Tie(string id) { var t = tape["ties"]![ids.IndexOf(id)]!; return ue(Vector3.Transform(new(t[0]!.GetValue<float>(), t[1]!.GetValue<float>(), t[2]!.GetValue<float>()), place[template])); }
            V3 r = D(At("RelativeLocation")), q = D(At("EndLocation")), ra = Apply(A, r.X, r.Y, r.Z), qb = Apply(B, q.X, q.Y, q.Z);
            worst = new[] { worst, (ra - Tie(from)).Length, (qb - Tie(to)).Length }.Max();
            if (kind.Narrow || kind.Netting)   // the first row's last point: at the other tie
            {
                int last = At("InitialParticlesPositions") + 4 + 12 * (TapePoints - 1);
                V3 l = new(BitConverter.ToSingle(d, last), BitConverter.ToSingle(d, last + 4), BitConverter.ToSingle(d, last + 8));
                worst = Math.Max(worst, (Apply(A, r.X + l.X, r.Y + l.Y, r.Z + l.Z) - Tie(to)).Length);
            }
            longest = Math.Max(longest, Math.Abs(BitConverter.ToSingle(d, At("TapeLength")) - (qb - ra).Length * (Slack + (Taut - Slack) * tape["tension"]!.GetValue<double>())));
            kinds[kind.Class] = kinds.GetValueOrDefault(kind.Class) + 1;
        }
        bool ok = problems.Count == 0 && worst <= 1 && longest <= 0.5 && actors.Count == listed.Count;
        w.WriteLine($"{Advisory.Verdict(ok, "tape", out var bad)} tape the car breaks: {listed.Count - problems.Count} of {listed.Count} lengths in the level " +
                    $"({string.Join(", ", kinds.Select(k => $"{k.Value} {k.Key}"))}), tied to their two poles as the IR has them (max {worst:0.###} cm), " +
                    $"as long as their tension makes them (max {longest:0.###} cm off)" + (problems.Count > 0 ? $"; {string.Join("; ", problems.Take(5))}" : ""));
        return bad ? 1 : 0;
    }

    sealed partial class Props
    {
        /// The size of a value of TapeMesh's or BarbedTapeMesh's.
        public int TapeValueSize(int slot, byte[] d, int p) => slot switch
        {
            _ when slot == SlotAny("TapeComponent", "InitialParticlesPositions") => 4 + 12 * BitConverter.ToInt32(d, p),
            _ when slot == SlotAny("TapeComponent", "AttachEndToPathToComponent") => 4 + BitConverter.ToInt32(d, p),
            _ when slot == SlotAny("TapeComponent", "OverrideMaterials") => 4 + 4 * BitConverter.ToInt32(d, p),
            _ when slot == SlotAny("TapeComponent", "EndLocation") || slot == SlotAny("TapeComponent", "RelativeLocation") => 24,
            _ when slot == SlotAny("TapeComponent", "AutoTileMaterialSize") => 16,
            _ when slot == SlotAny("TapeComponent", "bAutoTileMaterial") => 1,
            _ => 4,
        };
    }
}
