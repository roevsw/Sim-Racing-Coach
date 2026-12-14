// Sim Coach overlay — the values only Sim Coach knows, as the plugin receives them.
//
// The reply is Sim Coach's, not this plugin's: the names and the nesting below are Sim Coach's
// contract (GET /api/overlay/state, schema "simcoach.overlay/1"). Every name this plugin reads is
// listed here, once, with the path it sits at, and the page names every path it expected and did not
// find — so a change on the Sim Coach side is one line here and one look at the page, not a hunt.
//
// Nothing is ever given a made-up default: an absent value, a null and an unreadable value all become
// "unknown", and the overlay says so.

using System;
using System.Collections.Generic;
using System.Globalization;

namespace SimCoach
{
    /// <summary>What one reply from Sim Coach said. Immutable once built.</summary>
    public sealed class CoachValues
    {
        /// <summary>An empty reply: every value unknown, which is what "not answering" looks like.</summary>
        public static readonly CoachValues Nothing = new CoachValues();

        // The reply as a whole.
        public bool? Ready;
        public string Schema;
        public double? AgeS;              // how old Sim Coach's own values are, in seconds
        public bool? Stale;               // Sim Coach says its values are behind
        public string Note;               // Sim Coach's own sentence when it has nothing
        public bool? Recording;           // source.recording
        public double? TrackLengthM;

        // The lap and the reference it is measured against.
        public int? Lap;
        public double? LapDistM;
        public double? ReferenceDeltaS;   // ahead is negative, as Sim Coach sends it
        public string ReferenceLabel;
        public int? ReferenceLap;
        public double? ReferenceTimeS;
        public double? ReferenceSpeedKmh;  // the reference lap's speed at the car's own metre

        // The map: where the car and the ghost are, in the map element's own pixels. Sim Coach works
        // these out from SimHub's own track file (core/map_view.py); the plugin only carries them,
        // because no formula in a dashboard can look a position up in an outline of 12 696 points.
        public double?[] MapDotX = new double?[SimCoachOverlay.MapDotSlots];
        public double?[] MapDotY = new double?[SimCoachOverlay.MapDotSlots];
        public double? MapLiveX;
        public double? MapLiveY;
        public double? MapGhostX;
        public double? MapGhostY;
        public int? MapGhostLap;
        public bool? MapGhostFinished;

        // The corner being approached or driven.
        public string CornerName;
        public string CornerDirection;
        public string CornerPhase;        // "approach" or "corner"
        public double? CornerToEntryM;    // negative once inside the corner
        public double? CornerToExitM;
        public double? CornerEntryKmh;
        public double? CornerSlowestKmh;
        public int? CornerGear;
        public double? BrakePointM;       // where the reference brakes, in track metres
        public string CornerNote;

        // The car: the gear Sim Coach believes it is in, with shift cuts filled, and the neutral
        // finding the live page's rule makes — never the raw 0 that AMS2 reports between gears.
        public int? Gear;
        public int? RawGear;
        public bool? Neutral;
        public double? NeutralS;
        public bool? BrakeZone;
        public int? GearHint;

        // The strip's speed trace: one pixel row per column, the lap being driven in `TraceLive` and the
        // reference lap in `TraceRef`, or null in a column that has no value there — a column ahead of
        // the car has no speed of this lap's yet, and neither line has one past the end of a lap. Each
        // number is the row of that column's mark inside the strip's trace box; nothing here decides
        // where a mark goes, it only carries the pixel Sim Coach worked out.
        public const int TraceColumns = 18;
        public double?[] TraceLive = new double?[TraceColumns];
        public double?[] TraceRef = new double?[TraceColumns];

        // What comes after it.
        public string NextCornerName;
        public double? NextCornerInM;

        // The session.
        public int? SessionLaps;
        public int? SessionTimed;

        /// <summary>The names this reply did not carry, in the reply's own words, dotted by path.</summary>
        public string Missing = "";

        /// <summary>The names the reply did carry, for the page.</summary>
        public string Keys = "";

        /// <summary>True when Sim Coach says it is recording.</summary>
        public bool IsRecording
        {
            get { return Recording == true; }
        }

        /// <summary>True when Sim Coach says its own values are behind.</summary>
        public bool IsBehind
        {
            get { return Stale == true; }
        }

        /// <summary>
        /// Metres from the car to the reference's braking point, negative once past it. The one value
        /// this plugin works out itself: two numbers Sim Coach sends, subtracted, because an overlay
        /// cannot subtract a track position from a car position. Unknown unless both are known.
        /// </summary>
        public double? BrakeInM
        {
            get
            {
                if (BrakePointM == null || LapDistM == null) return null;
                return BrakePointM.Value - LapDistM.Value;
            }
        }

        /// <summary>
        /// Read one reply. Throws <see cref="FormatException"/> when the text is not a JSON object,
        /// which the caller reports in plain words instead of guessing.
        /// </summary>
        public static CoachValues Read(string text)
        {
            object node = OverlayJson.Read(text);
            var top = OverlayJson.AsObject(node);
            if (top == null)
                throw new FormatException("the reply was not a table of values");

            var values = new CoachValues();
            var missing = new List<string>();

            var root = new Source(top, "", missing);
            var source = new Source(OverlayJson.Table(top, "source"), "source.", missing);
            var lap = new Source(OverlayJson.Table(top, "lap"), "lap.", missing);
            var reference = new Source(OverlayJson.Table(top, "reference"), "reference.", missing);
            var cornerTable = OverlayJson.Table(top, "corner");
            var corner = new Source(cornerTable, "corner.", missing);
            var reference2 = new Source(OverlayJson.Table(cornerTable, "reference"), "corner.reference.", missing);
            var car = new Source(OverlayJson.Table(top, "car"), "car.", missing);
            var next = new Source(OverlayJson.Table(top, "next"), "next.", missing);
            var session = new Source(OverlayJson.Table(top, "session"), "session.", missing);

            values.Ready = root.Flag("ready");
            values.Schema = root.Text("schema");
            values.AgeS = root.Number("age_s");
            values.Stale = root.Flag("stale");
            values.Note = root.Text("note");
            values.Recording = source.Flag("recording");
            // Sim Coach carries the track length at the top level and under "where"; a value that is
            // there but null is not a reason to look in the other place, and certainly not to call it
            // missing.
            if (OverlayJson.Has(top, null, "track_length_m"))
            {
                values.TrackLengthM = root.Number("track_length_m");
            }
            else
            {
                var where = new Source(OverlayJson.Table(top, "where"), "where.", missing);
                values.TrackLengthM = where.Number("track_length_m");
            }

            values.Lap = lap.Whole("n");
            values.LapDistM = lap.Number("dist_m");
            values.ReferenceDeltaS = reference.Number("delta_s");
            values.ReferenceLabel = reference.Text("label");
            values.ReferenceLap = reference.Whole("lap");
            values.ReferenceTimeS = reference.Number("time_s");
            values.ReferenceSpeedKmh = reference.Number("speed_here_kmh");

            var mapTable = OverlayJson.Table(top, "map");
            var map = new Source(mapTable, "map.", missing);
            var mapLive = new Source(OverlayJson.Table(mapTable, "live"), "map.live.", missing);
            var mapGhost = new Source(OverlayJson.Table(mapTable, "ghost"), "map.ghost.", missing);
            // the current track's outline, "x,y x,y ...": one map overlay follows whatever track the
            // game is on, and a slot the track does not need stays empty (null), so its dot is hidden
            string dots = OverlayJson.Text(OverlayJson.Find(top, mapTable, "dots"));
            if (!string.IsNullOrEmpty(dots))
            {
                string[] pairs = dots.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries);
                for (int i = 0; i < pairs.Length && i < SimCoachOverlay.MapDotSlots; i++)
                {
                    string[] xy = pairs[i].Split(',');
                    double x, y;
                    if (xy.Length == 2
                        && double.TryParse(xy[0], NumberStyles.Float, CultureInfo.InvariantCulture, out x)
                        && double.TryParse(xy[1], NumberStyles.Float, CultureInfo.InvariantCulture, out y))
                    {
                        values.MapDotX[i] = x;
                        values.MapDotY[i] = y;
                    }
                }
            }
            values.MapLiveX = mapLive.Number("x");
            values.MapLiveY = mapLive.Number("y");
            values.MapGhostX = mapGhost.Number("x");
            values.MapGhostY = mapGhost.Number("y");
            values.MapGhostLap = mapGhost.Whole("lap");
            values.MapGhostFinished = map.Flag("ghost_finished");

            values.CornerName = corner.Text("name");
            values.CornerDirection = corner.Text("direction");
            values.CornerPhase = corner.Text("phase");
            values.CornerToEntryM = corner.Number("to_entry_m");
            values.CornerToExitM = corner.Number("to_exit_m");
            values.CornerNote = corner.Text("note");
            values.Gear = car.Whole("gear");
            values.RawGear = car.Whole("raw_gear");
            values.Neutral = car.Flag("neutral");
            values.NeutralS = car.Number("neutral_s");
            values.BrakeZone = car.Flag("brake_zone");
            values.GearHint = car.Whole("gear_hint");
            values.CornerEntryKmh = reference2.Number("entry_kmh");
            values.CornerSlowestKmh = reference2.Number("slowest_kmh");
            values.CornerGear = reference2.Whole("gear");
            values.BrakePointM = reference2.Number("brake_m");

            values.NextCornerName = next.Text("name");
            values.NextCornerInM = next.Number("to_entry_m");

            var trace = new Source(OverlayJson.Table(top, "trace"), "trace.", missing);
            values.TraceLive = trace.Numbers("live_", TraceColumns);
            values.TraceRef = trace.Numbers("ref_", TraceColumns);

            values.SessionLaps = session.Whole("laps");
            values.SessionTimed = session.Whole("timed");

            values.Missing = string.Join(", ", missing);
            values.Keys = OverlayJson.NameList(top);
            return values;
        }

        /// <summary>Reads names out of one object of the reply and remembers what was not there.</summary>
        private sealed class Source
        {
            private readonly Dictionary<string, object> _table;
            private readonly string _prefix;
            private readonly List<string> _missing;
            private readonly bool _absent;

            public Source(Dictionary<string, object> table, string prefix, List<string> missing)
            {
                _table = table;
                _prefix = prefix;
                _missing = missing;
                _absent = table == null && prefix.Length > 0;
                // A whole table that is not there is one thing to report, not one per field.
                if (_absent) _missing.Add(prefix.TrimEnd('.'));
            }

            public double? Number(string name)
            {
                return OverlayJson.Number(Pick(name));
            }

            public int? Whole(string name)
            {
                return OverlayJson.Whole(Pick(name));
            }

            public bool? Flag(string name)
            {
                return OverlayJson.Flag(Pick(name));
            }

            public string Text(string name)
            {
                return OverlayJson.Text(Pick(name));
            }

            /// <summary>
            /// A numbered run of values: <c>live_1</c> to <c>live_18</c>, as one table.
            /// </summary>
            /// <remarks>
            /// Eighteen of anything is a table and not eighteen names, so the strip's trace is read in
            /// one call and carried as an array. Every column still goes through <see cref="Pick"/>,
            /// which is what reports a column Sim Coach did not send: the page then says
            /// <c>trace.live_7</c> rather than only that the trace is incomplete. A reply with no
            /// <c>trace</c> object at all reports the block once, as every other block does.
            /// </remarks>
            public double?[] Numbers(string prefix, int count)
            {
                var values = new double?[count];
                for (int index = 0; index < count; index++)
                {
                    values[index] = Number(prefix
                        + (index + 1).ToString(System.Globalization.CultureInfo.InvariantCulture));
                }
                return values;
            }

            private object Pick(string name)
            {
                if (_table == null)
                {
                    if (!_absent) _missing.Add(_prefix + name);
                    return null;
                }
                object raw;
                if (_table.TryGetValue(name, out raw)) return raw;   // present, even when its value is null
                _missing.Add(_prefix + name);                        // absent: the only thing called missing
                return null;
            }
        }
    }
}
