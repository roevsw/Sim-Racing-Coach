// Sim Coach overlay — what one poll came back with, and what that means right now.
//
// A snapshot never changes: the poller builds a new one and hands it over whole, so a reader can
// never see half an answer. The state is worked out when a value is asked for rather than when the
// answer arrived, because "Sim Coach has gone quiet for four seconds" is a fact about now.

using System;

namespace SimCoach
{
    /// <summary>The overlay's five honest states. Nothing else is ever shown.</summary>
    public enum OverlayState
    {
        /// <summary>The plugin is switched off in SimHub.</summary>
        Off,

        /// <summary>Nothing is listening at Sim Coach's address: the app is closed.</summary>
        NotRunning,

        /// <summary>Sim Coach answered, but not with values this plugin could read.</summary>
        Error,

        /// <summary>The last answer is too old to trust, so nothing from it is shown.</summary>
        Stale,

        /// <summary>Sim Coach says its own values are behind: shown, and said to be old.</summary>
        Behind,

        /// <summary>A recent answer from Sim Coach.</summary>
        Live
    }

    /// <summary>The only sentences this plugin puts on an overlay. Short, plain and true.</summary>
    public static class Sentence
    {
        public const string Off = "the Sim Coach overlay is switched off";
        public const string Closed = "Sim Coach is not running";
        public const string DidNotAnswer = "Sim Coach is not answering";
        public const string NotUnderstood = "Sim Coach answered, but not with values the overlay can read";
        public const string NeverAnswered = "Sim Coach has not answered yet";
        public const string Live = "live from Sim Coach";
        public const string NotRecording = "Sim Coach is running, but it is not recording";
        public const string NothingYet = "Sim Coach is running, but it has nothing for this lap yet";

        public static string Quiet(double seconds)
        {
            return "Sim Coach has not answered for " + OverlayText.Seconds(seconds) + " s";
        }

        /// <summary>Sim Coach answered, and says its own numbers are this old.</summary>
        public static string ValuesOld(double seconds)
        {
            return "Sim Coach's values are " + OverlayText.Seconds(seconds) + " s old";
        }
    }

    /// <summary>One poll's result, frozen.</summary>
    public sealed class OverlaySnapshot
    {
        /// <summary>When the poll finished, on the monotonic clock; -1 for "never".</summary>
        public double AtMs = -1;

        /// <summary>What the last poll found.</summary>
        public OverlayState Transport = OverlayState.NotRunning;

        /// <summary>The sentence that goes with the transport state.</summary>
        public string Said = Sentence.NeverAnswered;

        /// <summary>The values, or <see cref="CoachValues.Nothing"/>.</summary>
        public CoachValues Values = CoachValues.Nothing;

        /// <summary>The first part of the reply as it arrived, for the page. Never put on an overlay.</summary>
        public string Reply = "";

        /// <summary>Why the last poll failed, in the words this machine used. Page only.</summary>
        public string Reason = "";

        /// <summary>How long the last request and its reading took, in milliseconds.</summary>
        public double PollMs;

        public static OverlaySnapshot Off()
        {
            return new OverlaySnapshot
            {
                Transport = OverlayState.Off,
                Said = Sentence.Off,
                Reason = "the plugin is switched off in SimHub"
            };
        }

        public static OverlaySnapshot Never(string reason)
        {
            return new OverlaySnapshot
            {
                Transport = OverlayState.NotRunning,
                Said = Sentence.NeverAnswered,
                Reason = reason ?? ""
            };
        }

        /// <summary>An answer arrived, but it could not be read.</summary>
        public static OverlaySnapshot Unreadable(string reason, string said, string reply, double atMs, double pollMs)
        {
            return new OverlaySnapshot
            {
                Transport = OverlayState.Error,
                Said = said,
                Reason = reason ?? "",
                Reply = Clip(reply),
                AtMs = atMs,
                PollMs = pollMs
            };
        }

        public static OverlaySnapshot Answered(CoachValues values, string reply, double atMs, double pollMs)
        {
            return new OverlaySnapshot
            {
                Transport = OverlayState.Live,
                Said = Sentence.Live,
                Values = values ?? CoachValues.Nothing,
                Reply = Clip(reply),
                AtMs = atMs,
                PollMs = pollMs
            };
        }

        /// <summary>Nothing came back at all.</summary>
        public static OverlaySnapshot Unanswered(string reason, string said, double atMs, double pollMs)
        {
            return new OverlaySnapshot
            {
                Transport = OverlayState.NotRunning,
                Said = said,
                Reason = reason ?? "",
                AtMs = atMs,
                PollMs = pollMs
            };
        }

        private static string Clip(string text)
        {
            if (string.IsNullOrEmpty(text)) return "";
            return text.Length <= 1500 ? text : text.Substring(0, 1500) + " ...";
        }

        /// <summary>Seconds since the last answer, or null when there has never been one.</summary>
        public double? AgeS(double nowMs)
        {
            if (AtMs < 0 || Transport == OverlayState.Off) return null;
            double age = (nowMs - AtMs) / 1000.0;
            return age < 0 ? 0 : age;
        }

        /// <summary>
        /// What the overlay must show at <paramref name="nowMs"/>: the state, a sentence that says
        /// so when there is nothing to show, and the values (empty unless live).
        /// </summary>
        public OverlayView View(double nowMs, int staleAfterMs)
        {
            double? age = AgeS(nowMs);
            if (Transport == OverlayState.Off)
                return new OverlayView(OverlayState.Off, Sentence.Off, age, CoachValues.Nothing);
            if (Transport == OverlayState.Error)
                return new OverlayView(OverlayState.Error, Said, age, CoachValues.Nothing);
            if (Transport == OverlayState.NotRunning)
            {
                if (age == null)
                    return new OverlayView(OverlayState.NotRunning, Sentence.NeverAnswered, null, CoachValues.Nothing);
                return new OverlayView(OverlayState.NotRunning, Said, age, CoachValues.Nothing);
            }

            double waitMs = age == null ? double.MaxValue : age.Value * 1000.0;
            if (waitMs > staleAfterMs)
            {
                string late = age == null ? Sentence.NeverAnswered : Sentence.Quiet(age.Value);
                return new OverlayView(OverlayState.Stale, late, age, CoachValues.Nothing);
            }

            CoachValues values = Values ?? CoachValues.Nothing;
            if (values.IsBehind)
                return new OverlayView(OverlayState.Behind, Sentence.ValuesOld(values.AgeS ?? 0), age, values);
            if (values.Ready == false)
                return new OverlayView(OverlayState.Live, values.Note ?? Sentence.NothingYet, age, values);
            string sentence = values.IsRecording ? Sentence.Live : Sentence.NotRecording;
            return new OverlayView(OverlayState.Live, sentence, age, values);
        }
    }

    /// <summary>The values as they stand right now, with the state that goes with them.</summary>
    public sealed class OverlayView
    {
        public readonly OverlayState State;
        public readonly string Sentence;
        public readonly double? AgeS;
        public readonly CoachValues Values;

        public OverlayView(OverlayState state, string sentence, double? ageS, CoachValues values)
        {
            State = state;
            Sentence = sentence;
            AgeS = ageS;
            Values = values ?? CoachValues.Nothing;
        }

        /// <summary>True when the values may be shown as they are: live, or behind and said to be.</summary>
        public bool IsLive
        {
            get { return State == OverlayState.Live || State == OverlayState.Behind; }
        }

        /// <summary>True when Sim Coach says its own values are behind.</summary>
        public bool IsBehind
        {
            get { return State == OverlayState.Behind; }
        }

        /// <summary>The state as one word, for a formula or a colour rule.</summary>
        public string StateWord
        {
            get
            {
                switch (State)
                {
                    case OverlayState.Live: return "live";
                    case OverlayState.Behind: return "behind";
                    case OverlayState.Stale: return "stale";
                    case OverlayState.Error: return "unreadable";
                    case OverlayState.NotRunning: return "closed";
                    default: return "off";
                }
            }
        }

        /// <summary>A value only while live; unknown otherwise, so a stale number is never shown.</summary>
        public double? Number(double? value) { return IsLive ? value : null; }

        public int? Whole(int? value) { return IsLive ? value : null; }

        public bool? Flag(bool? value) { return IsLive ? value : null; }

        /// <summary>A word from Sim Coach, or the word "unknown" while there is nothing to show.</summary>
        public string Word(string value) { return IsLive ? OverlayText.Word(value) : OverlayText.Unknown; }
    }
}
