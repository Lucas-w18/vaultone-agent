"""Teaching by showing. The recorder runs on a form of its own, far off the screen; no real click, no real window of the user."""
import io
import json
import os
import re
import subprocess
import time
from pathlib import Path

import pytest

from harness import teach
from tests.test_desktop import form, wait_for  # noqa: F401  (the fixture)

STEPS = [{"did": "window", "program": "EXCEL", "title": "Budget.xlsx"}, {"did": "click", "kind": "Button", "name": "Save", "value": ""},
         {"did": "click", "kind": "Button", "name": "Save", "value": ""}, {"did": "type", "kind": "Edit", "name": "Customer", "value": "Anna"},
         {"did": "password", "kind": "Edit", "name": "", "value": ""}, {"did": "key", "kind": "", "name": "Enter", "value": ""}]


class Fake:
    """The watcher's side of the pipe."""
    def __init__(self, steps, first=b'{"did":"ready"}\n'):
        self.stdout, self.stdin, self.ended = io.BytesIO(first + b"".join(json.dumps(s).encode() + b"\n" for s in steps)), io.BytesIO(), False

    def poll(self):
        return 0 if self.ended else None

    def kill(self):
        self.ended = True

    def wait(self):
        pass


def test_steps_in_words():
    assert teach.lines(STEPS).splitlines() == ['In EXCEL, window "Budget.xlsx":', '1. Double-click button "Save"', '2. Fill in "Customer": Anna',
                                               '3. Click a password field (what I typed there was not read)', "4. Press Enter"]


@pytest.mark.parametrize("text", ["-".join(("sk", "live", "4f9a8b7c6d5e4f3a2b1c0d9e")), "4111 1111 1111 1111"])
def test_a_key_or_card_number_never_reaches_the_model(text):
    out = teach.lines([{"did": "type", "name": "Note", "value": f"use {text} here"}])
    assert text not in out and "left out" in out and "use" in out


def test_one_recording_gives_one_message():
    t = teach.Teacher(lambda: Fake(STEPS))
    t.start()
    assert t.on
    with pytest.raises(ValueError, match="already"):
        t.start()
    message = t.stop()
    assert "skill_write" in message and 'Double-click button "Save"' in message
    assert not t.on and t.stop() == ""


def test_what_it_saw_waits_after_its_time_is_up():
    fakes = []
    t = teach.Teacher(lambda: fakes.append(Fake(STEPS)) or fakes[-1])
    t.start()
    fakes[0].ended = True
    assert t.on and "Customer" in t.stop()


def test_nothing_done_is_nothing_to_learn():
    t = teach.Teacher(lambda: Fake(STEPS[:1]))
    t.start()
    assert t.stop() == ""
    with pytest.raises(RuntimeError):
        teach.Teacher(lambda: Fake([], first=b"")).start()


DRIVER = r"""
$lesson=@'
using System;
using System.Windows.Automation;
public static class Lesson {
    static AutomationElement Part(AutomationElement form, string name) {
        return form.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.NameProperty, name));
    }
    public static void Give(IntPtr h) {
        var json = new System.Web.Script.Serialization.JavaScriptSerializer();
        var r = new Desktop.Recorder(s => Console.WriteLine(json.Serialize(s)));
        var form = AutomationElement.FromHandle(h);
        var here = new[] {"Paperwork", "Paperwork"};
        AutomationElement field = Part(form, "Customer"), masked = Part(form, "Private entry");
        r.Press(Part(form, "Rush"), here);
        r.Look(field, here);
        ((ValuePattern)field.GetCurrentPattern(ValuePattern.Pattern)).SetValue("Anna");
        r.Look(field, here);
        r.Look(masked, here);
        r.Press(masked, here);
        r.Press(Part(form, "Send"), here);
        r.Press(Part(form, "Send"), null);
    }
}
'@
Set-Content lesson.cs $lesson
Add-Type -Path DESKTOP,TEACH,lesson.cs -ReferencedAssemblies ($w+'WindowsBase.dll'),($w+'UIAutomationClient.dll'),($w+'UIAutomationTypes.dll'),System.Drawing,System.Web.Extensions
[Lesson]::Give([IntPtr]HANDLE)
"""


def test_it_reads_a_real_form_and_never_the_password(form, tmp_path):  # noqa: F811
    here = Path(teach.__file__).parent
    script = DRIVER.replace("HANDLE", (tmp_path / "handle").read_text()).replace("DESKTOP", f"'{here / 'desktop.cs'}'").replace("TEACH", f"'{here / 'teach.cs'}'")
    exe = Path(os.environ["SYSTEMROOT"], "System32/WindowsPowerShell/v1.0/powershell.exe")
    out = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Mta", "-Command", teach._START.rpartition("Add-Type")[0] + script], cwd=tmp_path, stdin=subprocess.DEVNULL,
                         capture_output=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW).stdout
    steps = [json.loads(x) for x in out.decode().splitlines()]
    assert [(s["did"], s.get("name"), s.get("value")) for s in steps] == [
        ("window", None, None), ("click", "Rush", ""), ("type", "Customer", "Anna"), ("password", "", ""), ("click", "Send", "")]
    assert b"masked-sample" not in out


def test_watching_starts_and_ends(form):  # noqa: F811
    began = time.monotonic()
    t = teach.Teacher(lambda: teach.powershell("[Desktop]::Watch(0.02)"))
    t.start()
    wait_for(lambda: t._process.poll() is not None)
    t.stop()
    assert time.monotonic() - began < 30


def test_no_key_is_looked_at_but_shortcuts():
    """What somebody types must not be readable from the keys: only the mouse, Enter, Ctrl, Alt and the listed letters with Ctrl are asked for."""
    source = Path(teach.__file__).with_suffix(".cs").read_text(encoding="utf-8")
    assert "SetWindowsHookEx" not in source and "GetKeyboardState" not in source
    asked = set(re.findall(r"GetAsyncKeyState\((\w+)\)", source)) - {"int"}
    assert asked == {"1", "13", "17", "18", "c", "i"}
    assert source.index("GetAsyncKeyState(17) & 0x8000") < source.index("GetAsyncKeyState(c)")
    assert "Password(e)" in source
