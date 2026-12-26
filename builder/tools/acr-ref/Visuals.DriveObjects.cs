using System.Numerics;
using System.Text.Json.Nodes;
using static AcrRef.Splines;

namespace AcrRef;

/// fork extension (IR stages, Variants.cs): the objects each way to drive a stage with variants has of its own (each
/// stage.json's drive_objects: ACRMapGenerator's rally day items placed for that drive, its signs, points, vehicles and
/// course items). They go into that drive's gameplay cell, as its gantries do, so they are seen only when it is driven.
internal static partial class Visuals
{
    /// Each drive's own objects, kept in its Drive until its gameplay cell is written (Variants.Drive.Finish): those of a
    /// knock_over template as the game's loose props the car knocks over (GameMeshInstances.KnockOver.cs), with the
    /// ground under them laid; the others (solid: a canopy tent, a parked ambulance) placed by reference as the shared
    /// ones and the drive's gantries are (GameMeshInstances), their colliders keyed by the drive's own layer in the
    /// BakedData (Variants.Colliders.cs; d.Solid lists them). Placed as a shared instance would be: the template's
    /// acr_render game mesh (the main's templates), its transform, then the instance's, settled on the service park's
    /// ground. Never drawn into the shared visuals, which every drive sees: one that the placer refuses is left out, and
    /// its drive's ObjectsReport says why (not_placed). The shared
    /// objects' refusals hold for them too: a mirroring acr_render.transform stops the build, and one whose game mesh
    /// reaches into the road corridor (at the LOD read or at LOD0) or is over max_game_mesh_triangles is left out (road:
    /// VisualObjects.Build's checks); where a shared one would then be copied or drawn as its shapes, a drive's is not
    /// drawn at all. make: a placer, null with nothing placed by reference (off says why).
    static void AddDriveObjects(List<Variants.Drive> drives, Func<GameMeshInstances>? make, string off, StageBuild.Placement pl,
                                Func<V3, bool> inPhysicsBounds, VisualObjects.RoadRefusal road, IReadOnlyList<ProcMesh.Section> ground)
    {
        V3 Ue(Vector3 v) => pl.ToUe([v.X, v.Y, v.Z]);
        foreach (var d in drives)
        {
            if (d.Ir.DriveObjects is not { } listed) continue;
            var templates = d.Ir.Objects["templates"]!.AsObject();
            var objs = make?.Invoke();
            objs?.KnockOver(d.Ir.Objects);
            var knock = GameMeshInstances.KnockOverTemplates(d.Ir.Objects);
            var notPlaced = new JsonObject();
            int placed = 0;
            d.Solid.Clear();
            foreach (var inst in listed)
            {
                string id = inst!["id"]!.GetValue<string>(), tname = inst["template"]!.GetValue<string>();
                string why = Place(objs, templates[tname]?["acr_render"] as JsonObject, tname, id, ObjectColliders.Trs(inst["transform"]), knock.Contains(tname));
                if (why.Length > 0) { notPlaced[id] = why; continue; }
                placed++;
                if (!knock.Contains(tname)) d.Solid.Add(id);
            }
            if (placed > d.Solid.Count) objs!.LayGround(ground);   // under the knock-over ones only
            d.Objects = placed > 0 ? objs : null;
            d.ObjectsReport = new JsonObject { ["listed"] = listed.Count, ["placed"] = placed, ["solid"] = d.Solid.Count, ["not_placed"] = notPlaced };
            if (ServiceParkObjects.Pad is { } pad) d.ObjectsReport["service_park_pad"] = ServiceParkObjects.ToJson(pad);
        }

        string Place(GameMeshInstances? objs, JsonObject? ar, string tname, string id, Matrix4x4 m, bool knockOver)
        {
            if (objs is null) return off;
            if (ar?["mesh"] is not JsonValue mesh) return "its template has no acr_render game mesh";
            if (ObjectColliders.Trs(ar["transform"]).GetDeterminant() < 0)   // as VisualObjects.AddGameMesh
                throw new InvalidDataException($"{tname}: acr_render.transform mirrors (determinant < 0); use a rotation");
            if (!ServiceParkObjects.Settle(ServiceParkObjects.Pad, ref m, Ue)) return "on the service park's pad";
            var o = m.Translation;
            if (!inPhysicsBounds(pl.ToPhysics(o.X, o.Y, o.Z))) return "outside the physics bounds";
            if (road(tname, m) is { Length: > 0 } onRoad) return onRoad;
            string? material = ar["material"] is JsonValue mv ? mv.GetValue<string>() : GameMeshInstances.SlotKey(ar);
            var M = GameMeshInstances.UeMatrix(ObjectColliders.Trs(ar["transform"]) * m, Ue);
            string why;
            return (knockOver ? objs.TryKnockOver(mesh.GetValue<string>(), material, tname, id, M, out why)
                              : objs.TryAdd(mesh.GetValue<string>(), material, tname, id, M, out why)) ? "" : why;
        }
    }

    /// A build without objects (no --objects, [objects] enabled = 0): each drive's own are not built either, and its
    /// report says so (off), which stage-check notes instead of failing (Variants.CheckObjects).
    internal static void DriveObjectsOff(List<Variants.Drive> drives, string why)
    {
        foreach (var d in drives)
            if (d.Ir.DriveObjects is { } listed)
                d.ObjectsReport = new JsonObject { ["listed"] = listed.Count, ["placed"] = 0, ["not_placed"] = new JsonObject(), ["off"] = why };
    }
}
