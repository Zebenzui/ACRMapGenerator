using System.Buffers.Binary;
using System.Text;
using AcrRef;

namespace AcrPlay;

/// One of the game's state machines (FSM_*, a blueprint class whose export <name>_C holds the states: per state its
/// actions, each a reference to an FsmAction export with its bindings, and its triggers, trigger name -> next state).
/// Edits it in the cooked bytes: a trigger sent to another state, and states of our own appended with copies of the
/// machine's own actions. Every edit checks the bytes it expects and throws when they are not there.
internal sealed class StateMachine(LegacyPackage p, string cls)
{
    int _firstState = -1;   // where the first state sits in the class export; new ones go in front, so it stays valid

    // --- bytes ---
    public static byte[] Int(int v) { var b = new byte[4]; BinaryPrimitives.WriteInt32LittleEndian(b, v); return b; }
    public static int ReadInt(byte[] d, int at) => BinaryPrimitives.ReadInt32LittleEndian(d.AsSpan(at));
    static byte[] Text(string s) => [.. Int(s.Length + 1), .. Encoding.ASCII.GetBytes(s), 0];

    /// An FName as serialized: its index in the package's names (added when it has none) and its number. The game keeps a
    /// number at the end apart, AcrMgX_reverse_2 being AcrMgX_reverse with number 3 (one more than written, 0 is none):
    /// written whole it is another name, the game finds no such row and crashes.
    public static byte[] Name(LegacyPackage p, string s)
    {
        var (text, number) = Split(s);
        int i = p.FindName(text);
        return [.. Int(i < 0 ? p.AddExportName(text) : i), .. Int(number)];
    }

    /// As the engine splits a name: digits after the last _, without a leading zero, that fit an int.
    public static (string text, int number) Split(string s)
    {
        int at = s.LastIndexOf('_');
        string digits = s[(at + 1)..];
        bool number = at > 0 && digits.Length > 0 && digits.All(char.IsAsciiDigit) && (digits[0] != '0' || digits.Length == 1);
        return number && int.TryParse(digits, out int n) && n < int.MaxValue ? (s[..at], n + 1) : (s, 0);
    }

    byte[] N(string s) => Name(p, s);
    byte[] Existing(string s) => p.FindName(Split(s).text) >= 0 ? N(s) : throw new InvalidOperationException($"{cls}: no name {s}");

    static int IndexOf(byte[] d, byte[] what, int from = 0)
    {
        int at = d.AsSpan(from).IndexOf(what);
        return at < 0 ? -1 : from + at;
    }

    int Export(string name) => Enumerable.Range(0, p.ExportCount).Single(i => p.ExportName(i) == name);
    byte[] Data(string export) => p.GetExportData(Export(export));

    // --- triggers ---
    /// state.trigger leads to `to` instead of `from`.
    public void Redirect(string state, string trigger, string from, string to)
    {
        byte[] old = [.. Existing(trigger), .. Existing(from)], target = Existing(to), at = Existing(state);
        int edits = 0;
        for (int e = 0; e < p.ExportCount; e++)
        {
            var d = p.GetExportData(e);
            int s = IndexOf(d, at), o = s < 0 ? -1 : IndexOf(d, old, s);
            if (o < 0) continue;
            var c = (byte[])d.Clone();
            target.CopyTo(c, o + 8);
            p.SetExportData(e, c);
            edits++;
        }
        if (edits != 1) throw new InvalidOperationException($"{cls}: {state}.{trigger} -> {from} found in {edits} exports");
    }

    // --- actions ---
    /// A copy of the action export `like`, with other data when given, owned by the machine's class as the rest are.
    public int Copy(string like, int number = 901, byte[]? data = null)
    {
        int e = Export(like), owner = Export(cls);
        var h = p.ExportEntry(e);
        var bytes = data ?? (byte[])p.GetExportData(e).Clone();
        int idx = p.AddExport(ReadInt(h, 0), ReadInt(h, 8), ReadInt(h, 12), like[..like.LastIndexOf('_')], number,
                              (uint)ReadInt(h, 24), false, bytes);
        var deps = p.ExportDeps(e);
        List<int> Of(string kind) => deps.Where(x => x.kind == kind).Select(x => x.index).ToList();
        p.SetExportDeps(idx - 1, Of("SBS"), Of("CBS"), Of("SBC"), Of("CBC"));
        p.AddExportDep(owner, "CBS", idx);
        return idx;
    }

    /// The data of a function call with one name written in it: `like` is one of the machine's own calls that takes one
    /// name parameter; the function, the parameter (its guid, name) and the value are replaced.
    public byte[] CallWithName(string like, string function, byte[] guid, string parameter, string value)
    {
        var d = Data(like);
        var tail = d[^11..];
        if (d[0] != 4 || d[1] != 5 || ReadInt(tail, 0) != 3 || tail[4] is not (0 or 0x80) || tail[5] != 3 || tail[6] != 1 || ReadInt(tail, 7) != 0)
            throw new InvalidOperationException($"{cls}: {like} is not a call as expected");
        var bag = d[(6 + ReadInt(d, 2))..^11];   // the parameter bag's description
        guid.CopyTo(bag, 12);
        N(parameter).CopyTo(bag, 28);
        if (bag.Length != 42 || bag[36] is not (1 or 7)) throw new InvalidOperationException($"{cls}: {like}'s parameter is not a name");
        bag[36] = 7;
        return [4, 5, .. Text(function), .. bag, 10, 0, 0, 0, 0, 3, .. N(value), 0, 0, 0, 0];
    }

    /// The data of a call of `like` (a call with one table row handle, unset) with the handle set.
    public byte[] CallWithRow(string like, string table, string row)
    {
        var d = Data(like);
        byte[] unset = [5, 0, 0, 0, 0, 3, 0x80, 5, 3, 0, 0, 0, 0];
        if (!d.AsSpan(d.Length - unset.Length).SequenceEqual(unset)) throw new InvalidOperationException($"{cls}: {like} takes no row handle");
        return [.. d[..^unset.Length], 20, 0, 0, 0, 0, 3, 0, 5, .. N(table), .. N(row), 0, 0, 0, 0];
    }

    /// A 16-byte guid as the game's tools print it.
    public static byte[] Guid(string s) => s.Split('-').SelectMany(w => Int(unchecked((int)Convert.ToUInt32(w, 16)))).ToArray();

    /// An action of a state: the export, and what its function is called on (a function of the game's library, or the
    /// object the machine runs on).
    public byte[] Act(int export, string? on = null, bool onSelf = false)
    {
        var none = N("None");
        byte[] library = on == null ? Int(0)
            : [.. Int(1), 0, 7, .. Text(on), .. Text("FunctionOwner"), .. N("/Script/acr"), .. N("AcrGameUtilsFunctionLibrary"), .. Int(0)];
        byte[] self = onSelf ? [.. Int(1), 0, 5, .. Text("GetSelf"), .. Text("FunctionOwner")] : Int(0);
        return [0, 9, .. none, .. none, .. Int(0), .. Int(export), 0, 5, .. self, .. library, 0, 5, .. Int(0), .. Int(0)];
    }

    // --- states ---
    /// (the class export's data, where its first state starts); the number of states is the int before it.
    (byte[] data, int first) States()
    {
        var d = Data(cls);
        if (_firstState < 0) _firstState = IndexOf(d, [.. N("Init"), 0, 9]);
        if (_firstState < 8 || ReadInt(d, _firstState - 8) != 0 || ReadInt(d, _firstState - 4) is < 5 or > 80)
            throw new InvalidOperationException($"{cls}: the states are not laid out as expected");
        return (d, _firstState);
    }

    void Insert(byte[] state)
    {
        var (d, f) = States();
        p.SetExportData(Export(cls), [.. d[..(f - 4)], .. Int(ReadInt(d, f - 4) + 1), .. state, .. d[f..]]);
    }

    /// A state that runs these actions in order; its trigger Proceed leads to `to` (none: it ends the machine itself).
    public void AddState(string name, string? to, params byte[][] acts)
    {
        States();
        var order = new List<byte>();
        for (int i = 0; i < acts.Length; i++) order.AddRange(i == 0 ? new byte[] { 0x80, 7, 6, 1 } : [0x80, 7, 4, 1, .. Int(i)]);
        byte[] next = to == null ? Int(0) : [.. Int(1), .. N("Proceed"), .. N(to)];
        Insert([.. N(name), 0, 9, .. Int(acts.Length), .. acts.SelectMany(x => x), .. Int(1), 0, 5, .. Int(acts.Length), .. order,
                1, 0x80, 7, 6, 2, .. Int(0), .. next]);
    }

    /// A copy of the state `like`, which has one action (`action`, given a copy) and two triggers, with these targets.
    public void CopyBranch(string like, string name, string action, (string trigger, string from, string to) a, (string trigger, string from, string to) b)
    {
        var d = States().data;
        int k = IndexOf(d, [.. N(like), 0, 9]);
        byte[] ends = [.. N(a.trigger), .. N(a.from), .. N(b.trigger), .. N(b.from)];
        int end = k < 0 ? -1 : IndexOf(d, ends, k) + ends.Length, count = k + 10, at = k + 36;
        if (k < 0 || end - k != 139 || ReadInt(d, count) != 1 || ReadInt(d, at) != Export(action) + 1)
            throw new InvalidOperationException($"{cls}: {like} is not a branch as expected");
        byte[] head = [.. N(name), .. d[(k + 8)..at], .. Int(Copy(action))];
        byte[] rest = [.. d[(at + 4)..(end - ends.Length)], .. N(a.trigger), .. N(a.to), .. N(b.trigger), .. N(b.to)];
        Insert([.. head, .. rest]);
    }
}
