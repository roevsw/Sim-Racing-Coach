// Sim Coach overlay — every number and every "unknown" the driver may see, in one place.
//
// The overlay gets text that is already a finished word or figure, so no element has to invent
// wording, and nothing here ever prints a number it does not have: an unknown value is the word
// "unknown", whatever was asked for.

using System;
using System.Globalization;

namespace SimCoach
{
    public static class OverlayText
    {
        /// <summary>The one word an overlay shows when there is no value.</summary>
        public const string Unknown = "unknown";

        public static string Seconds(double value)
        {
            return value.ToString("0.0", CultureInfo.InvariantCulture);
        }

        /// <summary>A gap to a reference lap, signed: "-0.34" ahead, "+0.34" behind.</summary>
        public static string Delta(double? seconds)
        {
            if (seconds == null) return Unknown;
            double value = seconds.Value;
            string sign = value > 0 ? "+" : "";
            return sign + value.ToString("0.00", CultureInfo.InvariantCulture);
        }

        /// <summary>"1:23.456". Minutes never drop out, so two lap times line up.</summary>
        public static string LapTime(double? seconds)
        {
            if (seconds == null) return Unknown;
            double value = seconds.Value;
            bool negative = value < 0;
            if (negative) value = -value;
            int minutes = (int)(value / 60.0);
            double rest = value - minutes * 60.0;
            if (rest >= 59.9995)
            {
                minutes++;
                rest = 0;
            }
            return (negative ? "-" : "") + minutes.ToString(CultureInfo.InvariantCulture)
                   + ":" + rest.ToString("00.000", CultureInfo.InvariantCulture);
        }

        /// <summary>A gear as the driver's wheel shows it: 0 is neutral, -1 is reverse.</summary>
        public static string Gear(int? gear)
        {
            if (gear == null) return Unknown;
            if (gear.Value == 0) return "N";
            if (gear.Value < 0) return "R";
            return gear.Value.ToString(CultureInfo.InvariantCulture);
        }

        /// <summary>Whole metres: a distance to a braking point does not need decimals.</summary>
        public static string Metres(double? metres)
        {
            if (metres == null) return Unknown;
            return Math.Round(metres.Value).ToString("0", CultureInfo.InvariantCulture) + " m";
        }

        public static string Speed(double? kmh)
        {
            if (kmh == null) return Unknown;
            return Math.Round(kmh.Value).ToString("0", CultureInfo.InvariantCulture) + " km/h";
        }

        /// <summary>The personal best against this lap: "12 m ahead" or "5 m behind".</summary>
        public static string PbAhead(double? metres)
        {
            if (metres == null) return Unknown;
            double value = Math.Round(metres.Value);
            if (value == 0) return "level with the best lap";
            return Math.Abs(value).ToString("0", CultureInfo.InvariantCulture)
                   + (value > 0 ? " m ahead" : " m behind");
        }

        /// <summary>How old Sim Coach says its own values are: "0.4 s old".</summary>
        public static string Old(double? seconds)
        {
            if (seconds == null) return Unknown;
            return Seconds(seconds.Value) + " s old";
        }

        public static string Since(double? seconds)
        {
            if (seconds == null) return "never";
            return Seconds(seconds.Value) + " s ago";
        }

        /// <summary>A word from Sim Coach (a corner name, the coach's sentence), or unknown.</summary>
        public static string Word(string text)
        {
            return string.IsNullOrEmpty(text) ? Unknown : text;
        }
    }
}
