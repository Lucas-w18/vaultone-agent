from harness import receipt


def test_the_short_receipt_shows_what_the_last_sentence_hides_and_no_command():
    def call(tool, decision="do", is_error=False, **k):
        return {"tool": tool, "decision": decision, "is_error": is_error, "args": {"path": "a.txt", "command": "deploy --token x"}} | k
    said = receipt.short([call("write_file"), call("write_file"), call("bash", exit=1), call("bash"), call("web_fetch", is_error=True), call("bash", "never")])
    assert said == "1 files written, 1 commands FAILED (exit 1), 1 steps went wrong, 1 refused"
    assert receipt.short([call("bash")]) == ""
