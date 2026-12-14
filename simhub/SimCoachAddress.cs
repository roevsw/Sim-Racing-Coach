// Sim Coach overlay — where the plugin is allowed to ask.
//
// The address is in the settings page, so it can be typed wrong, or pointed at another machine.
// Sim Coach binds 127.0.0.1 only, and the plugin must not open or reach anything else: every
// address is checked here before a request is made, and a refused one is a sentence on the page
// rather than a silent failure.

using System;
using System.Globalization;

namespace SimCoach
{
    /// <summary>The one address rule: this PC, plain http, a port, a path.</summary>
    public static class SimCoachAddress
    {
        public const string Default = "http://127.0.0.1:8765/api/overlay/state";

        /// <summary>
        /// True when <paramref name="text"/> names a page on this PC. <paramref name="why"/> is a
        /// sentence for the driver when it does not.
        /// </summary>
        public static bool TryRead(string text, out Uri address, out string why)
        {
            address = null;
            why = null;
            string trimmed = (text ?? "").Trim();
            if (trimmed.Length == 0)
            {
                why = "the address is empty";
                return false;
            }
            Uri parsed;
            if (!Uri.TryCreate(trimmed, UriKind.Absolute, out parsed))
            {
                why = "it is not a full web address, so it needs http:// at the start";
                return false;
            }
            if (parsed.Scheme != "http")
            {
                why = "Sim Coach answers plain http, not " + parsed.Scheme;
                return false;
            }
            if (!IsThisPc(parsed.Host))
            {
                why = "Sim Coach only answers on this PC, so the address has to be 127.0.0.1 or "
                      + "localhost and not " + parsed.Host;
                return false;
            }
            if (parsed.Port < 1 || parsed.Port > 65535)
            {
                why = "the port is not a number between 1 and 65535";
                return false;
            }
            if (parsed.AbsolutePath.Length <= 1)
            {
                why = "it names the front page of Sim Coach, not the overlay values; it usually ends "
                      + "in /api/overlay/state";
                return false;
            }
            address = parsed;
            return true;
        }

        public static bool IsThisPc(string host)
        {
            if (string.IsNullOrEmpty(host)) return false;
            string folded = host.Trim().ToLowerInvariant();
            return folded == "127.0.0.1" || folded == "localhost" || folded == "::1"
                   || folded == "[::1]";
        }

        /// <summary>
        /// Sim Coach's own page, for the button that opens it: the same PC and port as the values
        /// address, so a driver who moved Sim Coach's port does not get a dead link.
        /// </summary>
        public static string HomeUrl(string endpointUrl)
        {
            Uri address;
            string why;
            if (!TryRead(endpointUrl, out address, out why))
                return "http://127.0.0.1:8765/";
            return "http://" + address.Host + ":" + address.Port.ToString(CultureInfo.InvariantCulture) + "/";
        }
    }
}
