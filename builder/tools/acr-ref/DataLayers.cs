using System.Buffers.Binary;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace AcrRef;

/// fork extension: a stage's own data layers. Each one is a DataLayerAsset package copied from Hafren's forward
/// gameplay layer under a new name, and a new DataLayerInstanceWithAsset in the persistent level's WorldDataLayers that
/// points at it; the cells given move to that instance. The menu's variant row lists the layer through a DT_DataLayers row
/// of the registry (acr-additive Registry.cs, the spec's DataLayers): the game loads a variant's layers from that row, not
/// from the level's GameConfigurator (vanilla Sisteron's Cut2 variants have no entry there).
/// The asset is written below the host level's path, /Game/Levels/WalesS4HafrenSouth/<asset>, so the relocation that moves
/// the level (Clone.Packages) moves it too, to <stage level>/<asset>.
internal static class DataLayers
{
    internal const string LevelPackage = "/Game/Levels/WalesS4HafrenSouth";
    const string TemplateInstance = "DataLayer_BE01CD964559FE7DF04AF19AE47AF47A";   // Hafren's forward GameplayActors
    const string TemplateAsset = "DL_HafrenSouthFullForwardGameplayActors";
    const string TemplateAssetPackage = "/Game/Environments/WalesS4HafrenSouth/DataLayers/" + TemplateAsset;

    /// Drive: the way to drive the stage (Variants.Drive.Name, "full" for the full stage) whose gameplay cell this layer
    /// holds, with its marshals' cells; stage-build finds those cells (Placed), so such a layer lists none of its own.
    internal sealed record Own(string Asset, string Instance, IReadOnlyList<string> Cells, string? Drive = null);

    /// `--own-layers <file>`: a JSON array of {"Asset": name, "Cells": [cell export names]} or {"Asset": name, "Drive": name}.
    internal static List<Own> Load(string file)
    {
        var res = new List<Own>();
        foreach (var n in JsonNode.Parse(File.ReadAllText(file))!.AsArray())
        {
            var asset = (string?)n!["Asset"] ?? throw new InvalidDataException($"{file}: a layer without Asset");
            if (asset.Length == 0 || asset.Contains('/') || asset.Contains('.')) throw new InvalidDataException($"{file}: Asset {asset} is not a plain name");
            var cells = n["Cells"]?.AsArray().Select(c => (string)c!).ToList() ?? [];
            var drive = (string?)n["Drive"];
            if (drive is not null && cells.Count > 0) throw new InvalidDataException($"{file}: {asset} has both a Drive and Cells");
            res.Add(new Own(asset, InstanceName(asset), cells, drive));
        }
        if (res.Select(l => l.Asset).Distinct(StringComparer.OrdinalIgnoreCase).Count() != res.Count) throw new InvalidDataException($"{file}: an Asset given twice");
        if (res.SelectMany(l => l.Cells).GroupBy(c => c).Any(g => g.Count() > 1)) throw new InvalidDataException($"{file}: a cell in two layers");
        if (res.Where(l => l.Drive is not null).GroupBy(l => l.Drive).Any(g => g.Count() > 1)) throw new InvalidDataException($"{file}: a Drive with two layers");
        return res;
    }

    /// The layers with the cells of their Drive (cellsOf: a drive's name to its cells).
    internal static List<Own> Placed(IEnumerable<Own> own, Func<string, IReadOnlyList<string>> cellsOf) =>
        [.. own.Select(l => l.Drive is { } d ? l with { Cells = cellsOf(d) } : l)];

    /// The instance's object name, in the form of the game's (DataLayer_ + 32 hex digits), the same in every build.
    internal static string InstanceName(string asset) =>
        "DataLayer_" + Convert.ToHexString(MD5.HashData(Encoding.UTF8.GetBytes($"{LevelPackage}/{asset}")));

    /// Copies the template DataLayerAsset (Hafren's forward gameplay layer, from the legacy root) as <outRoot>/.../<asset>.
    /// Its only names that say what it is are its object name and its package path; both are renamed.
    internal static void WriteAsset(string template, string outRoot, string asset)
    {
        var pkg = new LegacyPackage(template);
        var (h, u) = pkg.Save();
        if (!h.AsSpan().SequenceEqual(File.ReadAllBytes(template)) || !u.AsSpan().SequenceEqual(File.ReadAllBytes(Path.ChangeExtension(template, ".uexp"))))
            throw new InvalidDataException($"{template} does not round-trip byte-exactly through LegacyPackage");
        int obj = pkg.FindName(TemplateAsset), path = pkg.FindName(TemplateAssetPackage);
        if (obj < 0 || path < 0 || pkg.ExportCount != 1 || pkg.ExportClass(0) != "DataLayerAsset" || pkg.ExportName(0) != TemplateAsset)
            throw new InvalidDataException($"{template}: not {TemplateAsset} as expected (one DataLayerAsset export named so, its package path a name)");
        var newPath = $"{LevelPackage}/{asset}";
        pkg.RenameName(obj, asset);
        pkg.RenameName(path, newPath);
        pkg.SetPackageName(newPath);
        var dest = Path.Combine(outRoot, "acr", "Content", "Levels", "WalesS4HafrenSouth", asset + ".uasset");
        Directory.CreateDirectory(Path.GetDirectoryName(dest)!);
        pkg.SaveTo(dest);
    }

    /// Adds a DataLayerInstanceWithAsset named `instance` (a copy of Hafren's forward gameplay instance, pointing at
    /// <LevelPackage>/<asset>) to the persistent level and lists it in WorldDataLayers.DataLayerInstances, after the others.
    /// Returns its export index.
    internal static int AddInstance(LegacyPackage pkg, string asset, string instance)
    {
        int wdl = pkg.FindExport("WorldDataLayers", "WorldDataLayers");
        int src = pkg.FindExport(TemplateInstance, "DataLayerInstanceWithAsset");
        if (pkg.ExportOuter(src) != wdl + 1) throw new InvalidDataException($"{TemplateInstance}: its outer is not WorldDataLayers");
        var entry = pkg.ExportEntry(src);
        int cls = BinaryPrimitives.ReadInt32LittleEndian(entry), tmpl = BinaryPrimitives.ReadInt32LittleEndian(entry.AsSpan(8));

        // instance data: unversioned header (slot DataLayerAsset), the asset's package index, no object guid
        var d0 = pkg.GetExportData(src);
        int oldAsset = d0.Length == 10 ? BinaryPrimitives.ReadInt32LittleEndian(d0.AsSpan(2)) : 0;
        if (d0.Length != 10 || d0[0] != 0x00 || d0[1] != 0x03 || oldAsset >= 0 || pkg.ImportName(-oldAsset - 1) != TemplateAsset
            || BinaryPrimitives.ReadInt32LittleEndian(d0.AsSpan(6)) != 0)
            throw new InvalidDataException($"{TemplateInstance}: {Convert.ToHexString(d0)}, expected 0003 <import of {TemplateAsset}> 00000000");

        var assetPath = $"{LevelPackage}/{asset}";
        int pkgImp = pkg.FindOrAddImport("/Script/CoreUObject", "Package", 0, assetPath);
        int objImp = pkg.FindOrAddImport("/Script/Engine", "DataLayerAsset", pkgImp, asset);
        var data = (byte[])d0.Clone();
        BinaryPrimitives.WriteInt32LittleEndian(data.AsSpan(2), objImp);
        int e = pkg.AddExport(cls, tmpl, wdl + 1, instance, 0, pkg.ExportFlags(src), false, data) - 1;
        pkg.SetExportDeps(e, [], [objImp], [cls, tmpl], [wdl + 1]);   // as the template's: its asset, its class and CDO, its outer

        // WorldDataLayers: unversioned header, then DataLayerInstances (TSet: removed count, count, export indices), then the rest
        var wd = pkg.GetExportData(wdl);
        int n = wd.Length >= 10 ? BinaryPrimitives.ReadInt32LittleEndian(wd.AsSpan(6)) : -1;
        if (wd.Length < 10 || wd[0] != 0x01 || wd[1] != 0x03 || BinaryPrimitives.ReadInt32LittleEndian(wd.AsSpan(2)) != 0 || n < 1 || wd.Length < 10 + 4 * n)
            throw new InvalidDataException($"WorldDataLayers: {Convert.ToHexString(wd[..Math.Min(wd.Length, 32)])}…, expected 0103 00000000 <count> <instances>");
        for (int i = 0; i < n; i++)
        {
            int x = BinaryPrimitives.ReadInt32LittleEndian(wd.AsSpan(10 + 4 * i));
            if (x <= 0 || x > pkg.ExportCount || !pkg.ExportClass(x - 1).StartsWith("DataLayerInstance", StringComparison.Ordinal))
                throw new InvalidDataException($"WorldDataLayers: element {i} ({x}) is not a data layer instance");
        }
        int at = 10 + 4 * n;
        var nd = new byte[wd.Length + 4];
        wd.AsSpan(0, at).CopyTo(nd);
        BinaryPrimitives.WriteInt32LittleEndian(nd.AsSpan(at), e + 1);
        wd.AsSpan(at).CopyTo(nd.AsSpan(at + 4));
        BinaryPrimitives.WriteInt32LittleEndian(nd.AsSpan(6), n + 1);
        pkg.SetExportData(wdl, nd);
        pkg.AddExportDep(wdl, "CBS", e + 1);   // created before WorldDataLayers serializes, as the other instances
        return e;
    }

    /// The instances in WorldDataLayers, by name.
    internal static List<string> Instances(LegacyPackage pkg)
    {
        int wdl = pkg.FindExport("WorldDataLayers", "WorldDataLayers");
        var wd = pkg.GetExportData(wdl);
        int n = BinaryPrimitives.ReadInt32LittleEndian(wd.AsSpan(6));
        return Enumerable.Range(0, n).Select(i => pkg.ExportName(BinaryPrimitives.ReadInt32LittleEndian(wd.AsSpan(10 + 4 * i)) - 1)).ToList();
    }

    internal static JsonArray Report(IEnumerable<Own> own) =>
        new(own.Select(l => (JsonNode)new JsonObject
        {
            ["asset"] = $"{LevelPackage}/{l.Asset}", ["instance"] = l.Instance,
            ["cells"] = new JsonArray(l.Cells.Select(c => (JsonNode)JsonValue.Create(c)!).ToArray()),
            ["drive"] = l.Drive,
        }).ToArray());
}
