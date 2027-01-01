// Windows UI Automation on one MTA thread. Only JSON crosses the pipe, never script text.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using System.Windows.Automation;

public static partial class Desktop {
    [DllImport("user32")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32")] static extern IntPtr GetAncestor(IntPtr h, int flag);
    [DllImport("user32")] static extern int GetWindowThreadProcessId(IntPtr h, out int pid);
    [DllImport("user32")] static extern int GetWindowLongW(IntPtr h, int index);
    [DllImport("user32", CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
    [DllImport("user32", CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder s, int n);
    [DllImport("user32", CharSet=CharSet.Unicode)] static extern IntPtr FindWindowEx(IntPtr h, IntPtr after, string cls, string title);
    [DllImport("user32")] static extern bool PrintWindow(IntPtr h, IntPtr dc, int flags);
    [DllImport("user32")] static extern bool GetWindowRect(IntPtr h, out Rect rect);
    struct Rect { public int left, top, right, bottom; }

    const string Stale = "Window changed or unavailable; read it again";
    // Terminals and browsers can host the harness's own approval UI, even in a background tab.
    static readonly Regex Protected = new Regex(
        @"vault\s*one|harness approval|credential|credui|logonui|winlogon|windows[\s.]*security|windows hello|user account control|" +
        @"securityhealth|sechealth|authux|accountscontrolhost|password\s*manager|manage passwords|keymgr|keepass|1password|bitwarden|" +
        @"lastpass|dashlane|nordpass|roboform|enpass|proton\s*pass|password\s*safe|consolewindowclass|cascadia_hosting_window_class",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    static readonly Regex Hosts = new Regex(
        @"^(chrome|msedge|msedgewebview2|firefox|iexplore|brave|opera|vivaldi|windowsterminal|conhost|openconsole|mintty|wezterm-gui|code|vaultcmd|lsass|lockapp|consent)$",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

    public class Window {
        public long handle;
        public int pid;
        public string started, program, title;
        internal string Identity { get { return handle + "/" + pid + "/" + started + "/" + program; } }

        internal Window Verify() {
            var current = Inspect(handle);
            if (current == null || current.Identity != Identity) throw new InvalidOperationException();
            return current;
        }
    }
    public class Request {
        public string action, text, direction, label;
        public long[] handles;
        public Window window;
        public int index = -1, client;
    }

    static string Short(string s) {
        s = Regex.Replace(s ?? "", @"[\s\p{C}]+", " ").Trim();
        return s.Length <= 80 ? s : s.Substring(0, 80) + " [text cut]";
    }

    static Window Inspect(long handle, long root = 0) {
        var h = new IntPtr(handle);
        if (GetAncestor(h, 2).ToInt64() != (root == 0 ? handle : root) || (root == 0 && !IsWindowVisible(h))) return null;
        int pid;
        if (GetWindowThreadProcessId(h, out pid) == 0) return null;
        using (var process = Process.GetProcessById(pid)) {
            var program = process.ProcessName;
            if (Protected.IsMatch(program) || Hosts.IsMatch(program) || program != Short(program)) return null;
            var s = new StringBuilder(1024);
            if (GetClassName(h, s, s.Capacity) == 0 || Protected.IsMatch(s.ToString())) return null;
            int n = GetWindowText(h, s, s.Capacity);
            if (n == 0 || n == s.Capacity - 1 || Protected.IsMatch(s.ToString())) return null;
            var started = process.StartTime.Ticks.ToString();
            // The frame's caption is app-controlled. Bind approvals to the hosted executable.
            if (root == 0 && program.Equals("ApplicationFrameHost", StringComparison.OrdinalIgnoreCase)) {
                var core = FindWindowEx(h, IntPtr.Zero, "Windows.UI.Core.CoreWindow", null);
                var app = Inspect(core.ToInt64(), handle);
                if (app == null) return null;
                program = app.program;
                started += "/" + app.Identity;
            }
            if (program == "CalculatorApp") program = "Calculator";
            return new Window {handle=handle, pid=pid, started=started, program=program, title=Short(s.ToString())};
        }
    }

    static object ListWindows(Request r) {
        var windows = new List<Window>();
        foreach (var h in r.handles) {
            if (windows.Count == 50) return new {windows, cut=true};
            try {
                var w = Inspect(h);
                if (w != null && w.pid != r.client) windows.Add(w);
            } catch (Exception) { } // an inaccessible or already closed window is never a candidate
        }
        return new {windows, cut=false};
    }

    static bool Password(AutomationElement e) {
        var c = e.Current;
        if (c.IsPassword || c.ClassName == "PasswordBox") return true;
        // Some older Edit providers omit IsPassword. Check ES_PASSWORD before requesting even a label.
        return c.ControlType == ControlType.Edit && c.NativeWindowHandle != 0
            && (GetWindowLongW(new IntPtr(c.NativeWindowHandle), -16) & 0x20) != 0;
    }

    static string Value(AutomationElement e, string kind, out bool actionable) {
        var parts = new List<string>();
        object p;
        bool hasValue = e.TryGetCurrentPattern(ValuePattern.Pattern, out p);
        string text = hasValue ? ((ValuePattern)p).Current.Value : "";
        actionable = hasValue && !((ValuePattern)p).Current.IsReadOnly;
        // The Win32 edit proxy silently stops ValuePattern at 2000 characters.
        if ((kind == "Edit" || kind == "Document") && (text.Length >= 2000 || !hasValue)
            && e.TryGetCurrentPattern(TextPattern.Pattern, out p)) {
            var full = ((TextPattern)p).DocumentRange.GetText(-1);
            if (full.Length > text.Length) text = full;
        }
        if (text.Length > 0) parts.Add(text);
        if (e.TryGetCurrentPattern(TogglePattern.Pattern, out p)) parts.Add(((TogglePattern)p).Current.ToggleState.ToString());
        if (e.TryGetCurrentPattern(SelectionItemPattern.Pattern, out p))
            parts.Add(((SelectionItemPattern)p).Current.IsSelected ? "selected" : "unselected");
        if (e.TryGetCurrentPattern(ExpandCollapsePattern.Pattern, out p))
            parts.Add(((ExpandCollapsePattern)p).Current.ExpandCollapseState.ToString());
        if (e.TryGetCurrentPattern(ScrollPattern.Pattern, out p)) {
            var s = ((ScrollPattern)p).Current;
            parts.Add("scroll " + s.HorizontalScrollPercent + ", " + s.VerticalScrollPercent);
        }
        return String.Join(", ", parts);
    }

    static readonly TreeWalker Tree = TreeWalker.ControlViewWalker;

    class Node {
        public AutomationElement element;
        public Node parent;
        public Window owner;
        public string name, kind, value;
        public bool enabled, actionable;
        public object state;

        public static Node Read(AutomationElement e, Node parent, Window w) {
            var c = e.Current;
            var cls = c.ClassName;
            if (Protected.IsMatch(cls) || Password(e)) return null;
            var owner = parent == null ? w : parent.owner;
            if (owner.pid != c.ProcessId) {
                // A provider's process id alone doesn't prove it belongs to this window.
                try { owner = Inspect(c.NativeWindowHandle, w.handle); }
                catch (Exception) { return null; }
                if (owner == null || owner.pid != c.ProcessId) return null;
            }
            var name = c.Name;
            if (Protected.IsMatch(name)) return null;
            var type = c.ControlType;
            // Newer Explorer controls can have no type in the .NET UIA wrapper.
            var kind = type == null ? "Custom" : type.ProgrammaticName.Substring("ControlType.".Length);
            bool actionable;
            var value = Value(e, kind, out actionable);
            var enabled = c.IsEnabled;
            var id = String.Join(".", e.GetRuntimeId());
            return new Node {element=e, parent=parent, owner=owner, name=name, kind=kind, value=value,
                enabled=enabled, actionable=actionable,
                state=new {id, owner.Identity, owner.title, kind, name, value, enabled, actionable, c.AutomationId, cls}};
        }

        // A branch read must still belong to the same unprotected chain, even after reparenting.
        public Node Check(Window w) {
            var up = parent == null ? null : parent.Check(w);
            var expected = up == null ? AutomationElement.FromHandle(new IntPtr(w.handle)) : up.element;
            if (!Automation.Compare(expected, up == null ? element : Tree.GetParent(element)))
                throw new InvalidOperationException();
            var fresh = Read(element, up, w);
            if (fresh == null || !state.Equals(fresh.state)) throw new InvalidOperationException();
            return fresh;
        }
    }

    class Reading {
        public readonly List<Node> elements = new List<Node>();
        public readonly List<object> controls = new List<object>();
        readonly List<object> state = new List<object>();
        public bool cut, omitted;
        public readonly Node branch;
        readonly Window window;
        readonly bool picture;

        public Reading(Window w, Node scope = null, bool picture = false) {
            this.picture = picture;
            window = w.Verify();
            branch = scope == null ? null : scope.Check(window);
            Visit(branch ?? Node.Read(AutomationElement.FromHandle(new IntPtr(w.handle)), null, window), 0);
        }

        void Visit(Node node, int depth) {
            if (state.Count >= 256 || depth > 64) { cut = true; return; }
            if (node == null) {
                omitted = true;
                state.Add(depth);
                return;
            }
            var e = node.element;
            state.Add(new {depth, node.state});
            if (node.kind == "ScrollBar" && !picture) return;
            var child = Tree.GetFirstChild(e);
            if (!picture && Show(node, child != null)) return;
            for (; child != null; child = Tree.GetNextSibling(child)) {
                Visit(Node.Read(child, node, window), depth + 1);
                if (cut) return;
            }
        }

        // Explorer repeats metadata under each file. Closed combos can expose hundreds of fonts.
        // Return true when the children are deferred to a branch read.
        bool Show(Node node, bool children) {
            var name = Short(node.name);
            var value = Short(node.value);
            object p;
            if (node.kind == "Text" && node.parent != null && node.name == node.parent.name) return false;
            if (name == "" && value == "" && !node.actionable &&
                !node.element.TryGetCurrentPattern(InvokePattern.Pattern, out p)) return false;
            bool more = children && node != branch && name != "" && (node.kind == "ListItem" ||
                (node.kind == "ComboBox" && value.EndsWith("Collapsed")));
            if (node == branch)
                value = node.value.Length <= 4000 ? node.value : node.value.Substring(0, 4000) + " [text cut]";
            elements.Add(node);
            controls.Add(new {node.kind, name, value, node.enabled, node.owner.program, more});
            return more;
        }

        public bool Same(Reading other) {
            return cut == other.cut && state.SequenceEqual(other.state);
        }
    }

    static object Act(Request r, Node target) {
        // Recheck the original, including its own process, after the rest of the walk.
        if (Short(target.Check(r.window.Verify()).name) != r.label) return new {error=Stale};
        var e = target.element;
        // A busy program answers late, and Windows then calls its controls disabled: a button that was fine was given up (12-31).
        var usable = target.enabled;
        for (var i = 0; !usable && i < 10; i++) { System.Threading.Thread.Sleep(100); usable = e.Current.IsEnabled; }
        if (!usable) return new {error="Control is disabled"};
        object p;
        if (r.action == "type" && e.TryGetCurrentPattern(ValuePattern.Pattern, out p))
            ((ValuePattern)p).SetValue(r.text);
        else if (r.action == "choose" && e.TryGetCurrentPattern(SelectionItemPattern.Pattern, out p))
            ((SelectionItemPattern)p).Select();
        else if (r.action == "scroll" && e.TryGetCurrentPattern(ScrollPattern.Pattern, out p)) {
            bool horizontal = r.direction == "left" || r.direction == "right";
            var amount = r.direction == "left" || r.direction == "up" ? ScrollAmount.LargeDecrement : ScrollAmount.LargeIncrement;
            ((ScrollPattern)p).Scroll(horizontal ? amount : ScrollAmount.NoAmount, horizontal ? ScrollAmount.NoAmount : amount);
        }
        else if (r.action == "press" && e.TryGetCurrentPattern(TogglePattern.Pattern, out p))
            ((TogglePattern)p).Toggle();
        else if (r.action == "press" && e.TryGetCurrentPattern(InvokePattern.Pattern, out p))
            ((InvokePattern)p).Invoke();
        else if (r.action == "press" && e.TryGetCurrentPattern(ExpandCollapsePattern.Pattern, out p)) {
            var exp = (ExpandCollapsePattern)p;
            if (exp.Current.ExpandCollapseState == ExpandCollapseState.Expanded) exp.Collapse();
            else exp.Expand();
        }
        else return new {error="Control offers no UI Automation pattern for " + r.action};
        return new {ok=true};
    }

    static object Picture(Window w, Reading before) {
        if (before.omitted || before.cut) return new {error="Image withheld: protected or incomplete control list"};
        var h = new IntPtr(w.handle);
        Rect r;
        if (!GetWindowRect(h, out r)) return new {error=Stale};
        int width = r.right - r.left, height = r.bottom - r.top;
        if (width < 1 || height < 1 || (long)width * height > 12000000) return new {error="Window too large or minimized"};
        using (var bitmap = new Bitmap(width, height, System.Drawing.Imaging.PixelFormat.Format24bppRgb))
        using (var g = Graphics.FromImage(bitmap))
        using (var stream = new MemoryStream()) {
            var dc = g.GetHdc();
            try {
                // Ask only this HWND to paint. A screen crop could include overlapping private windows.
                if (!PrintWindow(h, dc, 2)) return new {error="Window does not support capture"};
            } finally { g.ReleaseHdc(dc); }
            if (!before.Same(new Reading(w, picture:true))) return new {error=Stale};
            bitmap.Save(stream, System.Drawing.Imaging.ImageFormat.Jpeg);
            return new {image=Convert.ToBase64String(stream.ToArray())};
        }
    }

    static Reading last;

    static object Run(Request r) {
        var prior = last;
        last = null;
        if (r.action == "list") return ListWindows(r);
        if (r.action == "picture") return Picture(r.window, new Reading(r.window, picture:true));
        if (r.action == "read") {
            last = new Reading(r.window, r.index < 0 ? null : prior.elements[r.index]);
            return new {last.controls, last.cut, last.omitted};
        }
        // Compare full, uncut state after the human wait. Invoke the original element, never a replacement by index.
        // A busy window looks different for a moment after it moved: look again, with the same whole comparison, before giving up.
        for (var tries = 1; ; tries++) {
            var same = false;
            try {
                var now = new Reading(r.window, prior.branch);
                same = now.Same(prior) && Automation.Compare(prior.elements[r.index].element, now.elements[r.index].element);
            } catch (Exception) { }                  // a busy window can fail to answer at all: that is no answer yet. Only looking is repeated, never the press
            if (same) return Act(r, prior.elements[r.index]);
            if (tries == 4) return new {error=Stale};
            System.Threading.Thread.Sleep(170);
        }
    }

    public static void Serve() {
        var json = new JavaScriptSerializer { MaxJsonLength=24000000 };
        var output = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush=true };
        string line;
        while ((line = Console.ReadLine()) != null) {
            try { output.WriteLine(json.Serialize(Run(json.Deserialize<Request>(line)))); }
            catch (Exception) { output.WriteLine(json.Serialize(new {error=Stale})); }
        }
    }
}
