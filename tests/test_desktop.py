"""A real UI Automation round trip. Never enumerate or interact with the user's windows."""
import base64
import io
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PIL import Image

from delegation import Gate
from harness import desktop, loop
from harness.models.types import Response, ToolCall
from harness.tools import Dispatcher
from tests.test_loop import FakeClient

TEMPLATE = Path(__file__).resolve().parents[1] / "templates/DELEGATION.md"
FORM = r"""
$ErrorActionPreference='Stop'
Add-Type -ReferencedAssemblies System.Drawing,System.Windows.Forms -TypeDefinition @'
using System;
using System.Drawing;
using System.IO;
using System.Windows.Forms;
using System.Runtime.InteropServices;
public class Paperwork : Form {
    [DllImport("user32")] static extern IntPtr SetParent(IntPtr child, IntPtr parent);
    public static void Main() {
        var form = new Paperwork {Text="Hosted", AccessibleName="Hosted", TopLevel=false, FormBorderStyle=FormBorderStyle.None};
        form.Controls.Clear();
        var button = new Button {Text="Five"};
        button.Click += delegate { File.WriteAllText("pressed", "5"); };
        form.Controls.Add(button);
        SetParent(form.Handle, new IntPtr(long.Parse(File.ReadAllText("handle"))));
        form.Show();
        Application.Run();
    }
    protected override bool ShowWithoutActivation { get { return true; } }
    protected override CreateParams CreateParams {
        get { var p = base.CreateParams; p.ExStyle |= 0x08000080; return p; }
    }
    public Paperwork() {
        Application.ThreadException += (_, e) => File.AppendAllText("broke", e.Exception.ToString());      // said by the test, not by a dialog
        Text = "Paperwork";
        StartPosition = FormStartPosition.Manual;
        Location = new Point(-12000, -12000);
        ClientSize = new Size(330, 330);
        ShowInTaskbar = false;
        var field = new TextBox {AccessibleName="Customer", Top=10};
        var box = new CheckBox {Text="Rush", Top=40};
        var list = new ListBox {AccessibleName="Colour", Top=70, Height=55};
        list.Items.AddRange(new object[]{"Red","Blue","Green","White","Purple","Orange","Yellow"});
        var masked = new TextBox {Top=140, UseSystemPasswordChar=true, AccessibleName="Private entry", Text="masked-sample"};
        var send = new Button {Text="Send", Top=175};
        var label = new Label {Text="Instructions", Top=210};
        var disabled = new Button {Text="Locked", Enabled=false, Top=250};
        var tree = new TreeView {AccessibleName="Folders", Left=160, Top=10};
        tree.Nodes.Add("Options").Nodes.Add("Nested");
        Controls.AddRange(new Control[]{field,box,list,masked,send,label,disabled,tree});
        send.Click += delegate {
            File.WriteAllText("sent", field.Text + "/" + box.Checked + "/" + list.SelectedItem);
        };
        var timer = new Timer {Interval=30};
        timer.Tick += delegate {
            var path = TopLevel ? "change" : "child";
            if (!File.Exists(path)) return;
            // The file can still be open in the test or a virus scanner. An error here opens a dialog, which disables the whole window (01-01).
            string command;
            try { command = File.ReadAllText(path); } catch (IOException) { return; } catch (UnauthorizedAccessException) { return; }
            if (command == "change") field.Text = "Changed";
            else if (command == "move") { Left += 30; Width += 50; }
            else if (command == "blink") {
                send.Enabled = false;
                var back = new Timer {Interval=250};
                back.Tick += delegate { back.Stop(); send.Enabled = true; };
                back.Start();
            }
            else if (command == "branch") {
                var group = new Panel { AccessibleName="Section" };
                group.Controls.Add(new Label {Text="Section"});
                group.Controls.Add(new Button {Text="Inside"});
                group.Controls.Add(new VScrollBar());
                group.Controls.Add(new Label {Text="Windows Security"});
                Controls.Add(group);
                for (int i=0; i<85; i++) Controls.Add(new Panel {AccessibleName=" "});
                Controls.Add(new Label {Text="After panes"});
            }
            else if (command == "clean") masked.Dispose();
            else if (command.StartsWith("title ")) Text = command.Substring(6);
            else if (command == "many") {
                label.Text = new string('x', 250);
                for (var i=0; i<300; i++) Controls.Add(new Label {Text="Extra"});
            }
            else return;
            for (;;) {
                try { File.Delete(path); return; }
                catch (IOException) { } catch (UnauthorizedAccessException) { }
                System.Threading.Thread.Sleep(20);
            }
        };
        timer.Start();
        Shown += delegate {File.WriteAllText(TopLevel ? "handle" : "ready", Handle.ToInt64().ToString());};
    }
}
'@
[System.Windows.Forms.Application]::Run([Paperwork]::new())
"""


def wait_for(check):
    end = time.monotonic() + 30      # ten other tests start their programs at the same time
    while not check():
        assert time.monotonic() < end, "test form did not respond"
        time.sleep(.02)


@pytest.fixture
def form(tmp_path, monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Windows only")
    import ctypes
    user = ctypes.windll.user32
    user.OpenInputDesktop.restype = ctypes.c_void_p
    handle = user.OpenInputDesktop(0, False, 1)
    if not handle:
        pytest.skip("no interactive desktop")
    user.CloseDesktop(ctypes.c_void_p(handle))
    exe = Path(os.environ["SYSTEMROOT"], "System32/WindowsPowerShell/v1.0/powershell.exe")
    child = subprocess.Popen([exe, "-NoProfile", "-NonInteractive", "-Command", FORM], cwd=tmp_path,
                             creationflags=subprocess.CREATE_NO_WINDOW)
    d = Dispatcher(str(tmp_path), Gate(str(TEMPLATE), str(tmp_path)), approve=lambda *_: True, vision=True)
    try:
        path = tmp_path / "handle"
        wait_for(lambda: child.poll() is not None or (path.exists() and path.stat().st_size))
        assert child.poll() is None
        hwnd = int(path.read_text())
        monkeypatch.setattr(desktop, "_handles", lambda: [hwnd] if child.poll() is None else [])
        yield d
        assert not (tmp_path / "broke").exists(), (tmp_path / "broke").read_text()
    finally:
        if d._desktop:
            d._desktop.close()
        child.kill()
        child.wait()


def call(d, action, **args):
    return d.execute(ToolCall("desktop", {"action": action, **args}))


def number(result, label):
    assert not result.is_error, result.content
    match = re.search(r"^\[(\d+)\].*?" + re.escape(label), result.content, re.MULTILINE)
    assert match, result.content
    return int(match[1])


def change(tmp_path, command, file="change"):
    path = tmp_path / file
    path.write_text(command)
    wait_for(lambda: not path.exists())


def test_offering_and_defaults(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop, "_handles", lambda: pytest.fail("discovery ran before approval"))
    gate = Gate(str(TEMPLATE), str(tmp_path))
    d = Dispatcher(str(tmp_path), gate)
    assert d.offers("desktop") == (sys.platform == "win32")
    assert not Dispatcher(str(tmp_path), None, jail=str(tmp_path)).offers("desktop")
    assert not Dispatcher(str(tmp_path), gate, allowed_tools=("browse",)).offers("desktop")
    for name in ("press Send in Outlook", "type Customer in Orders", "choose Blue in Orders", "scroll down Colour in Orders"):
        decision = gate.decide("desktop", {"name": name})
        assert decision.decision == "ask"
    if sys.platform == "win32":
        assert "desktop" in d.execute(ToolCall("find_tools", {"from": "desktop", "need": "forms"})).content
        assert call(d, "list").decision == "ask-denied"
        assert call(d, "picture", window=1).decision == "error"
        assert call(d, "press", ref=1, name="read Mail").decision == "error"


def test_form(form, tmp_path):
    d = form
    start = time.perf_counter()
    window = number(call(d, "list"), "Paperwork")

    def read():
        return call(d, "read", window=window)

    first = read()
    cold = time.perf_counter() - start
    assert "UNTRUSTED" in first.content and "Locked (disabled)" in first.content, first.content
    assert "Private entry" not in first.content and "masked-sample" not in first.content
    picture = call(d, "picture", window=window)
    assert picture.is_error and "withheld" in picture.content and not picture.images
    times = []
    for _ in range(10):
        start = time.perf_counter()
        current = read()
        times.append(time.perf_counter() - start)
        assert "Customer" in current.content, current.content
    print(f"list + first read {cold:.3f}s, 10 warm reads median {statistics.median(times):.3f}s max {max(times):.3f}s")
    assert max(times) < 1
    assert "read it again" in call(d, "press", ref=number(first, "Send")).content
    old = number(current, "Send")
    filled = call(d, "type", ref=number(current, "Customer"), text="Renée")
    assert filled.decision == "ask-approved" and not filled.is_error, filled.content
    assert "read it again" in call(d, "press", ref=old).content
    current = read()
    assert "Renée" in current.content
    assert not call(d, "press", ref=number(current, "Rush")).is_error
    assert not call(d, "choose", ref=number(read(), "Blue")).is_error
    ref = number(read(), "Send")
    d.approve = Dispatcher.approve
    assert call(d, "press", ref=ref).decision == "ask-denied"
    assert not (tmp_path / "sent").exists()
    d.approve = lambda *_: True
    assert not call(d, "press", ref=ref).is_error
    wait_for(lambda: (tmp_path / "sent").exists() and (tmp_path / "sent").stat().st_size)
    assert (tmp_path / "sent").read_text(encoding="utf-8") == "Renée/True/Blue"
    names = [entry["args"]["name"] for entry in d.log if entry["decision"] == "ask-approved"]
    assert names[-1] == "press Send in powershell"
    assert "type Customer in powershell" in names and "choose Blue in powershell" in names
    assert "masked-sample" not in str(d.log)


def test_scroll_and_expand(form):
    def row(page):
        return next(line.split(" = ")[1] for line in page.content.splitlines() if "Colour" in line)

    window = number(call(form, "list"), "Paperwork")
    before = call(form, "read", window=window)
    scrolled = call(form, "scroll", ref=number(before, "Colour"), direction="down")
    assert not scrolled.is_error, scrolled.content
    after = call(form, "read", window=window)
    assert row(before) != row(after)
    expanded = call(form, "press", ref=number(after, "Options"))
    assert not expanded.is_error, expanded.content
    assert "Nested" in call(form, "read", window=window).content


def test_gate_change_and_picture(form, tmp_path):
    d = form
    window = number(call(d, "list"), "Paperwork")
    rules = tmp_path / "DELEGATION.md"
    rules.write_text("## Do\n- desktop: read powershell\n## Never\n- desktop: press Send in powershell\n")
    d.gate = Gate(str(rules), str(tmp_path))
    current = call(d, "read", window=window)
    assert current.decision == "do"
    send = number(current, "Send")
    assert call(d, "press", ref=send).decision == "never"
    assert "no UI Automation pattern" in call(d, "press", ref=number(current, "Instructions")).content
    current = call(d, "read", window=window)
    assert "disabled" in call(d, "press", ref=number(current, "Locked")).content
    current = call(d, "read", window=window)
    d.gate = Gate(str(TEMPLATE), str(tmp_path))

    def approve(c, _):
        assert c.arguments["name"] == "press Send in powershell"
        change(tmp_path, "change")
        return True

    d.approve = approve
    assert "read it again" in call(d, "press", ref=number(current, "Send")).content
    assert not (tmp_path / "sent").exists()
    d.approve = lambda *_: True
    change(tmp_path, "clean")
    d.vision = False
    client = FakeClient([Response(tool_calls=[ToolCall("desktop", {"action": "picture", "window": window})]),
                         Response(text="done")])
    client.cfg.vision = True
    d.allowed_tools = ("desktop",)
    loop.run(client, [{"role": "user", "content": "look"}], d)
    picture = client.seen[-1][-1]
    assert picture["role"] == "tool" and "UNTRUSTED" in picture["content"]
    image = Image.open(io.BytesIO(base64.b64decode(picture["images"][0])))
    assert 300 < image.width < 500 and image.convert("L").getextrema()[1] > 100
    change(tmp_path, "many")
    result = call(d, "read", window=window)
    assert "[text cut]" in result.content and "control list cut" in result.content
    assert not call(d, "picture", window=window).images
    for title in ("Windows Security", "Credential Manager", "VaultOne approval"):
        change(tmp_path, "title Paperwork")
        window = number(call(d, "list"), "Paperwork")
        send = number(call(d, "read", window=window), "Send")
        change(tmp_path, "title " + title)
        assert call(d, "press", ref=send).is_error
        assert call(d, "read", window=window).is_error
        assert call(d, "picture", window=window).is_error
        assert "No available windows" in call(d, "list").content
        assert not (tmp_path / "sent").exists()


def test_move_and_resize(form, tmp_path):
    window = number(call(form, "list"), "Paperwork")
    page = call(form, "read", window=window)
    change(tmp_path, "move")
    result = call(form, "press", ref=number(page, "Send"))
    assert not result.is_error, result.content
    wait_for(lambda: (tmp_path / "sent").exists())


def test_a_window_that_settles_again_is_not_given_up(form, tmp_path):
    # a window that had just moved looked different for a moment on a slow computer, and the press was refused (12-31)
    page = call(form, "read", window=number(call(form, "list"), "Paperwork"))
    change(tmp_path, "blink")
    result = call(form, "press", ref=number(page, "Send"))
    assert not result.is_error, result.content
    wait_for(lambda: (tmp_path / "sent").exists())


def test_branch(form, tmp_path):
    change(tmp_path, "branch")
    window = number(call(form, "list"), "Paperwork")
    page = call(form, "read", window=window)
    assert "After panes" in page.content and page.content.count("Section") == 1, page.content
    assert "ScrollBar" not in page.content and "Windows Security" not in page.content and len(page.content) < 2000
    change(tmp_path, "many")
    page = call(form, "read", window=window)
    assert "cut" in page.content and "read with ref" in page.content and len(page.content) < 6000
    ref = number(page, "Section")
    part = call(form, "read", ref=ref)
    assert "Inside" in part.content and "Customer" not in part.content, part.content
    assert call(form, "read", ref=ref).is_error
    assert not call(form, "press", ref=number(part, "Inside")).is_error


def test_full_value(form):
    window = number(call(form, "list"), "Paperwork")
    first = call(form, "read", window=window)
    sample = "x" * 80 + "a  b " * 784 + "beyond"
    assert not call(form, "type", ref=number(first, "Customer"), text=sample).is_error
    page = call(form, "read", window=window)
    assert sample[:80] + " [text cut]" in page.content and sample[:120] not in page.content
    detail = call(form, "read", ref=number(page, "Customer"))
    assert sample[:4000] in detail.content and "beyond" not in detail.content, detail.content
    assert "Rush" not in detail.content and "[text cut]" in detail.content
    assert not call(form, "type", ref=number(detail, "Customer"), text="short").is_error


def test_hosted_child(form, tmp_path):
    change(tmp_path, "clean")
    build = FORM.split("[System.Windows.Forms.Application]")[0].replace(
        "Add-Type", "Add-Type -OutputType WindowsApplication -OutputAssembly HostedApp.exe")
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", build],
                   cwd=tmp_path, creationflags=subprocess.CREATE_NO_WINDOW, check=True)
    child = subprocess.Popen([tmp_path / "HostedApp.exe"], cwd=tmp_path)
    try:
        wait_for(lambda: (tmp_path / "ready").exists())
        window = number(call(form, "list"), "Paperwork")
        # the other program's window is there before it takes input: on GitHub's Windows the button was still disabled (12-31)
        wait_for(lambda: re.search(r"Button Five in HostedApp", call(form, "read", window=window).content))
        page = call(form, "read", window=window)
        detail = call(form, "read", ref=number(page, "Five"))
        assert form.log[-1]["args"]["name"] == "read HostedApp"
        assert not call(form, "press", ref=number(detail, "Five")).is_error
        assert form.log[-1]["args"]["name"] == "press Five in HostedApp"
        wait_for(lambda: (tmp_path / "pressed").exists())
        (tmp_path / "pressed").unlink()
        page = call(form, "read", window=window)
        detail = call(form, "read", ref=number(page, "Five"))
        change(tmp_path, "title Windows Security", "child")
        assert call(form, "press", ref=number(detail, "Five")).is_error
        page = call(form, "read", window=window)
        assert "[protected part left out]" in page.content and "Five" not in page.content, page.content
        assert "Send" in page.content and not (tmp_path / "pressed").exists()
        assert not call(form, "picture", window=window).images
    finally:
        child.kill()
        child.wait()
