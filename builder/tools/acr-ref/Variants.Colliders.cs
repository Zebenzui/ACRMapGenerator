using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension (IR stages, Variants.cs, #512): the colliders of each drive's own solid objects (drive_objects of a
/// template without knock_over: a canopy tent, a parked ambulance), which are placed by reference in that drive's
/// gameplay cell (Visuals.AddDriveObjects). The car drives on the BakedData, which every drive shares; its stride maps
/// (DataLayerToSimpleCollisionDataIndices) say which colliders are there with which data layer: the None key always,
/// a layer's key only while that layer is loaded (the game's own rally props). So each drive's are simple entries of
/// their own after the shared ones, under one stride keyed by that drive's GameplayActors layer, the layer that loads
/// its gameplay cell with what they stand for: seen and solid together, in that drive alone.
///
/// The shapes are the shared objects' rules (ObjectColliders.Build: acr_wall, skipped classes, the road corridor, the
/// physics bounds), taken with the BakedData; only those of an instance the visuals placed get a collider, so none stands
/// where nothing is drawn. A cone shape (a small mesh collider for the shared ones) is left out and noted.
///
/// [drive_objects] colliders = false in config/object-collision.toml: none at all, the solid ones are drawn only (decor),
/// if a collider keyed by a drive's layer turns out to be there in every drive.
internal static partial class Variants
{
    /// Whether each drive's own solid objects get colliders ([drive_objects] colliders, default true).
    public static bool DriveColliders(Toml cfg) => !cfg["drive_objects"].TryGetValue("colliders", out var v) || v is true;

    /// Each drive's own solid objects' collider shapes, by instance id (Drive.Shapes), with BuildBaked's objects config
    /// and surfaces (build: ObjectColliders.Build over the instances given); unregistered: a wall material the surface
    /// registry has not, which becomes PM_WallBasic as for the shared ones. The report's baked.drive_objects.
    public static JsonObject DriveShapes(List<Drive> drives, Toml cfg, Func<IEnumerable<JsonNode?>, ObjectColliders.Result> build, Func<string, bool> unregistered)
    {
        var rep = new JsonObject();
        var knock = GameMeshInstances.KnockOverTemplates(drives[0].Ir.Objects);
        var solid = drives.ToDictionary(d => d, d => (d.Ir.DriveObjects ?? []).Where(i => !knock.Contains(i!["template"]!.GetValue<string>())).ToList());
        if (solid.Values.All(l => l.Count == 0)) return rep;
        if (!DriveColliders(cfg))
        {
            rep["colliders"] = "off ([drive_objects] colliders = false): the drives' own solid objects are drawn only";
            Console.WriteLine($"drive objects: {rep["colliders"]}");
            return rep;
        }
        var res = build(solid.Values.SelectMany(l => l));
        foreach (var s in res.Kept.Where(s => unregistered(s.Material))) s.Material = "PM_WallBasic";
        var byId = res.Kept.GroupBy(s => s.Instance).ToDictionary(g => g.Key, g => g.ToList());
        foreach (var d in drives) d.Shapes = solid[d].Select(i => i!["id"]!.GetValue<string>()).Where(byId.ContainsKey).ToDictionary(id => id, id => byId[id]);
        rep["shapes"] = res.Report;
        return rep;
    }

    /// Writes each drive's placed solid objects' colliders into the BakedData stage-build wrote under outRoot (after the
    /// visuals, which say which were placed): simple entries after the others, one stride per drive under its layer's key.
    public static void AddColliders(string outRoot, List<Drive> drives, HashSet<string> registry, JsonObject report)
    {
        if (report["baked"]?["drive_objects"] is not JsonObject rep || rep["shapes"] is null) return;
        var drivesRep = new JsonObject();
        var own = new List<(Drive d, List<ObjectColliders.Shape> shapes)>();
        foreach (var d in drives.Where(d => d.Shapes is not null && d.Ir.DriveObjects is not null))
        {
            var placed = d.Solid.SelectMany(id => d.Shapes!.GetValueOrDefault(id) ?? []).ToList();
            var simple = placed.Where(s => s.MeshPhysics is null).ToList();
            var dr = new JsonObject { ["layer"] = d.Layer, ["solid_placed"] = d.Solid.Count, ["colliders"] = simple.Count };
            if (placed.Count > simple.Count) dr["cones_left_out"] = placed.Count - simple.Count;
            // placed while its template has shapes, none of them kept (a decor template has none to keep)
            var templates = d.Ir.Objects["templates"]!.AsObject();
            var tpl = d.Ir.DriveObjects!.ToDictionary(i => i!["id"]!.GetValue<string>(), i => templates[i!["template"]!.GetValue<string>()]);
            var bare = d.Solid.Where(id => !d.Shapes!.ContainsKey(id) && (tpl[id]?["bodies"] as JsonArray ?? [])
                .Any(b => (b?["shapes"] as JsonArray ?? []).Any(s => s?["acr_wall"]?.GetValue<string>() is { } wall && wall != "none"))).ToList();
            if (bare.Count > 0) dr["placed_without_collider"] = string.Join(", ", bare.Take(8)) + (bare.Count > 8 ? $" and {bare.Count - 8} more" : "");
            drivesRep[d.Name] = dr;
            if (simple.Count > 0) own.Add((d, simple));
        }
        rep["drives"] = drivesRep;
        if (own.Count == 0) { rep["simple_added"] = 0; return; }

        var path = HostPaths.Resolve(outRoot, HostPaths.Baked);
        var pkg = new LegacyPackage(path);
        var data = File.ReadAllBytes(Path.ChangeExtension(path, ".uexp"));
        var (_, _, simpleStart) = BakedEdit.ParseColliders(data);
        var (mapStart, _, simpleMapStart) = BakedEdit.LocateMaps(data, simpleStart);
        var simpleInfo = SimpleColliders.ParseExact(data, simpleStart, mapStart);
        int sp = simpleMapStart;
        var simpleMap = BakedEdit.ReadMap(data, ref sp);
        // owner of the new entries: the host's foliage actor, as the shared objects' (StageBuild.BuildBaked)
        int ownerEntry = Enumerable.Range(0, simpleInfo.Owners.Count).First(i =>
            System.Text.Encoding.ASCII.GetString(data, simpleInfo.Owners[i].At, simpleInfo.Owners[i].End - simpleInfo.Owners[i].At).Contains("InstancedFoliageActor"));
        var owner = data[simpleInfo.Owners[ownerEntry].At..simpleInfo.Owners[ownerEntry].End];
        const string ObjPrefix = "/Game/Data/Gameplay/PhysicalMaterials/";
        var pm = new Dictionary<string, int>();
        int Pm(string wall) => pm.TryGetValue(wall, out int i) ? i : pm[wall] = registry.Contains(ObjPrefix + wall)
            ? StageBuild.ResolveImport(pkg, ObjPrefix + wall, out _) : throw new InvalidDataException($"{ObjPrefix + wall} is not a registered surface");

        int count = BitConverter.ToInt32(data, simpleStart), at = count;
        using var ms = new MemoryStream();
        ms.Write(data, 0, simpleStart);
        ms.Write(BitConverter.GetBytes(count + own.Sum(x => x.shapes.Count)));
        ms.Write(data, simpleStart + 4, mapStart - simpleStart - 4);
        foreach (var (d, shapes) in own)
        {
            foreach (var s in shapes) ms.Write(ObjectColliders.Entry(s, Pm(s.Material), owner));
            // the layer's FName, referenced from the export's data
            int name = pkg.AddExportName(d.Layer);
            if (simpleMap.Any(e => e.NameIndex == name && e.NameNumber == 0)) throw new InvalidDataException($"the BakedData already keys colliders by {d.Layer}");
            simpleMap.Add(new BakedEdit.MapEntry { NameIndex = name, NameNumber = 0, Strides = [new BakedEdit.Stride { Index = (uint)at, Num = (uint)shapes.Count }] });
            drivesRep[d.Name]!["simple_stride"] = $"{{{at}, {shapes.Count}}}";
            at += shapes.Count;
        }
        ms.Write(data, mapStart, simpleMapStart - mapStart);   // the mesh map as it was
        ms.Write(BakedEdit.WriteMap(simpleMap));
        ms.Write(data, sp, data.Length - sp);
        var outData = ms.ToArray();
        pkg.SetExportData(0, outData[..^4]);
        pkg.SaveTo(path);
        rep["simple_added"] = at - count;
        Console.WriteLine($"BakedData: {at - count} colliders of the drives' own solid objects, keyed by their layers: " +
                          string.Join(", ", own.Select(x => $"{x.d.Name} {x.shapes.Count}")));
    }

    // ---------------- offline check (stage-check) ----------------

    /// Each drive's own colliders as AddColliders wrote them: under its layer's key alone, one stride at the place the
    /// report has, which neither the None key nor another key covers; a drive whose solid ones were placed without (the
    /// switch off, shapes the rules left out) is noted.
    public static int CheckColliders(LegacyPackage baked, List<BakedEdit.MapEntry> simpleMap, int simpleTotal, List<Drive> drives, JsonNode report, TextWriter w)
    {
        if (report["baked"]?["drive_objects"] is not JsonObject rep) return 0;
        int fail = 0;
        void C(bool ok, string msg) { w.WriteLine($"{(ok ? "PASS" : "FAIL")} {msg}"); if (!ok) fail++; }
        string Key(BakedEdit.MapEntry e) => baked.NameAt(e.NameIndex, e.NameNumber);
        var layers = drives.Select(d => d.Layer).ToHashSet();
        var keyed = simpleMap.Where(e => layers.Contains(Key(e))).ToList();
        if (rep["colliders"] is { } off)
        {
            w.WriteLine($"NOTE variants: {off}");
            C(keyed.Count == 0, $"variants: the BakedData keys no colliders by a drive's own layer (colliders off){(keyed.Count > 0 ? ": " + string.Join(", ", keyed.Select(Key)) : "")}");
            return fail;
        }
        var ranges = new List<(Drive d, uint at, uint n)>();
        foreach (var d in drives)
        {
            if (rep["drives"]?[d.Name] is not JsonObject dr) continue;
            int n = dr["colliders"]!.GetValue<int>();
            var mine = keyed.Where(e => Key(e) == d.Layer).SelectMany(e => e.Strides).ToList();
            if (n == 0)
                C(mine.Count == 0, $"variants: {d.Name}'s own solid objects: no colliders, none keyed by its layer {d.Layer}");
            else
            {
                var want = dr["simple_stride"]!.GetValue<string>();
                bool ok = mine.Count == 1 && $"{{{mine[0].Index}, {mine[0].Num}}}" == want && mine[0].Num == n && mine[0].Index + mine[0].Num <= simpleTotal;
                C(ok, $"variants: {d.Name}'s own solid objects: {n} colliders keyed by its layer {d.Layer} alone, stride {want}" +
                      (ok ? "" : $"; the BakedData has {string.Join(" ", mine.Select(s => $"{{{s.Index}, {s.Num}}}"))}"));
                if (mine.Count == 1) ranges.Add((d, mine[0].Index, mine[0].Num));
            }
            if (dr["placed_without_collider"] is { } bare) w.WriteLine($"NOTE variant {d.Name}: own solid objects placed without a collider (the collider rules kept none of their shapes): {bare}");
            if (dr["cones_left_out"] is { } cones) w.WriteLine($"NOTE variant {d.Name}: {cones} cone shapes of its own solid objects left out (simple colliders only)");
        }
        // no other key (the None key: always there) covers a drive's own
        var over = simpleMap.SelectMany(e => e.Strides.Select(s => (key: Key(e), s)))
            .SelectMany(x => ranges.Where(r => r.d.Layer != x.key && x.s.Index < r.at + r.n && r.at < x.s.Index + x.s.Num).Select(r => $"{x.key} over {r.d.Name}'s"))
            .ToList();
        if (ranges.Count > 0)
            C(over.Count == 0, $"variants: no other key of the BakedData (None: every drive) covers a drive's own colliders{(over.Count > 0 ? ": " + string.Join(", ", over.Take(5)) : "")}");
        return fail;
    }
}
