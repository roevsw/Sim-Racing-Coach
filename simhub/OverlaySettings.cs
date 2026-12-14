// Sim Coach overlay — the settings the driver changes on the SimHub page.
//
// Saved as one small JSON file through SimHub's own settings storage, in the same way as SimHub's
// sample plugin. Every field has a value that works untouched, so a first run needs no typing; the
// page shows the effective numbers after it has limited them (a period outside the accepted range
// is brought back into it, and the page says which value it used).

using System;

namespace SimCoach
{
    /// <summary>Plain fields, because that is what SimHub's settings storage serialises.</summary>
    public class OverlaySettings
    {
        /// <summary>Ask Sim Coach for its values at all.</summary>
        public bool Enabled = true;

        /// <summary>The read-only address Sim Coach serves the overlay values on.</summary>
        public string EndpointUrl = SimCoachAddress.Default;

        /// <summary>How often to ask, in milliseconds.</summary>
        public int PeriodMs = 250;

        /// <summary>After how long without an answer the overlay must say the values are stale.</summary>
        public int StaleAfterMs = 2000;

        /// <summary>The shortest period the plugin will use.</summary>
        public const int MinPeriodMs = 200;

        /// <summary>The longest period the plugin will use: four values a second is plenty for a
        /// coach that speaks about the next corner, and it keeps the cost of one drive tiny.</summary>
        public const int MaxPeriodMs = 5000;

        public const int MinStaleMs = 500;
        public const int MaxStaleMs = 30000;

        /// <summary>The period this run actually uses.</summary>
        public int EffectivePeriodMs
        {
            get { return Limit(PeriodMs, MinPeriodMs, MaxPeriodMs, 250); }
        }

        public int EffectiveStaleAfterMs
        {
            get { return Limit(StaleAfterMs, MinStaleMs, MaxStaleMs, 2000); }
        }

        /// <summary>
        /// The longest one request waits for an answer, in milliseconds, whatever the period is.
        /// </summary>
        /// <remarks>
        /// The first build made this the shorter of the period and 1000 ms, which at the default
        /// period is 250 ms — so the deadline and the gap between polls were the same number, and
        /// the rig's log has it timing out on answers while Sim Coach was answering (six lines
        /// between 18:47 and 19:01 on 2026-12-13). An answer that arrives in 2–4 ms leaves no room
        /// in 250 ms for a machine that is busy writing a frame or for Windows to schedule this
        /// thread; a second does, and a second is still shorter than the 2000 ms after which the
        /// values are called stale, so one late answer cannot by itself blank the overlay.
        /// </remarks>
        public const int AnswerTimeoutMs = 1000;

        /// <summary>The wait a request uses. A property rather than a field so the page can print it.</summary>
        public int RequestTimeoutMs
        {
            get { return AnswerTimeoutMs; }
        }

        /// <summary>True when the period or the stale limit had to be changed to be used.</summary>
        public bool WasLimited(out string what)
        {
            what = null;
            if (PeriodMs != EffectivePeriodMs)
                what = "the period was set to " + EffectivePeriodMs + " ms, because it has to be "
                       + "between " + MinPeriodMs + " and " + MaxPeriodMs + " ms";
            else if (StaleAfterMs != EffectiveStaleAfterMs)
                what = "the stale limit was set to " + EffectiveStaleAfterMs + " ms, because it has "
                       + "to be between " + MinStaleMs + " and " + MaxStaleMs + " ms";
            return what != null;
        }

        private static int Limit(int value, int low, int high, int fallback)
        {
            if (value < low) return low;
            if (value > high) return high;
            return value == 0 ? fallback : value;
        }

        public OverlaySettings Copy()
        {
            var copy = new OverlaySettings();
            copy.Enabled = Enabled;
            copy.EndpointUrl = EndpointUrl;
            copy.PeriodMs = PeriodMs;
            copy.StaleAfterMs = StaleAfterMs;
            return copy;
        }
    }
}
