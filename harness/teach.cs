// What the owner does while they teach a task: which control was clicked and what a field said in the end.
// No keyboard hook and no key is written down; a password field is never read, protected windows are left out.
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Automation;

public static partial class Desktop {
    [DllImport("user32")] static extern short GetAsyncKeyState(int key);
    [DllImport("user32")] static extern bool GetCursorPos(out Spot p);
    [DllImport("user32")] static extern IntPtr WindowFromPoint(Spot p);
    [DllImport("user32")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr c);
    struct Spot { public int x, y; }

    // Browsers are fine to watch, unlike to operate: nothing is pressed here.
    static string[] Seen(IntPtr h) {
        int pid;
        h = GetAncestor(h, 2);
        if (h == IntPtr.Zero || GetWindowThreadProcessId(h, out pid) == 0) return null;
        using (var process = System.Diagnostics.Process.GetProcessById(pid)) {
            var s = new StringBuilder(1024);
            GetClassName(h, s, s.Capacity);
            var cls = s.ToString();
            GetWindowText(h, s, s.Capacity);
            if (Protected.IsMatch(process.ProcessName) || Protected.IsMatch(cls) || Protected.IsMatch(s.ToString())) return null;
            return new[] {process.ProcessName, Short(s.ToString())};
        }
    }

    public class Recorder {
        readonly Action<object> say;
        AutomationElement field;
        string label, before, now;
        string[] at, told;

        public Recorder(Action<object> say) { this.say = say; }

        void Say(string did, string kind, string name, string value, string[] where) {
            if (told == null || told[0] != where[0] || told[1] != where[1]) say(new {did="window", program=where[0], title=where[1]});
            told = where;
            say(new {did, kind, name, value});
        }

        static string Kind(AutomationElement e) {
            var type = e.Current.ControlType;
            return type == null ? "Custom" : type.ProgrammaticName.Substring("ControlType.".Length);
        }

        // The point lies on the text inside a button as often as on the button.
        public void Press(AutomationElement e, string[] where) {
            Leave();
            if (where == null) return;
            string kind = "", name = "";
            for (int up = 0; e != null && up < 6; up++, e = Tree.GetParent(e)) {
                if (Password(e)) { Say("password", "Edit", "", "", where); return; }
                var k = Kind(e);
                if (k == "Window" || k == "Pane" && up > 0) break;
                var n = Short(e.Current.Name);
                if (Protected.IsMatch(n)) return;
                object p;
                bool acts = e.TryGetCurrentPattern(InvokePattern.Pattern, out p) || e.TryGetCurrentPattern(TogglePattern.Pattern, out p)
                    || e.TryGetCurrentPattern(SelectionItemPattern.Pattern, out p) || e.TryGetCurrentPattern(ExpandCollapsePattern.Pattern, out p);
                if (kind == "" || acts && n != "" || name == "") { kind = k; if (n != "") name = n; }
                if (acts && name != "" || k == "Edit" || k == "Document") break;
            }
            Say("click", kind, name, "", where);
        }

        // Called several times a second with whatever has the focus: a field counts when it is left, with the text it then has.
        public void Look(AutomationElement e, string[] where) {
            if (field != null && e != null && Automation.Compare(e, field)) { now = Text(field) ?? now; return; }
            Leave();
            if (e == null || where == null) return;
            if (Password(e)) return;
            var kind = Kind(e);
            if (kind != "Edit" && kind != "Document" && kind != "ComboBox") return;
            var text = Text(e);
            if (text == null) return;
            field = e; at = where; label = Short(e.Current.Name); before = now = text;
        }

        static string Text(AutomationElement e) {
            try {
                object p;
                if (e.TryGetCurrentPattern(ValuePattern.Pattern, out p)) return ((ValuePattern)p).Current.IsReadOnly ? null : ((ValuePattern)p).Current.Value;
                if (e.TryGetCurrentPattern(TextPattern.Pattern, out p)) return ((TextPattern)p).DocumentRange.GetText(4000);
            } catch (Exception) { } // the page or window went away with the click
            return null;
        }

        public void Leave() {
            if (field == null) return;
            var last = Text(field) ?? now;
            // Send buttons empty the box: then what it said a moment ago is what was sent.
            if (last == "" && now != "") last = now;
            field = null;
            if (last != before) Say("type", "Edit", label, last.Length <= 400 ? last : last.Substring(0, 400) + " [text cut]", at);
        }

        public void Key(string name, string[] where) {
            if (name == "Enter") Leave();
            if (where != null) Say("key", "", name, "", where);
        }
    }

    // Only these, and only with Ctrl: what somebody writes is never seen as keys.
    const string Shortcuts = "ACFNOPSTVWXZ";

    public static void Watch(double minutes) {
        SetThreadDpiAwarenessContext(new IntPtr(-4)); // else the point is off on a scaled screen
        var json = new JavaScriptSerializer();
        var output = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush=true };
        var record = new Recorder(step => output.WriteLine(json.Serialize(step)));
        var over = new ManualResetEvent(false);
        var ears = new Thread(() => { Console.In.ReadToEnd(); over.Set(); }) { IsBackground=true };
        ears.Start();
        var end = DateTime.UtcNow.AddMinutes(minutes);
        for (int i = 1; i < 255; i++) GetAsyncKeyState(i); // forget what was pressed before
        output.WriteLine("{\"did\":\"ready\"}");
        for (int round = 0; !over.WaitOne(15) && DateTime.UtcNow < end; round++) {
            try {
                if ((GetAsyncKeyState(1) & 1) != 0) {
                    Spot p;
                    GetCursorPos(out p);
                    var where = Seen(WindowFromPoint(p));
                    record.Press(where == null ? null : AutomationElement.FromPoint(new System.Windows.Point(p.x, p.y)), where);
                }
                if ((GetAsyncKeyState(13) & 1) != 0) record.Key("Enter", Seen(GetForegroundWindow()));
                if ((GetAsyncKeyState(17) & 0x8000) != 0 && (GetAsyncKeyState(18) & 0x8000) == 0)
                    foreach (var c in Shortcuts) if ((GetAsyncKeyState(c) & 1) != 0) record.Key("Ctrl+" + c, Seen(GetForegroundWindow()));
                if (round % 8 == 0) {
                    var where = Seen(GetForegroundWindow());
                    record.Look(where == null ? null : AutomationElement.FocusedElement, where);
                }
            } catch (Exception) { } // a control that is gone before it could be read is a step without a name, not the end
        }
        try { record.Leave(); } catch (Exception) { }
    }
}
