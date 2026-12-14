// Sim Coach overlay — the SimHub plugin.
//
// What it is for: SimHub's own data has the car's speed, gear and pedals, but only Sim Coach knows
// the corner ahead, the gap to the reference lap, where the braking point is and what went wrong
// there last lap. This plugin asks Sim Coach for those values on a thread of its own, and publishes
// them to SimHub under names an overlay can use. It also puts a page in SimHub's left menu that says
// whether the whole thing is working, in plain words.
//
// The one rule that shapes the code: SimHub's data update is the recorder's path. The plugin's
// data update therefore does one counter and nothing else — no request, no reading, no text, no
// lock. Everything else happens on "Sim Coach overlay poll", at the rate the driver sets.

using GameReaderCommon;
using SimHub.Plugins;
using System;
using System.Diagnostics;
using System.Threading;
using System.Windows.Controls;
using System.Windows.Media;

namespace SimCoach
{
    [PluginDescription("Sim Coach's coaching values over SimHub, with a page that says whether they are arriving.")]
    [PluginAuthor("Sim Coach")]
    [PluginName("Sim Coach overlay")]
    public class SimCoachOverlay : IPlugin, IDataPlugin, IWPFSettingsV2
    {
        /// <summary>The driver's settings, saved by SimHub as one small file.</summary>
        public OverlaySettings Settings;

        public PluginManager PluginManager { get; set; }

        private readonly Stopwatch _clock = Stopwatch.StartNew();
        private OverlayPoller _poller;
        private OverlaySnapshot _snapshot = OverlaySnapshot.Never("the plugin has not polled yet");
        private OverlayView _view;
        private double _viewAtMs = -1;
        private long _updates;

        /// <summary>
        /// The names this plugin publishes, in one string for the page to show and for whoever
        /// writes the overlay. The tests keep this list and the attach calls below in step.
        /// </summary>
        /// <summary>
        /// How many outline dots the one map overlay has: MapDot1X … MapDot216Y. Sim Coach sends the
        /// current track's outline, so the same overlay follows whatever track the game is on.
        /// </summary>
        public const int MapDotSlots = 216;

        public const string PublishedList =
            "State, IsLive, IsBehind, Sentence, AgeSeconds, "
            + "AgeText, CoachAgeS, CoachAgeText, Schema, KeysMissing, "
            + "Note, Recording, TrackLengthM, Lap, DeltaBest, "
            + "DeltaBestText, ReferenceLabel, ReferenceLap, ReferenceTimeText, ReferenceSpeedKmh, "
            + "MapDot1X-MapDot216Y, MapLiveX, MapLiveY, MapGhostX, MapGhostY, MapGhostLap, MapGhostFinished, HasCorner, "
            + "CornerName, CornerDirection, CornerPhase, CornerToEntryM, CornerToExitM, "
            + "CornerEntryKmh, CornerSlowestKmh, CornerGear, BrakeInM, CornerNote, "
            + "GearClean, RawGear, Neutral, NeutralS, BrakeZone, GearHint, "
            + "NextCornerName, NextCornerInM, SessionLaps, SessionTimed, "
            + "TraceLive1, TraceLive2, TraceLive3, TraceLive4, TraceLive5, TraceLive6, "
            + "TraceLive7, TraceLive8, TraceLive9, TraceLive10, TraceLive11, TraceLive12, "
            + "TraceLive13, TraceLive14, TraceLive15, TraceLive16, TraceLive17, TraceLive18, "
            + "TraceRef1, TraceRef2, TraceRef3, TraceRef4, TraceRef5, TraceRef6, "
            + "TraceRef7, TraceRef8, TraceRef9, TraceRef10, TraceRef11, TraceRef12, "
            + "TraceRef13, TraceRef14, TraceRef15, TraceRef16, TraceRef17, TraceRef18";

        /// <summary>The icon in SimHub's left menu: 24 by 24, one colour, drawn here so the plugin
        /// needs no picture resource.</summary>
        private static readonly ImageSource MenuIcon = BuildIcon();

        public ImageSource PictureIcon
        {
            get { return MenuIcon; }
        }

        public string LeftMenuTitle
        {
            get { return "Sim Coach"; }
        }

        // ----------------------------------------------------------------------------------------
        // The plugin's life
        // ----------------------------------------------------------------------------------------

        public void Init(PluginManager pluginManager)
        {
            try
            {
                Settings = this.ReadCommonSettings<OverlaySettings>("OverlaySettings",
                                                                   () => new OverlaySettings());
                if (Settings == null) Settings = new OverlaySettings();

                _poller = new OverlayPoller(() => Settings, Publish, Log, NowMs);
                AttachProperties();

                this.AddAction(actionName: "PollNow", actionStart: (manager, name) => PollNow());
                this.AddAction(actionName: "OpenSimCoach", actionStart: (manager, name) => OpenSimCoach());

                _poller.Start();
                string limited;
                Log("ready: asking " + Settings.EndpointUrl + " every " + Settings.EffectivePeriodMs
                    + " ms" + (Settings.WasLimited(out limited) ? "; " + limited : ""));
            }
            catch (Exception ex)
            {
                // A plugin that fails to start must still leave a readable trace, and must not take
                // SimHub down with it.
                Log("could not start: " + ex);
            }
        }

        /// <summary>
        /// SimHub calls this about sixty times a second on the thread that feeds the recorder.
        /// The whole body is one atomic counter, which is what the page turns into "SimHub is
        /// updating 60 times a second". Nothing here may ever grow into a request, a reading, a
        /// string or a lock: the recording comes first.
        /// </summary>
        public void DataUpdate(PluginManager pluginManager, ref GameData data)
        {
            Interlocked.Increment(ref _updates);
        }

        public void End(PluginManager pluginManager)
        {
            try
            {
                // One line for the whole run: the log itself only records changes of state, so this
                // is where a drive's count of asks, answers and failures is kept.
                if (_poller != null)
                    Log("asked " + _poller.Polls + " times, " + _poller.Answers + " answers, "
                        + _poller.Failures + " failures");
                if (_poller != null) _poller.Dispose();
            }
            catch (Exception ex)
            {
                Log("the poll thread did not stop cleanly: " + ex.Message);
            }
            try
            {
                if (Settings != null) this.SaveCommonSettings("OverlaySettings", Settings);
            }
            catch (Exception ex)
            {
                Log("the settings could not be saved: " + ex.Message);
            }
        }

        public Control GetWPFSettingsControl(PluginManager pluginManager)
        {
            try
            {
                return new SettingsPage(this);
            }
            catch (Exception ex)
            {
                // A page that cannot open must say so on the page, not vanish or crash SimHub.
                Log("the page could not open: " + ex);
                // SimHub takes a Control; a TextBlock is not one, so it sits inside a ContentControl.
                return new ContentControl
                {
                    Content = new TextBlock
                    {
                        Text = "The Sim Coach page could not open: " + ex.Message,
                        TextWrapping = System.Windows.TextWrapping.Wrap,
                        Margin = new System.Windows.Thickness(8)
                    }
                };
            }
        }

        // ----------------------------------------------------------------------------------------
        // What the page and the actions use
        // ----------------------------------------------------------------------------------------

        public double NowMs()
        {
            return _clock.ElapsedTicks * (1000.0 / Stopwatch.Frequency);
        }

        /// <summary>The last answer, as the poller left it.</summary>
        public OverlaySnapshot LastAnswer
        {
            get { return Volatile.Read(ref _snapshot); }
        }

        /// <summary>The last answer, judged against the clock now: this is what the overlay shows.</summary>
        public OverlayView Current()
        {
            double now = NowMs();
            OverlayView view = Volatile.Read(ref _view);
            // A dashboard asks for twenty properties sixty times a second; one small object every
            // fifty milliseconds is enough for all of them, and the state can only change that fast
            // as far as anyone can see.
            if (view != null && now - _viewAtMs < 50) return view;
            OverlaySettings settings = Settings;
            int staleAfter = settings == null ? 2000 : settings.EffectiveStaleAfterMs;
            view = LastAnswer.View(now, staleAfter);
            _viewAtMs = now;
            Volatile.Write(ref _view, view);
            return view;
        }

        public long Polls { get { return _poller == null ? 0 : _poller.Polls; } }
        public long Answers { get { return _poller == null ? 0 : _poller.Answers; } }
        public long Failures { get { return _poller == null ? 0 : _poller.Failures; } }

        /// <summary>How many times SimHub has called the data update. The page turns it into a rate.</summary>
        public long Updates
        {
            get { return Interlocked.Read(ref _updates); }
        }

        public void PollNow()
        {
            if (_poller != null) _poller.PollNow();
        }

        public void SaveSettings()
        {
            try
            {
                if (Settings != null) this.SaveCommonSettings("OverlaySettings", Settings);
            }
            catch (Exception ex)
            {
                Log("the settings could not be saved: " + ex.Message);
            }
        }

        public void RestoreDefaults()
        {
            Settings = new OverlaySettings();
            SaveSettings();
            PollNow();
        }

        /// <summary>Sim Coach's own page, on the same PC and port as the values.</summary>
        public void OpenSimCoach()
        {
            string url = SimCoachAddress.HomeUrl(Settings == null ? SimCoachAddress.Default : Settings.EndpointUrl);
            try
            {
                Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
            }
            catch (Exception ex)
            {
                Log("could not open " + url + ": " + ex.Message);
            }
        }

        // ----------------------------------------------------------------------------------------
        // The names an overlay binds to
        // ----------------------------------------------------------------------------------------

        /// <summary>
        /// Every value this plugin publishes, attached through SimHub's own call. A property is
        /// read when a dashboard shows it, never in the data update.
        /// </summary>
        private void AttachProperties()
        {
            Attach("State", () => Current().StateWord);
            Attach("IsLive", () => Current().IsLive);
            Attach("IsBehind", () => Current().IsBehind);
            Attach("Sentence", () => Current().Sentence);
            Attach("AgeSeconds", () => Current().AgeS);
            Attach("AgeText", () => OverlayText.Since(Current().AgeS));
            Attach("CoachAgeS", () => Current().Number(Current().Values.AgeS));
            Attach("CoachAgeText", () => OverlayText.Old(Current().Number(Current().Values.AgeS)));
            Attach("Schema", () => Current().Word(Current().Values.Schema));
            Attach("KeysMissing", () => Current().IsLive ? Current().Values.Missing : "");
            Attach("Note", () => Current().IsLive ? (Current().Values.Note ?? "") : "");

            Attach("Recording", () => Current().Flag(Current().Values.Recording));
            Attach("TrackLengthM", () => Current().Number(Current().Values.TrackLengthM));
            Attach("Lap", () => Current().Whole(Current().Values.Lap));

            Attach("DeltaBest", () => Current().Number(Current().Values.ReferenceDeltaS));
            Attach("DeltaBestText", () => OverlayText.Delta(Current().Number(Current().Values.ReferenceDeltaS)));
            Attach("ReferenceLabel", () => Current().Word(Current().Values.ReferenceLabel));
            Attach("ReferenceLap", () => Current().Whole(Current().Values.ReferenceLap));
            Attach("ReferenceTimeText", () => OverlayText.LapTime(Current().Number(Current().Values.ReferenceTimeS)));
            Attach("ReferenceSpeedKmh", () => Current().Number(Current().Values.ReferenceSpeedKmh));

            // The map element binds its two dots to these four numbers and to nothing else. An unknown
            // is null here, exactly as it is in Sim Coach's answer, and the element hides the dot.
            for (int slot = 0; slot < MapDotSlots; slot++)
            {
                int index = slot;   // the loop variable is shared; each property needs its own
                string name = "MapDot" + (index + 1);
                Attach(name + "X", () => Current().Number(Current().Values.MapDotX[index]));
                Attach(name + "Y", () => Current().Number(Current().Values.MapDotY[index]));
            }
            Attach("MapLiveX", () => Current().Number(Current().Values.MapLiveX));
            Attach("MapLiveY", () => Current().Number(Current().Values.MapLiveY));
            Attach("MapGhostX", () => Current().Number(Current().Values.MapGhostX));
            Attach("MapGhostY", () => Current().Number(Current().Values.MapGhostY));
            Attach("MapGhostLap", () => Current().Whole(Current().Values.MapGhostLap));
            Attach("MapGhostFinished", () => Current().Flag(Current().Values.MapGhostFinished));

            Attach("HasCorner", () => Current().IsLive && Current().Values.CornerName != null);
            Attach("CornerName", () => Current().Word(Current().Values.CornerName));
            Attach("CornerDirection", () => Current().Word(Current().Values.CornerDirection));
            Attach("CornerPhase", () => Current().Word(Current().Values.CornerPhase));
            Attach("CornerToEntryM", () => Current().Number(Current().Values.CornerToEntryM));
            Attach("CornerToExitM", () => Current().Number(Current().Values.CornerToExitM));
            Attach("CornerEntryKmh", () => Current().Number(Current().Values.CornerEntryKmh));
            Attach("CornerSlowestKmh", () => Current().Number(Current().Values.CornerSlowestKmh));
            Attach("CornerGear", () => Current().Whole(Current().Values.CornerGear));
            Attach("BrakeInM", () => Current().Number(Current().Values.BrakeInM));
            Attach("CornerNote", () => Current().Word(Current().Values.CornerNote));

            Attach("GearClean", () => Current().Whole(Current().Values.Gear));
            Attach("RawGear", () => Current().Whole(Current().Values.RawGear));
            Attach("Neutral", () => Current().Flag(Current().Values.Neutral));
            Attach("NeutralS", () => Current().Number(Current().Values.NeutralS));
            Attach("BrakeZone", () => Current().Flag(Current().Values.BrakeZone));
            Attach("GearHint", () => Current().Whole(Current().Values.GearHint));
            Attach("NextCornerName", () => Current().Word(Current().Values.NextCornerName));
            Attach("NextCornerInM", () => Current().Number(Current().Values.NextCornerInM));

            Attach("SessionLaps", () => Current().Whole(Current().Values.SessionLaps));
            Attach("SessionTimed", () => Current().Whole(Current().Values.SessionTimed));

            // The strip's speed trace: one row per column, for the lap being driven and for the
            // reference lap. `TraceLive1` is the left of the window and `TraceLive18` the right; an
            // empty one is a column with no value, and the mark it belongs to hides itself.
            Attach("TraceLive1", () => Current().Number(Current().Values.TraceLive[0]));
            Attach("TraceLive2", () => Current().Number(Current().Values.TraceLive[1]));
            Attach("TraceLive3", () => Current().Number(Current().Values.TraceLive[2]));
            Attach("TraceLive4", () => Current().Number(Current().Values.TraceLive[3]));
            Attach("TraceLive5", () => Current().Number(Current().Values.TraceLive[4]));
            Attach("TraceLive6", () => Current().Number(Current().Values.TraceLive[5]));
            Attach("TraceLive7", () => Current().Number(Current().Values.TraceLive[6]));
            Attach("TraceLive8", () => Current().Number(Current().Values.TraceLive[7]));
            Attach("TraceLive9", () => Current().Number(Current().Values.TraceLive[8]));
            Attach("TraceLive10", () => Current().Number(Current().Values.TraceLive[9]));
            Attach("TraceLive11", () => Current().Number(Current().Values.TraceLive[10]));
            Attach("TraceLive12", () => Current().Number(Current().Values.TraceLive[11]));
            Attach("TraceLive13", () => Current().Number(Current().Values.TraceLive[12]));
            Attach("TraceLive14", () => Current().Number(Current().Values.TraceLive[13]));
            Attach("TraceLive15", () => Current().Number(Current().Values.TraceLive[14]));
            Attach("TraceLive16", () => Current().Number(Current().Values.TraceLive[15]));
            Attach("TraceLive17", () => Current().Number(Current().Values.TraceLive[16]));
            Attach("TraceLive18", () => Current().Number(Current().Values.TraceLive[17]));
            Attach("TraceRef1", () => Current().Number(Current().Values.TraceRef[0]));
            Attach("TraceRef2", () => Current().Number(Current().Values.TraceRef[1]));
            Attach("TraceRef3", () => Current().Number(Current().Values.TraceRef[2]));
            Attach("TraceRef4", () => Current().Number(Current().Values.TraceRef[3]));
            Attach("TraceRef5", () => Current().Number(Current().Values.TraceRef[4]));
            Attach("TraceRef6", () => Current().Number(Current().Values.TraceRef[5]));
            Attach("TraceRef7", () => Current().Number(Current().Values.TraceRef[6]));
            Attach("TraceRef8", () => Current().Number(Current().Values.TraceRef[7]));
            Attach("TraceRef9", () => Current().Number(Current().Values.TraceRef[8]));
            Attach("TraceRef10", () => Current().Number(Current().Values.TraceRef[9]));
            Attach("TraceRef11", () => Current().Number(Current().Values.TraceRef[10]));
            Attach("TraceRef12", () => Current().Number(Current().Values.TraceRef[11]));
            Attach("TraceRef13", () => Current().Number(Current().Values.TraceRef[12]));
            Attach("TraceRef14", () => Current().Number(Current().Values.TraceRef[13]));
            Attach("TraceRef15", () => Current().Number(Current().Values.TraceRef[14]));
            Attach("TraceRef16", () => Current().Number(Current().Values.TraceRef[15]));
            Attach("TraceRef17", () => Current().Number(Current().Values.TraceRef[16]));
            Attach("TraceRef18", () => Current().Number(Current().Values.TraceRef[17]));
        }

        private void Attach<T>(string name, Func<T> value)
        {
            try
            {
                this.AttachDelegate(name: name, valueProvider: value);
            }
            catch (Exception ex)
            {
                Log("could not publish " + name + ": " + ex.Message);
            }
        }

        // ----------------------------------------------------------------------------------------
        // Housekeeping
        // ----------------------------------------------------------------------------------------

        private void Publish(OverlaySnapshot snapshot)
        {
            Volatile.Write(ref _snapshot, snapshot);
        }

        internal void Log(string line)
        {
            try { SimHub.Logging.Current.Info("Sim Coach overlay: " + line); }
            catch (Exception) { }
        }

        private static ImageSource BuildIcon()
        {
            // A steering wheel, 24 by 24, drawn in black so it reads on SimHub's light and dark
            // menus alike. A frozen drawing: built once, shared, and never changed again.
            var pen = new Pen(Brushes.Black, 1.8)
            {
                StartLineCap = PenLineCap.Round,
                EndLineCap = PenLineCap.Round
            };
            var group = new DrawingGroup();
            group.Children.Add(new GeometryDrawing(null, pen, new EllipseGeometry(new System.Windows.Point(12, 12), 9, 9)));
            var spokes = new GeometryGroup();
            spokes.Children.Add(new LineGeometry(new System.Windows.Point(12, 12), new System.Windows.Point(6.5, 16.5)));
            spokes.Children.Add(new LineGeometry(new System.Windows.Point(12, 12), new System.Windows.Point(17.5, 16.5)));
            group.Children.Add(new GeometryDrawing(null, pen, spokes));
            group.Children.Add(new GeometryDrawing(Brushes.Black, null, new EllipseGeometry(new System.Windows.Point(12, 12), 2.1, 2.1)));
            var image = new DrawingImage(group);
            image.Freeze();
            return image;
        }
    }
}
