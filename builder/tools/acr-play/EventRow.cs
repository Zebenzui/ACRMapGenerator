using System.Security.Cryptography;
using System.Text;
using AcrRef;

namespace AcrPlay;

/// One row of DT_RaceEventConfigurations as cooked: its name (8 bytes), a head of 26 with the event's type and class, the
/// size of its values (an int), the values. Found by walking the rows, which have to end where the table does.
internal sealed class EventRow
{
    const int First = 14, Name = 8, Size = 34, Body = 38;   // in the table: the first row; in a row: its parts
    // where DefaultFreePractice refers to the package's names and to its class (an import), which are numbers there
    static readonly int[] Names = [0, 14, 22, 43, 51, 61, 69, 111, 129, 137];
    const int Class = 30;

    readonly LegacyPackage _p;
    readonly byte[] _row;

    public int Count { get; }                                 // the table's rows
    public byte[] Head => _row[Name..Size];
    public byte[] Values => _row[Body..];

    public EventRow(LegacyPackage p, string name)
    {
        _p = p;
        var d = p.GetExportData(0);
        Count = StateMachine.ReadInt(d, First - 4);
        int at = First;
        for (int i = 0; i < Count; i++)
        {
            int size = at + Body <= d.Length ? StateMachine.ReadInt(d, at + Size) : -1;
            if (size < 0 || size > d.Length - at - Body) throw NotAsExpected();
            if (_row == null && NameAt(d, at) == name) _row = d[at..(at + Body + size)];
            at += Body + size;
        }
        if (_row == null || at != d.Length) throw NotAsExpected();
    }

    /// SHA-256 of the row with its names and class written out: the numbers they are in the package change when the table
    /// gets another event, the row does not.
    public string Fingerprint()
    {
        var text = new List<byte>();
        for (int i = 0; i < _row.Length;)
        {
            string? word = Names.Contains(i) ? NameAt(_row, i) : i == Class ? ClassAt(i) : null;
            if (word == null) { text.Add(_row[i++]); continue; }
            text.AddRange(Encoding.UTF8.GetBytes(word));
            text.Add(0);
            i += i == Class ? 4 : 8;
        }
        return Convert.ToHexStringLower(SHA256.HashData(text.ToArray()));
    }

    string NameAt(byte[] d, int at)
    {
        int i = StateMachine.ReadInt(d, at);
        return i >= 0 && i < _p.Names.Count ? _p.NameAt(i, StateMachine.ReadInt(d, at + 4)) : throw NotAsExpected();
    }

    string ClassAt(int at)
    {
        int i = -StateMachine.ReadInt(_row, at) - 1;
        return i >= 0 && i < _p.ImportCount ? _p.ImportName(i) : throw NotAsExpected();
    }

    static InvalidOperationException NotAsExpected() => new("the event configurations are not laid out as expected");
}
