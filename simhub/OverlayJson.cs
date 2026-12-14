// Sim Coach overlay — reading one JSON reply.
//
// Sim Hub ships .NET Framework, so the JSON reader is the framework's own
// System.Web.Script.Serialization.JavaScriptSerializer: no third-party library, nothing to copy
// next to the plugin. This file is the only place that knows which reader is used, so a rig that
// refuses this assembly is one file to change.
//
// Everything here runs on the poller's own thread. Nothing in this file is called from SimHub's
// data update.

using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Web.Script.Serialization;

namespace SimCoach
{
    /// <summary>JSON in, plain .NET objects out, with the loose reading a hand-written endpoint needs.</summary>
    public static class OverlayJson
    {
        public static object Read(string text)
        {
            if (string.IsNullOrEmpty(text)) throw new FormatException("the reply was empty");
            var reader = new JavaScriptSerializer();
            reader.MaxJsonLength = 1024 * 1024;
            reader.RecursionLimit = 24;
            return reader.DeserializeObject(text);
        }

        /// <summary>The reply as a name → value table, or null if it is not an object.</summary>
        public static Dictionary<string, object> AsObject(object node)
        {
            var table = node as Dictionary<string, object>;
            if (table != null) return table;
            // A reply that is a list or a bare number is not something this plugin can use, but it
            // should still be reported as a reply that arrived and was not understood.
            return null;
        }

        /// <summary>
        /// A value by name, looked for under <paramref name="inner"/> first and then at the top
        /// level, so a flat reply and a reply with a "values" object both work. Returns null when
        /// the name is absent — which is different from a name present with a null value only in
        /// that both mean "unknown" to the overlay, so the caller does not need to tell them apart.
        /// </summary>
        public static object Find(Dictionary<string, object> top, Dictionary<string, object> inner,
                                  string name, params string[] aliases)
        {
            object found = FindOne(top, inner, name);
            if (found != null) return found;
            if (aliases == null) return null;
            foreach (string alias in aliases)
            {
                found = FindOne(top, inner, alias);
                if (found != null) return found;
            }
            return null;
        }

        /// <summary>One named object inside another, or null when it is absent or not an object.</summary>
        public static Dictionary<string, object> Table(Dictionary<string, object> from, string name)
        {
            if (from == null) return null;
            object raw;
            if (!from.TryGetValue(name, out raw)) return null;
            return AsObject(raw);
        }

        /// <summary>True when the name is present at all, whatever its value.</summary>
        public static bool Has(Dictionary<string, object> top, Dictionary<string, object> inner, string name)
        {
            if (inner != null && inner.ContainsKey(name)) return true;
            return top != null && top.ContainsKey(name);
        }

        private static object FindOne(Dictionary<string, object> top, Dictionary<string, object> inner, string name)
        {
            object value;
            if (inner != null && inner.TryGetValue(name, out value) && value != null) return value;
            if (top != null && top.TryGetValue(name, out value) && value != null) return value;
            return null;
        }

        /// <summary>A number that may arrive as a number or as text; null when absent or unreadable.</summary>
        public static double? Number(object raw)
        {
            if (raw == null) return null;
            if (raw is double)
            {
                double value = (double)raw;
                if (double.IsNaN(value) || double.IsInfinity(value)) return null;
                return value;
            }
            if (raw is int) return (int)raw;
            if (raw is long) return (long)raw;
            if (raw is decimal) return (double)(decimal)raw;
            if (raw is bool) return ((bool)raw) ? 1.0 : 0.0;
            string text = raw as string;
            if (text != null)
            {
                double parsed;
                if (double.TryParse(text.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out parsed)
                    && !double.IsNaN(parsed) && !double.IsInfinity(parsed))
                    return parsed;
            }
            return null;
        }

        public static int? Whole(object raw)
        {
            double? value = Number(raw);
            if (value == null) return null;
            double rounded = Math.Round(value.Value);
            if (rounded < int.MinValue || rounded > int.MaxValue) return null;
            return (int)rounded;
        }

        public static bool? Flag(object raw)
        {
            if (raw == null) return null;
            if (raw is bool) return (bool)raw;
            if (raw is int) return ((int)raw) != 0;
            if (raw is long) return ((long)raw) != 0;
            string text = raw as string;
            if (text != null)
            {
                string folded = text.Trim().ToLowerInvariant();
                if (folded == "true" || folded == "yes" || folded == "1") return true;
                if (folded == "false" || folded == "no" || folded == "0") return false;
            }
            double? number = Number(raw);
            return number == null ? (bool?)null : number.Value != 0.0;
        }

        /// <summary>A sentence or a word; null when absent, so "unknown" stays unknown.</summary>
        public static string Text(object raw)
        {
            if (raw == null) return null;
            // A name that holds an object or a list is not a sentence, and printing its type name
            // on the overlay would be worse than saying nothing.
            if (raw is IDictionary || (raw is IEnumerable && !(raw is string))) return null;
            if (raw is string)
            {
                string text = ((string)raw).Trim();
                return text.Length == 0 ? null : text;
            }
            return Convert.ToString(raw, CultureInfo.InvariantCulture);
        }

        /// <summary>The names a reply carries, in the order they were written, for the page.</summary>
        public static string NameList(object node)
        {
            var table = node as IDictionary;
            if (table == null) return "";
            var names = new List<string>();
            foreach (object key in table.Keys)
            {
                string name = key as string;
                if (name != null) names.Add(name);
            }
            names.Sort(StringComparer.Ordinal);
            return string.Join(", ", names.ToArray());
        }
    }
}
