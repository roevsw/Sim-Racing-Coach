// Sim Coach overlay — the one thread that talks to Sim Coach.
//
// Why a thread of its own, and why it is the only thing here that does any work: SimHub calls the
// plugin's data update about sixty times a second, on the same thread that feeds the recorder.
// A web request, a JSON reading or a string built there would put the driver's recording behind a
// socket read. So every request, every reading and every sentence is made here, at a rate
// the driver sets, and the data update is left with one counter.
//
// One request is outstanding at a time: a slow answer delays the next poll rather than piling up.
// The wait for an answer is its own number (`OverlaySettings.AnswerTimeoutMs`, one second) and not
// the gap between polls: the same number for both meant a deadline of a quarter of a second, which
// the rig's log shows being missed while Sim Coach was answering.

using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Text;
using System.Threading;

namespace SimCoach
{
    public sealed class OverlayPoller : IDisposable
    {
        /// <summary>A reply larger than this is not a table of overlay values; the rest is dropped.</summary>
        public const int MaxReplyChars = 64 * 1024;

        /// <summary>Never poll faster than this, whatever the settings say.</summary>
        private const int MinGapMs = 50;

        /// <summary>An answer at least this slow is worth a line of its own in the log.</summary>
        private const int SlowAnswerMs = 500;

        /// <summary>At most one slow-answer line in this long: a machine can be slow for a while.</summary>
        private const int SlowAnswerEveryMs = 10000;

        private readonly Func<OverlaySettings> _settings;
        private readonly Action<OverlaySnapshot> _publish;
        private readonly Action<string> _log;
        // The same clock the rest of the plugin reads, so an age is the difference of two readings
        // of one clock and never of two. A monotonic clock, because the machine's wall clock can
        // jump when Windows corrects the time.
        private readonly Func<double> _clock;
        private readonly ManualResetEventSlim _wake = new ManualResetEventSlim(false);

        private Thread _thread;
        private int _stop;
        private long _polls;
        private long _answers;
        private long _failures;
        private string _lastLogged;
        private double _lastSlowAtMs = -1000000;

        public OverlayPoller(Func<OverlaySettings> settings, Action<OverlaySnapshot> publish,
                             Action<string> log, Func<double> clock)
        {
            _settings = settings;
            _publish = publish;
            _log = log;
            _clock = clock ?? DefaultClock;
        }

        private static double DefaultClock()
        {
            return Stopwatch.GetTimestamp() * (1000.0 / Stopwatch.Frequency);
        }

        public long Polls { get { return Interlocked.Read(ref _polls); } }
        public long Answers { get { return Interlocked.Read(ref _answers); } }
        public long Failures { get { return Interlocked.Read(ref _failures); } }

        /// <summary>Milliseconds on a clock that never jumps, so ages are real ages.</summary>
        public double NowMs()
        {
            return _clock();
        }

        public void Start()
        {
            if (_thread != null) return;
            _thread = new Thread(Loop);
            _thread.IsBackground = true;                 // SimHub must be able to close at any time
            _thread.Name = "Sim Coach overlay poll";
            _thread.Priority = ThreadPriority.BelowNormal;   // the recording and the game come first
            _thread.Start();
        }

        /// <summary>Ask for a poll at once, from the page's button or a wheel button.</summary>
        public void PollNow()
        {
            try { _wake.Set(); }
            catch (ObjectDisposedException) { }
        }

        public void Dispose()
        {
            Interlocked.Exchange(ref _stop, 1);
            PollNow();
            Thread thread = _thread;
            _thread = null;
            if (thread == null) return;
            bool stopped = false;
            try { stopped = thread.Join(2000); }
            catch (Exception) { }
            // Only release the wait handle once the thread is certainly gone; a disposed wait in the
            // loop would throw where nobody is watching.
            if (stopped)
            {
                try { _wake.Dispose(); }
                catch (Exception) { }
            }
        }

        private void Loop()
        {
            while (Interlocked.CompareExchange(ref _stop, 0, 0) == 0)
            {
                double startedAt = NowMs();
                try
                {
                    PollOnce();
                }
                catch (Exception ex)
                {
                    // Nothing this thread does may reach SimHub as an exception.
                    Publish(OverlaySnapshot.Unanswered("the poll stopped with " + ex.Message,
                                                       Sentence.DidNotAnswer, NowMs(), 0));
                }
                try { _wake.Wait(NextWaitMs(startedAt)); }
                catch (ObjectDisposedException) { return; }
                _wake.Reset();
            }
        }

        private int NextWaitMs(double startedAt)
        {
            OverlaySettings settings = CurrentSettings();
            // the same 250 ms `OverlaySettings` falls back to: with no settings object yet, the poll is
            // still four a second, which is what the report's latency figure and the CHANGELOG say
            int period = settings == null ? 250 : settings.EffectivePeriodMs;
            double rest = period - (NowMs() - startedAt);
            if (rest < MinGapMs) return MinGapMs;
            if (rest > 60000) return 60000;
            return (int)rest;
        }

        /// <summary>One request and one answer. Public so the page's button can run exactly this.</summary>
        public void PollOnce()
        {
            OverlaySettings settings = CurrentSettings();
            if (settings == null || !settings.Enabled)
            {
                Publish(OverlaySnapshot.Off());
                return;
            }

            Uri address;
            string why;
            if (!SimCoachAddress.TryRead(settings.EndpointUrl, out address, out why))
            {
                Publish(OverlaySnapshot.Unreadable("the address on the page cannot be used: " + why,
                                                   Sentence.DidNotAnswer, "", NowMs(), 0));
                return;
            }

            Interlocked.Increment(ref _polls);
            double startedAt = NowMs();
            string reply;
            try
            {
                reply = Fetch(address, settings.RequestTimeoutMs);
            }
            catch (WebException ex)
            {
                Interlocked.Increment(ref _failures);
                Publish(Failed(ex, address, settings));
                return;
            }
            catch (Exception ex)
            {
                Interlocked.Increment(ref _failures);
                Publish(OverlaySnapshot.Unanswered("the request failed: " + ex.Message,
                                                   Sentence.DidNotAnswer, NowMs(), NowMs() - startedAt));
                return;
            }

            double pollMs = NowMs() - startedAt;
            try
            {
                CoachValues values = CoachValues.Read(reply);
                Interlocked.Increment(ref _answers);
                Publish(OverlaySnapshot.Answered(values, reply, NowMs(), pollMs));
            }
            catch (Exception ex)
            {
                Interlocked.Increment(ref _failures);
                Publish(OverlaySnapshot.Unreadable("the reply could not be read: " + ex.Message,
                                                   Sentence.NotUnderstood, reply, NowMs(), pollMs));
            }
        }

        private OverlaySnapshot Failed(WebException ex, Uri address, OverlaySettings settings)
        {
            double now = NowMs();
            var response = ex.Response as HttpWebResponse;
            if (response != null)
            {
                int code = 0;
                string description = "";
                string body = "";
                using (response)
                {
                    code = (int)response.StatusCode;
                    description = response.StatusDescription ?? "";
                    body = ReadBounded(response);
                }
                string detail = DetailOf(body);
                string reason = "Sim Coach answered " + code
                                + (description.Length > 0 ? " " + description : "")
                                + (code == 404 ? " for " + address : "")
                                + (detail != null ? ": " + detail : "");
                return OverlaySnapshot.Unreadable(reason, Sentence.NotUnderstood, body, now, 0);
            }
            if (ex.Status == WebExceptionStatus.Timeout)
            {
                return OverlaySnapshot.Unanswered("no answer within " + settings.RequestTimeoutMs + " ms",
                                                  Sentence.DidNotAnswer, now, settings.RequestTimeoutMs);
            }
            if (ex.Status == WebExceptionStatus.ConnectFailure)
            {
                return OverlaySnapshot.Unanswered("nothing is listening at " + address,
                                                  Sentence.Closed, now, 0);
            }
            // RequestCanceled is what this machine reports when the connection went away under the
            // request without an answer; a connection it had already closed looks exactly like this.
            // It is not the driver closing anything, so it says the same thing as a late answer, and
            // the next poll asks again.
            if (ex.Status == WebExceptionStatus.RequestCanceled)
            {
                return OverlaySnapshot.Unanswered("the request was cut off before an answer arrived",
                                                  Sentence.DidNotAnswer, now, 0);
            }
            return OverlaySnapshot.Unanswered("the request failed (" + ex.Status + "): " + ex.Message,
                                              Sentence.DidNotAnswer, now, 0);
        }

        /// <summary>A Sim Coach error page explains itself in a "detail" or "message" field.</summary>
        private static string DetailOf(string body)
        {
            if (string.IsNullOrEmpty(body)) return null;
            try
            {
                var table = OverlayJson.AsObject(OverlayJson.Read(body));
                if (table == null) return null;
                return OverlayJson.Text(OverlayJson.Find(table, null, "detail", "message", "error"));
            }
            catch (Exception)
            {
                return null;
            }
        }

        private static string Fetch(Uri address, int timeoutMs)
        {
            var request = (HttpWebRequest)WebRequest.Create(address);
            // This PC's own address needs no proxy, and asking the system for one can take a second
            // on a machine with a mis-set proxy: the request would then miss its own deadline.
            request.Proxy = null;
            request.Method = "GET";
            request.Accept = "application/json";
            request.UserAgent = "Sim Coach overlay";
            request.Timeout = timeoutMs;
            request.ReadWriteTimeout = timeoutMs;
            // No kept-alive connection. A reused connection that Sim Coach or Windows has already
            // closed is answered by nothing at all: the request waits out its whole deadline, and the
            // one after it is canceled. That is the shape of the rig's log on 2026-12-13 (a timeout, then
            // a canceled request, twice in its last minute), and a loopback connection costs a fraction of a
            // millisecond four times a second, which is not worth a failure mode this hard to read.
            request.KeepAlive = false;
            request.AutomaticDecompression = DecompressionMethods.None;

            using (var response = (HttpWebResponse)request.GetResponse())
            {
                return ReadBounded(response);
            }
        }

        private static string ReadBounded(HttpWebResponse response)
        {
            Stream stream = response.GetResponseStream();
            if (stream == null) return "";
            using (stream)
            using (var reader = new StreamReader(stream, Encoding.UTF8, true))
            {
                var buffer = new char[4096];
                var text = new StringBuilder(4096);
                int total = 0;
                int read;
                while (total < MaxReplyChars && (read = reader.Read(buffer, 0, buffer.Length)) > 0)
                {
                    text.Append(buffer, 0, read);
                    total += read;
                }
                return text.ToString();
            }
        }

        private OverlaySettings CurrentSettings()
        {
            try { return _settings == null ? null : _settings(); }
            catch (Exception) { return null; }
        }

        private void Publish(OverlaySnapshot snapshot)
        {
            try { _publish(snapshot); }
            catch (Exception) { }
            LogChange(snapshot);
        }

        /// <summary>
        /// One line when the state changes, so the log after a drive is readable.
        /// </summary>
        /// <remarks>
        /// The first build compared the whole line, and the line carried the time the last answer
        /// took — a number that changes on every poll — so every ask was a "change" and one drive
        /// wrote 25 926 lines. The line is now keyed on the state, the sentence that goes with it, the
        /// first words of a failure's reason and the names Sim Coach has no value for: the time is
        /// written into the line, but it is not part of what decides whether a line is written. A slow
        /// answer keeps its own line, at most one every ten seconds, because that is the one thing
        /// that makes an overlay look frozen while the state itself does not change.
        /// </remarks>
        private void LogChange(OverlaySnapshot snapshot)
        {
            if (_log == null || snapshot == null) return;
            string key = snapshot.Transport + "|" + snapshot.Said + "|" + KindOf(snapshot.Reason)
                          + "|" + snapshot.Values.Missing;
            if (key != _lastLogged)
            {
                _lastLogged = key;
                Write(snapshot.Transport + ": " + snapshot.Said + Describe(snapshot));
            }
            if (snapshot.Transport != OverlayState.Live || snapshot.PollMs < SlowAnswerMs) return;
            double now = NowMs();
            if (now - _lastSlowAtMs < SlowAnswerEveryMs) return;
            _lastSlowAtMs = now;
            Write("slow answer: " + snapshot.PollMs.ToString("0.0") + " ms, reply "
                  + snapshot.Reply.Length + " characters");
        }

        /// <summary>The words after the state: the time of the answer, or the reason there is none.</summary>
        private static string Describe(OverlaySnapshot snapshot)
        {
            if (snapshot.Transport == OverlayState.Live)
                return " (" + snapshot.PollMs.ToString("0.0") + " ms, reply "
                       + snapshot.Reply.Length + " characters)";
            return snapshot.Reason.Length > 0 ? " (" + snapshot.Reason + ")" : "";
        }

        /// <summary>
        /// The part of a reason that decides whether a line is new. Two answers from the machine
        /// that differ in their last words are one kind of failure, not two.
        /// </summary>
        private static string KindOf(string reason)
        {
            if (string.IsNullOrEmpty(reason)) return "";
            return reason.Length <= 40 ? reason : reason.Substring(0, 40);
        }

        private void Write(string line)
        {
            try { _log(line); }
            catch (Exception) { }
        }
    }
}
