// Sim Coach overlay — the page in SimHub's left menu.
//
// Two jobs: let the driver set the address and the rate, and say plainly whether Sim Coach is
// answering. The diagnostics are not decoration: on the rig they are what tells a wrong address, a
// closed Sim Coach and a reply this plugin cannot read apart, without opening a log file.
//
// The page reads the plugin's last answer and never makes a request itself, so opening it cannot
// delay SimHub. Everything it shows is refreshed by a timer that stops when the page is closed.

using System;
using System.Collections.Generic;
using System.Globalization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;

namespace SimCoach
{
    public partial class SettingsPage : UserControl
    {
        private readonly SimCoachOverlay _plugin;
        private readonly DispatcherTimer _timer;
        private long _lastUpdates;
        private double _lastUpdatesAtMs = -1;

        public SimCoachOverlay Plugin
        {
            get { return _plugin; }
        }

        /// <summary>Used by the designer only; the plugin always passes itself.</summary>
        public SettingsPage()
        {
            InitializeComponent();
        }

        public SettingsPage(SimCoachOverlay plugin) : this()
        {
            _plugin = plugin;
            _timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(500) };
            _timer.Tick += (sender, args) => Refresh();
            Loaded += OnLoaded;
            Unloaded += OnUnloaded;
            if (_plugin != null)
            {
                ShowSettings();
                Refresh();
            }
        }

        private void OnLoaded(object sender, RoutedEventArgs e)
        {
            if (_plugin == null) return;
            ShowSettings();
            Refresh();
            if (_timer != null) _timer.Start();
        }

        private void OnUnloaded(object sender, RoutedEventArgs e)
        {
            if (_timer != null) _timer.Stop();
        }

        // ------------------------------------------------------------------------------------------
        // The settings
        // ------------------------------------------------------------------------------------------

        private void ShowSettings()
        {
            OverlaySettings settings = _plugin.Settings;
            if (settings == null) return;
            EnabledBox.IsChecked = settings.Enabled;
            AddressBox.Text = settings.EndpointUrl ?? SimCoachAddress.Default;
            PeriodBox.Text = settings.EffectivePeriodMs.ToString(CultureInfo.InvariantCulture);
            StaleBox.Text = settings.EffectiveStaleAfterMs.ToString(CultureInfo.InvariantCulture);
            string limited;
            LimitLine.Text = settings.WasLimited(out limited)
                ? "Sim Coach is using " + limited + "."
                : "";
            NoteLine.Text = "";
            ShowNames();
        }

        /// <summary>Takes the page's values into the settings. False when one of them cannot be used.</summary>
        private bool ApplySettings()
        {
            OverlaySettings settings = _plugin.Settings;
            if (settings == null) return false;
            settings.Enabled = EnabledBox.IsChecked == true;

            string address = (AddressBox.Text ?? "").Trim();
            Uri parsed;
            string why;
            if (!SimCoachAddress.TryRead(address, out parsed, out why))
            {
                NoteLine.Text = "That address cannot be used: " + why + ". The previous one is still in use.";
                return false;
            }
            settings.EndpointUrl = address;

            int period;
            if (!int.TryParse((PeriodBox.Text ?? "").Trim(), NumberStyles.Integer,
                              CultureInfo.InvariantCulture, out period))
            {
                NoteLine.Text = "The period has to be a whole number of milliseconds.";
                return false;
            }
            settings.PeriodMs = period;

            int stale;
            if (!int.TryParse((StaleBox.Text ?? "").Trim(), NumberStyles.Integer,
                              CultureInfo.InvariantCulture, out stale))
            {
                NoteLine.Text = "The stale limit has to be a whole number of milliseconds.";
                return false;
            }
            settings.StaleAfterMs = stale;

            string limited;
            LimitLine.Text = settings.WasLimited(out limited)
                ? "Sim Coach is using " + limited + "."
                : "";
            NoteLine.Text = "";
            return true;
        }

        private void AnySetting_Clicked(object sender, RoutedEventArgs e)
        {
            if (_plugin == null) return;
            ApplySettings();
            Refresh();
        }

        private void Save_Click(object sender, RoutedEventArgs e)
        {
            if (_plugin == null) return;
            if (!ApplySettings()) return;
            _plugin.SaveSettings();
            NoteLine.Text = "Saved. SimHub keeps these settings with the plugin.";
            Refresh();
        }

        private void PollNow_Click(object sender, RoutedEventArgs e)
        {
            if (_plugin == null) return;
            ApplySettings();
            _plugin.PollNow();
            NoteLine.Text = "Asked. The answer appears here within a second.";
            Refresh();
        }

        private void Defaults_Click(object sender, RoutedEventArgs e)
        {
            if (_plugin == null) return;
            _plugin.RestoreDefaults();
            ShowSettings();
            NoteLine.Text = "The defaults are back and have been saved.";
            Refresh();
        }

        // ------------------------------------------------------------------------------------------
        // What is happening now
        // ------------------------------------------------------------------------------------------

        private void Refresh()
        {
            if (_plugin == null) return;
            OverlayView view = _plugin.Current();
            OverlaySnapshot last = _plugin.LastAnswer;
            OverlaySettings settings = _plugin.Settings;

            StateLine.Text = Headline(view);
            AddressLine.Text = settings == null
                ? ""
                : "Asking " + settings.EndpointUrl + " every " + settings.EffectivePeriodMs
                  + " ms, waiting up to " + settings.RequestTimeoutMs
                  + " ms for each answer, and calling the values stale after "
                  + settings.EffectiveStaleAfterMs + " ms.";
            AgeLine.Text = "Last answer: " + OverlayText.Since(view.AgeS)
                           + ".  SimHub data updates: " + UpdateRate() + " per second.";
            CountLine.Text = "Asked " + _plugin.Polls + " times, " + _plugin.Answers + " answers, "
                             + _plugin.Failures + " failures. The last request and reading took "
                             + last.PollMs.ToString("0.0", CultureInfo.InvariantCulture) + " ms.";
            VersionLine.Text = string.IsNullOrEmpty(last.Values.Schema)
                ? "Sim Coach has not said which shape of values it serves."
                : "Values: " + last.Values.Schema + ".";
            KeysLine.Text = string.IsNullOrEmpty(last.Values.Keys)
                ? "The last reply carried no names."
                : "The last reply carried: " + last.Values.Keys + ".";
            // A block Sim Coach sends as null and a block it does not send at all read the same here,
            // and both mean one thing to the driver: no value yet. "Did not send" was wrong for the
            // first of those and sent the rig looking for a missing field that was not missing.
            MissingLine.Text = !view.IsLive || string.IsNullOrEmpty(last.Values.Missing)
                ? ""
                : "Sim Coach has no value yet for: " + last.Values.Missing
                  + ". Those elements say they are unknown.";
            ReasonLine.Text = string.IsNullOrEmpty(last.Reason) ? "" : "What this machine said: " + last.Reason;
            if (ReplyBox.Text != last.Reply) ReplyBox.Text = last.Reply;
        }

        private string Headline(OverlayView view)
        {
            switch (view.State)
            {
                case OverlayState.Live:
                    return view.Values.IsRecording
                        ? "Sim Coach is answering, the game is running and it is recording."
                        : "Sim Coach is answering, but it is not recording: the game is off or it has "
                          + "not seen it yet.";
                case OverlayState.Stale:
                    return view.Sentence + ". The overlay shows nothing rather than an old number.";
                case OverlayState.NotRunning:
                    return "Sim Coach is not running, or nothing is listening at that address. Start "
                           + "Sim Coach, then SimHub, then the game.";
                case OverlayState.Error:
                    return "Sim Coach answered, but the overlay cannot read the answer. The reason is "
                           + "below; the whole reply is in the box.";
                default:
                    return "The Sim Coach values are switched off for this overlay.";
            }
        }

        /// <summary>SimHub's data update rate, measured between two draws of this page.</summary>
        private string UpdateRate()
        {
            double now = _plugin.NowMs();
            long updates = _plugin.Updates;
            string rate = "unknown";
            if (_lastUpdatesAtMs >= 0)
            {
                double seconds = (now - _lastUpdatesAtMs) / 1000.0;
                if (seconds > 0.05)
                    rate = ((updates - _lastUpdates) / seconds).ToString("0.0", CultureInfo.InvariantCulture);
            }
            _lastUpdates = updates;
            _lastUpdatesAtMs = now;
            return rate;
        }

        /// <summary>
        /// The names SimHub itself is holding for this plugin. Asking SimHub is better than
        /// repeating a guess at the prefix, and an empty list is a fact the driver should see.
        /// </summary>
        private void ShowNames()
        {
            NamesBox.Text = SimCoachOverlay.PublishedList;
            string found;
            try
            {
                List<string> names = _plugin.PluginManager == null
                    ? null
                    : _plugin.PluginManager.GetAllPropertiesNames();
                if (names == null)
                {
                    found = "SimHub did not list any properties.";
                }
                else
                {
                    var mine = new List<string>();
                    foreach (string name in names)
                        if (name != null && name.IndexOf("SimCoachOverlay", StringComparison.OrdinalIgnoreCase) >= 0)
                            mine.Add(name);
                    found = mine.Count == 0
                        ? "SimHub is not listing them yet (it lists a plugin's properties after they are first asked for)."
                        : "SimHub is holding them as: " + string.Join(", ", mine.ToArray());
                }
            }
            catch (Exception ex)
            {
                found = "SimHub's list of properties could not be read: " + ex.Message;
            }
            FoundBox.Text = found;
        }
    }
}
