using System.Security.Cryptography;
using AcrRef;

namespace AcrPlay;

/// One session of the game: a stage, a car, a weather and a start time, entered straight at its service park.
///
/// The way there, in the game's own state machines (docs/play-session.md):
/// - the start skips the logos and the legal notes, and goes on without the online login: the session is offline, so no
///   time is uploaded;
/// - where the main menu would open, a state of ours (AcrmgGo) creates an event from a row of ours in
///   DT_RaceEventConfigurations (a copy of the game's DefaultFreePractice with the stage, weather and time: no rivals, and
///   no start order, which would put the clock later than chosen);
/// - the event's setup skips the player's saved options, which would replace that weather and time, and picks the stage
///   and the car as its own menus would, without saving them to the player's data.
/// Leaving the stage goes to the main menu as always.
internal sealed record Session(string Track, string Car, byte Weather, float Hour, float Wetness, float Snow)
{
    const string Main = "acr/Content/Data/Fsm/Templates/Main/";
    const string Selection = Main + "FSM_UserSelection", Setup = Main + "FSM_UserSetup", Client = Main + "FSM_MainPCClient",
        Event = Main + "FSM_SetupRaceEventClient", Rows = "acr/Content/Data/Database/Main/Common/DT_RaceEventConfigurations";
    const string Row = "AcrmgStage", Copied = "DefaultFreePractice";   // our row, and the game's it is a copy of

    /// The assets changed, with the fingerprints this was tested on in the game: a state machine's is the SHA-256 of its
    /// .uexp, the table's that of the one row copied (EventRow.Fingerprint), so other events may come and go. A game update
    /// that changes one needs the session tried again (builder/docs/play-session.md) before its fingerprint is added.
    public static readonly Dictionary<string, string[]> Assets = new()
    {
        // game 1.0, Steam build 26756580
        [Selection] = ["4f96538504a1b99b35c9178d67bc439abe252bb62ee07dab36d3ff803b333a2b"],
        [Setup] = ["8a483fe21e8218065a6f6f8620a9c20c13cdf8089ca9957f9d93a2f654903499"],
        [Client] = ["528d5391aa2c6a17588795a380f3a7f0c632a4021ce57b63139fb1ab0692af0f"],
        [Event] = ["8d7ddd2526f7b498829fb37e99474053b3ec6234ab72c802f3029b90b94eed48"],
        [Rows] = ["1c5428f5d6cfcd5d005591ce6dbf9ca929500d90e74e26c7b5b53e00a8b8154b"],
    };

    /// Without the online login no time is uploaded: a game that changed this one is never entered untested, not even when
    /// asked to try.
    public const string Login = Setup;

    /// The .uexp alone for a state machine: it is the game's own data as cooked, the .uasset's header is written by retoc.
    public static string Fingerprint(string asset, string legacy, LegacyPackage p) => asset == Rows
        ? new EventRow(p, Copied).Fingerprint()
        : Convert.ToHexStringLower(SHA256.HashData(File.ReadAllBytes(Path.Combine(legacy, asset + ".uexp"))));

    // the parameters of the game's functions, by their property guids
    static readonly byte[] InAutoFlow = StateMachine.Guid("04CD2595-4AA2A2B7-B4D407B5-F08B245B");
    static readonly byte[] InTrackId = StateMachine.Guid("AD4BA37B-4157087F-8BFD7B9D-6E5BB261");
    static readonly byte[] InCarId = StateMachine.Guid("4C612E36-47F520E7-CC6E3488-8B9C743E");

    public void Apply(IReadOnlyDictionary<string, LegacyPackage> p)
    {
        // The state SkipLegals itself stays: what it sets lets the loading screen close on the way back to the menu.
        var selection = new StateMachine(p[Selection], "FSM_UserSelection_C");
        selection.Redirect("SkipLegals", "Proceed", "LogoLegals", "Initialization");
        selection.Redirect("SkipLegals", "Skip", "SplashScreen", "Initialization");

        new StateMachine(p[Setup], "FSM_UserSetup_C").Redirect("PerformanceRaceEventBranch", "Standard", "UserLogin", "UserSetupCompleted");

        StartInstead(new StateMachine(p[Client], "FSM_MainPCClient_C"));
        SetUp(new StateMachine(p[Event], "FSM_SetupRaceEventClient_C"));
        AddRow(p[Rows]);
    }

    /// Our event in place of the main menu, once: the pending flow it sets is taken by the first return from it, which
    /// then goes to the main menu.
    static void StartInstead(StateMachine m)
    {
        int notify = m.Copy("FsmActionFlowNotifyExecuted_1");
        int flow = m.Copy("FsmActionFunction_15", 901, m.CallWithName("FsmActionFunction_15", "SetPendingAutoFlow", InAutoFlow, "InAutoFlow", "BackFromChallengesAutoflow"));
        int quick = m.Copy("FsmActionFunction_8", 902);   // SetQuickStart
        int configure = m.Copy("FsmActionFunction_11", 903, m.CallWithRow("FsmActionFunction_11", "DefaultRaceEventConfigurations", Row));
        int go = m.Copy("FsmActionTrigger_2");
        m.AddState("AcrmgGo", "SetupSingleEvent", m.Act(notify), m.Act(flow, "GetGameInstance"), m.Act(quick, onSelf: true),
                   m.Act(configure, "GetPlayerRaceConfigurationComponent"), m.Act(go));
        m.Redirect("HandleStreamingInstall", "Proceed", "MainMenu", "AcrmgGo");
        m.Redirect("BackFromChallenges", "Proceed", "Challenges", "MainMenu");
    }

    void SetUp(StateMachine s)
    {
        const string call = "FsmActionFunction_3", on = "GetPlayerRaceConfigurationComponent";
        // as the machine's own StartEvent, with the stage and the car set in front and nothing written to the player's data
        int track = s.Copy(call, 901, s.CallWithName(call, "ServerSetTrack", InTrackId, "InTrackId", Track));
        int car = s.Copy(call, 902, s.CallWithName(call, "ServerSetCar", InCarId, "InCarId", Car));
        s.AddState("AcrmgSetup", null, s.Act(track, on), s.Act(car, on), s.Act(s.Copy("FsmActionClearUI_1")), s.Act(s.Copy("FsmActionChildFSM_2")),
                   s.Act(s.Copy("FsmActionFlowExecute_2")), s.Act(s.Copy("FsmActionClearUI_2", 902)), s.Act(s.Copy("FsmActionExit_2")));
        // the row's weather and time stay: the player's saved options are read only on the normal way in
        s.AddState("AcrmgInit", "InitRouteRaceEvent", s.Act(s.Copy("FsmActionRaceEventSettingsRandomization_0")),
                   s.Act(s.Copy("FsmActionRaceEventInitPlayerRaceConfiguration_0")), s.Act(s.Copy("FsmActionTrigger_1")));
        s.CopyBranch("CheckQuickStart", "AcrmgCheck", "BC_FsmActionIf_C_2",
                     ("StandardSetup", "RaceEventSetup", "CheckResumeEvent"), ("QuickStart", "StartEvent", "AcrmgInit"));
        s.Redirect("Init", "Proceed", "CheckResumeEvent", "AcrmgCheck");
        s.Redirect("CheckQuickStart", "QuickStart", "StartEvent", "AcrmgSetup");
    }

    /// Our row in the table: DefaultFreePractice's with its track and weather options.
    void AddRow(LegacyPackage t)
    {
        byte[] N(string s) => StateMachine.Name(t, s);
        static byte[] F(float v) => BitConverter.GetBytes(v);
        var row = new EventRow(t, Copied);
        byte[] d = t.GetExportData(0), v = row.Values;
        int track = v.AsSpan().IndexOf(N("TracksVariants")) + 8, weather = track + 8, end = weather + 32;
        if (v[weather] != 0x80 || v[weather + 1] != 0x17 || v[end] != 0 || v[end + 1] != 5) throw new InvalidOperationException("DefaultFreePractice's weather options are not where expected");
        byte[] preset = [0, 7, Weather, .. F(0.5f), 0];                       // type, its strength within the type, not random
        byte[] options = [0, 0x17, .. preset, .. preset, 1, 2, 0, 0, 3, .. F(Hour * 3600), 1, .. StateMachine.Int(1234), .. F(Wetness), .. F(Snow), 4];
        byte[] values = [.. v[..track], .. N(Track), .. options, .. v[end..]];
        t.SetExportData(0, [.. d[..10], .. StateMachine.Int(row.Count + 1), .. N(Row), .. row.Head, .. StateMachine.Int(values.Length), .. values, .. d[14..]]);
    }

    public override string ToString() => FormattableString.Invariant($"{Track}, {Car}, weather {Weather} at {Hour:0.00} h, wetness {Wetness:0.00}, snow {Snow:0.00}");
}
