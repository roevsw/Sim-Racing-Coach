// Sim Coach — SimHub bridge plugin.
//
// One job: turn each of SimHub's data updates into one CONTRACT §11 datagram on 127.0.0.1:8766.
// Everything game-specific is SimHub's problem; the Python side reads canonical channel names only.
//
// Property names are read by *reflection*, deliberately. This machine cannot compile against SimHub,
// so a hard reference to `data.NewData.SpeedKmh` would be a guess that either compiles or does not,
// with no way to find out here. Reflection turns a wrong guess into an empty channel — and `hello`
// reports exactly which channels resolved, so the first rig run says what SimHub exposes.

using GameReaderCommon;
using SimHub.Plugins;
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Text;

namespace SimCoach
{
    [PluginDescription("Streams SimHub's game data to Sim Coach on 127.0.0.1:8766.")]
    [PluginAuthor("Sim Coach")]
    [PluginName("Sim Coach bridge")]
    public class SimCoachBridge : IPlugin, IDataPlugin
    {
        public const int WireVersion = 1;
        public const int DefaultPort = 8766;

        /// <summary>Canonical channel → the SimHub property names to try, in order.</summary>
        private static readonly Dictionary<string, string[]> ChannelSources = new Dictionary<string, string[]>
        {
            { "speed_kmh", new[] { "SpeedKmh" } },
            { "throttle", new[] { "Throttle" } },
            { "brake", new[] { "Brake" } },
            { "clutch", new[] { "Clutch" } },
            { "gear", new[] { "Gear" } },
            { "rpm", new[] { "Rpms", "RPM" } },
            { "max_rpm", new[] { "MaxRpm", "MaxRPM", "MaxRpms" } },
            // LOCAL FIX L5: names checked by reflection against the rig's SimHub 9.13.7
            // GameReaderCommon.StatusDataBase — Steering/SteeringValue/LapDist/LapDistance/Distance do
            // not exist there; SteeringInput and TrackPositionMeters do.
            { "steering", new[] { "SteeringInput", "Steering", "SteeringValue" } },
            { "lap_dist_m", new[] { "TrackPositionMeters", "LapDist", "LapDistance", "Distance" } },
            { "fuel_l", new[] { "Fuel", "FuelLiters" } },
            { "lat_g", new[] { "AccelerationSway" } },
            { "long_g", new[] { "AccelerationSurge" } },
            { "yaw_rate_dps", new[] { "OrientationYawVelocity" } },
            // C3 (rig 2026-11-29): native marks a lap invalid, SimHub marked all six valid. If this
            // build exposes a flag, `hello.capabilities` says so and channels.json gets
            // `lap_validity: game`; if not, the receiver records "valid" and says "unknown".
            // Deliberately no "LapInvalidated": that name would invert the meaning of the channel.
            { "lap_valid", new[] { "IsLapValid", "LapValid" } },
        };

        private UdpClient _socket;
        private IPEndPoint _target;
        // B4: a monotonic millisecond clock. DateTime.UtcNow would jump with an NTP correction and
        // the receiver would read the jump as time on track; Stopwatch is QueryPerformanceCounter.
        private readonly Stopwatch _clock = new Stopwatch();
        private double _lastHelloMs = -1000000;
        private string _helloIdentity;
        private string _lastSignature;
        private bool _pausedKnown;
        private bool _menuKnown;
        private bool _stateKnown;
        private int _sendFailures;
        private double _lastFailureMs = -1000000;
        private Dictionary<string, bool> _resolved = new Dictionary<string, bool>();
        private long _sent;

        public PluginManager PluginManager { get; set; }

        public void Init(PluginManager pluginManager)
        {
            try
            {
                _target = new IPEndPoint(IPAddress.Loopback, DefaultPort);
                _socket = new UdpClient();
                _socket.Connect(_target);          // connected UDP: no DNS, no ARP on the hot path
                _clock.Start();
                // deliberately no hello here: SimHub has not named a game yet, and a hello without a
                // game makes the receiver hold every frame (and used to open a session called
                // "unknown"). The first DataUpdate with a game sends it.
                SimHub.Logging.Current.Info("Sim Coach bridge: sending to 127.0.0.1:" + DefaultPort);
            }
            catch (Exception ex)
            {
                SimHub.Logging.Current.Error("Sim Coach bridge could not open its socket: " + ex.Message);
            }
        }

        public void End(PluginManager pluginManager)
        {
            try
            {
                if (_socket != null)
                {
                    Send("{\"v\":" + WireVersion + ",\"bye\":{}}");
                    _socket.Close();
                }
            }
            catch (Exception)
            {
                // SimHub is closing; a failed goodbye is not worth a crash in its shutdown path
            }
            _socket = null;
        }

        public void DataUpdate(PluginManager pluginManager, ref GameData data)
        {
            if (_socket == null) return;
            try
            {
                if (!data.GameRunning || data.NewData == null) return;
                object snapshot = data.NewData;
                string game = data.GameName ?? "";   // L5: GameName lives on GameData, not on NewData
                _gameName = game;
                _snapshot = snapshot;
                // B3: both frozen states live on GameData, and both must reach the receiver or a
                // pause is recorded as driving time. Reflection, for the same reason as every other
                // SimHub name here: a property this build does not have is a missing flag, not an
                // error at the rig. `out known` is what tells the two apart, and `hello` reports it.
                bool pausedKnown, menuKnown;
                bool paused = Flag(data, "GamePaused", out pausedKnown);
                bool inMenu = Flag(data, "GameInMenu", out menuKnown);
                _pausedKnown = pausedKnown;
                _menuKnown = menuKnown;
                // Going back to the pits puts AMS2 in a state of its own (4, "in the menu, clock
                // running"). SimHub's AMS2 reader has no name for it and leaves both flags above
                // false, so a car parked there was recorded as driving: 13 hours in one lap on the
                // rig, 2026-12-19. The game's own number is therefore read too, with the rule
                // `ingest/ams2/native.py` uses: anything but "playing" is not driving. A pit stop
                // made at the wheel is still "playing" and is still recorded.
                int? state = GameState(snapshot);
                _stateKnown = state != null;
                if (state != null && state.Value != GamePlaying && !paused) inMenu = true;

                // The receiver keys a session on (game, track, layout, car): a hello resent only on a
                // change of *game* would let up to a second of a new track's frames land in the old
                // session's file. The identity is therefore compared as a whole, and the hello is
                // built from the same fields it is compared on.
                string[] identity = {
                    game,
                    FirstText(Text(snapshot, "TrackName"), ReadText("TrackName")),
                    FirstText(Text(snapshot, "TrackConfig"), Text(snapshot, "TrackCode"), ReadText("TrackCode")),
                    FirstText(Text(snapshot, "CarModel"), Text(snapshot, "CarId"), ReadText("CarName")),
                    FirstText(Text(snapshot, "CarClass"), ReadText("CarClass")),
                };
                string identityKey = string.Join("\u0001", identity);

                var body = new StringBuilder(512);
                bool first = true;
                foreach (var pair in ChannelSources)
                {
                    double? value = pair.Key == "gear" ? ReadGear(snapshot) : FirstNumber(snapshot, pair.Value);
                    bool ok = !(value == null || double.IsNaN(value.Value) || double.IsInfinity(value.Value));
                    if (ok) _resolved[pair.Key] = true;                 // L5: was never filled in
                    else if (!_resolved.ContainsKey(pair.Key)) _resolved[pair.Key] = false;
                    if (!ok) continue;
                    double scaled = Scale(pair.Key, value.Value);       // B4: canonical units at source
                    if (!first) body.Append(',');
                    first = false;
                    // §11: six *significant* digits. "0.######" is six decimals, which turns
                    // 0.0713558 into 0.071356 and loses two digits on a small acceleration.
                    body.Append('"').Append(pair.Key).Append("\":")
                        .Append(scaled.ToString("G6", CultureInfo.InvariantCulture));
                }

                // hello on connect and every second, but only once the game has a name; a change of
                // game resends it immediately instead of waiting out the second. Sent after the loop
                // above so the very first hello already reports the resolved channels.
                if (!string.IsNullOrEmpty(game) &&
                    (identityKey != _helloIdentity || ElapsedMs() - _lastHelloMs >= 1000))
                    SendHello(identity, identityKey);

                // world position, if this SimHub version exposes it (vector struct: read X/Y/Z by name)
                double?[] position = ReadVector(snapshot, "CarCoordinates");
                string[] axes = { "x_m", "y_m", "z_m" };
                for (int i = 0; i < 3; i++)
                {
                    if (position[i] == null) continue;
                    if (!first) body.Append(',');
                    first = false;
                    body.Append('"').Append(axes[i]).Append("\":")
                        .Append(position[i].Value.ToString("0.###", CultureInfo.InvariantCulture));
                }

                int lap = ReadLap(snapshot);
                // B6: SimHub calls DataUpdate at 60 Hz while the game updates ~45 times a second, so
                // 14 % of the datagrams repeat the previous one exactly. The pause flags are part of
                // the signature, so an unpause is always sent even when the car has not moved.
                string signature = body.ToString() + "|" + lap + "|" + (paused ? 1 : 0) + (inMenu ? 1 : 0);
                // NOTE: the once-a-second hello above must stay *above* this return. A stationary
                // car (a menu, the pit box, a pause) sends no frame at all, and the hello is then the
                // only datagram keeping the receiver's 1.5 s dropout timer quiet.
                if (signature == _lastSignature) return;
                _lastSignature = signature;

                var json = new StringBuilder(body.Length + 96);
                json.Append("{\"v\":").Append(WireVersion)
                    .Append(",\"t\":").Append(ElapsedMs().ToString("0.###", CultureInfo.InvariantCulture))
                    .Append(",\"paused\":").Append(paused ? "true" : "false")
                    .Append(",\"in_menu\":").Append(inMenu ? "true" : "false")
                    .Append(",\"s\":{").Append(body).Append('}');
                if (lap >= 0) json.Append(",\"lap\":").Append(lap);
                json.Append('}');
                Send(json.ToString());
            }
            catch (Exception)
            {
                // DataUpdate is on SimHub's critical path: never let one bad frame reach its caller
            }
        }

        private static int ReadLap(object snapshot)
        {
            double? lap = FirstNumber(snapshot, new[] { "CurrentLap", "LapNumber" });
            if (lap == null || lap.Value < 0) return -1;
            return (int)lap.Value;
        }

        /// <summary>B4: SimHub's unit → the contract's, applied here and declared in `hello`.</summary>
        private static double Scale(string channel, double value)
        {
            switch (channel)
            {
                case "throttle":
                case "brake":
                case "clutch":                 // SimHub percentage; the rig did not compare clutch
                    return value / 100.0;
                case "lat_g":                  // AccelerationSway: m/s², sign already correct
                    return value / 9.81;
                case "long_g":                 // AccelerationSurge: m/s² and inverted
                    return value / -9.81;
                default:
                    return value;              // speed, rpm, steering, distances, gears, yaw
            }
        }

        /// <summary>B5: SimHub's <c>Gear</c> is text — "N", "R", "1"…"6". The contract wants a number.</summary>
        private static double? ReadGear(object snapshot)
        {
            string text = Text(snapshot, "Gear");
            if (!string.IsNullOrEmpty(text))
            {
                string folded = text.Trim().ToUpperInvariant();
                if (folded == "N") return 0;
                if (folded == "R") return -1;
                double parsed;
                if (double.TryParse(folded, NumberStyles.Float, CultureInfo.InvariantCulture, out parsed))
                    return parsed;
            }
            return FirstNumber(snapshot, new[] { "Gear" });   // a build that already sends a number
        }

        /// <summary>A boolean SimHub property; `known` says whether this build exposes it at all.</summary>
        private static bool Flag(object source, string name, out bool known)
        {
            known = false;
            if (source == null) return false;
            PropertyInfo property = source.GetType().GetProperty(name, BindingFlags.Public | BindingFlags.Instance);
            if (property == null) return false;
            object raw = property.GetValue(source, null);
            if (raw == null) return false;
            if (raw is bool) { known = true; return (bool)raw; }
            try { known = true; return Convert.ToBoolean(raw, CultureInfo.InvariantCulture); }
            catch (Exception) { return false; }
        }

        /// <summary>`GAME_INGAME_PLAYING`: the same number in every game of this family.</summary>
        private const int GamePlaying = 2;

        private static Type _rawType;
        private static FieldInfo _rawState;

        /// <summary>
        /// The game's own state number (`mGameState`: AMS2 and the Project CARS games), read from the
        /// raw data behind this very snapshot. Null for a game that has no such field: its two SimHub
        /// flags then decide alone, as before.
        /// </summary>
        private static int? GameState(object snapshot)
        {
            try
            {
                var status = snapshot as StatusDataBase;
                object raw = status == null ? null : status.GetRawDataObject();
                if (raw == null) return null;
                Type type = raw.GetType();
                if (type != _rawType)          // looked up once per game, not sixty times a second
                {
                    _rawState = type.GetField("mGameState", BindingFlags.Public | BindingFlags.Instance);
                    _rawType = type;
                }
                if (_rawState == null) return null;
                return Convert.ToInt32(_rawState.GetValue(raw), CultureInfo.InvariantCulture);
            }
            catch (Exception) { return null; }
        }

        /// <summary>Milliseconds with sub-millisecond resolution, from the monotonic Stopwatch.</summary>
        private double ElapsedMs()
        {
            // never `ElapsedMilliseconds`: two updates inside one millisecond would carry the same
            // `t`, and the receiver would drop the second as a duplicate (§4 A8)
            return _clock.ElapsedTicks * (1000.0 / Stopwatch.Frequency);
        }

        private static double? FirstNumber(object source, string[] names)
        {
            foreach (string name in names)
            {
                double? value = Number(source, name);
                if (value != null) return value;
            }
            return null;
        }

        private static double? Number(object source, string name)
        {
            if (source == null) return null;
            PropertyInfo property = source.GetType().GetProperty(name, BindingFlags.Public | BindingFlags.Instance);
            if (property == null) return null;
            object raw = property.GetValue(source, null);
            if (raw == null) return null;
            try { return Convert.ToDouble(raw, CultureInfo.InvariantCulture); }
            catch (Exception) { return null; }
        }

        private static double?[] ReadVector(object source, string name)
        {
            var values = new double?[3];
            if (source == null) return values;
            PropertyInfo property = source.GetType().GetProperty(name, BindingFlags.Public | BindingFlags.Instance);
            if (property == null) return values;
            object vector = property.GetValue(source, null);
            if (vector == null) return values;
            values[0] = Number(vector, "X");
            values[1] = Number(vector, "Y");
            values[2] = Number(vector, "Z");
            return values;
        }

        private void SendHello(string[] identity, string identityKey)
        {
            _lastHelloMs = ElapsedMs();
            _helloIdentity = identityKey;
            _lastSignature = null;             // the first frame after a hello is always sent
            var json = new StringBuilder(512);
            json.Append("{\"v\":").Append(WireVersion).Append(",\"hello\":{");
            // L5: the identity is read from the objects SimHub hands DataUpdate (names verified on the
            // rig); `identity` is the same array the resend decision compares.
            json.Append("\"game\":\"").Append(Escape(identity[0])).Append('"');
            AppendText(json, "track", identity[1]);
            AppendText(json, "layout", identity[2]);
            AppendText(json, "car", identity[3]);
            AppendText(json, "car_class", identity[4]);
            double? length = Number(_snapshot, "TrackLength");
            if (length != null && length.Value > 0)
                json.Append(",\"track_length_m\":").Append(length.Value.ToString("0.###", CultureInfo.InvariantCulture));
            json.Append(",\"hz\":60");
            // B3 evidence: without this the rig cannot tell "the game is not paused" from "this
            // SimHub build has no GamePaused property" — the exact silent failure reflection is
            // meant to expose. Additive; an older receiver ignores the key.
            json.Append(",\"flags\":{\"paused\":").Append(_pausedKnown ? "true" : "false")
                .Append(",\"in_menu\":").Append(_menuKnown ? "true" : "false")
                .Append(",\"game_state\":").Append(_stateKnown ? "true" : "false").Append('}');
            // B4: what the numbers in `s` mean. Without this key the receiver normalises raw SimHub
            // values, which is what every build before v0.1.29 needs.
            json.Append(",\"units\":\"canonical\"");
            json.Append(",\"capabilities\":{");
            bool first = true;
            foreach (var pair in ChannelSources)
            {
                bool present = _resolved.ContainsKey(pair.Key) && _resolved[pair.Key];
                if (!first) json.Append(',');
                first = false;
                json.Append('"').Append(pair.Key).Append("\":").Append(present ? "true" : "false");
            }
            json.Append("}}}");
            Send(json.ToString());
        }

        private string _gameName;
        private object _snapshot;

        private static string Text(object source, string name)
        {
            if (source == null) return null;
            PropertyInfo property = source.GetType().GetProperty(name, BindingFlags.Public | BindingFlags.Instance);
            if (property == null) return null;
            object raw = property.GetValue(source, null);
            return raw == null ? null : Convert.ToString(raw, CultureInfo.InvariantCulture);
        }

        private static string FirstText(params string[] values)
        {
            foreach (string value in values) if (!string.IsNullOrEmpty(value)) return value;
            return "";
        }

        private string ReadText(string key)
        {
            try
            {
                if (PluginManager == null) return "";
                object value = PluginManager.GetPropertyValue("DataCorePlugin.GameData." + key);
                return value == null ? "" : Convert.ToString(value, CultureInfo.InvariantCulture);
            }
            catch (Exception) { return ""; }
        }

        private static void AppendText(StringBuilder json, string key, string value)
        {
            if (string.IsNullOrEmpty(value)) return;
            json.Append(",\"").Append(key).Append("\":\"").Append(Escape(value)).Append('"');
        }

        private static string Escape(string value)
        {
            if (string.IsNullOrEmpty(value)) return "";
            var builder = new StringBuilder(value.Length + 8);
            foreach (char c in value)
            {
                if (c == '"' || c == '\\') builder.Append('\\').Append(c);
                else if (c < ' ') builder.Append(' ');
                else builder.Append(c);
            }
            return builder.ToString();
        }

        private void Send(string payload)
        {
            if (_socket == null) return;
            try
            {
                byte[] bytes = Encoding.UTF8.GetBytes(payload);
                if (bytes.Length > 8192) return;           // CONTRACT §11: 8 KiB, not 1400
                _socket.Send(bytes, bytes.Length);
                _sent++;
            }
            catch (Exception ex)
            {
                // A send to a port nobody listens on surfaces as WSAECONNRESET on Windows, and an
                // `End` racing `DataUpdate` throws here too. A broken socket that looks healthy is
                // the worst failure mode this plugin has, so count it and say so once every 5 s.
                _sendFailures++;
                if (ElapsedMs() - _lastFailureMs >= 5000)
                {
                    _lastFailureMs = ElapsedMs();
                    SimHub.Logging.Current.Error("Sim Coach bridge: send failed (" + _sendFailures +
                                                 " so far): " + ex.Message);
                }
            }
        }
    }
}
