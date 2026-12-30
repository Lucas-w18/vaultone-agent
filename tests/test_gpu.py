"""The model lock: a long run gives the model up between steps, and gets it back."""
import threading
import time

import pytest

from harness.gpu import LongTurn, give_way, in_use, lock_path, model_turn, pause, paused, using


class Client:
    activated = 0

    def activate(self):
        self.activated += 1


def test_a_long_run_lets_a_person_in_between_steps(tmp_path):
    order, waiting, client = [], threading.Event(), Client()

    def chat():
        with model_turn(str(tmp_path), timeout=20, on_wait=waiting.set, owner=True):
            order.append("chat")
    with LongTurn(str(tmp_path)) as turn:
        t = threading.Thread(target=chat)
        t.start()
        assert waiting.wait(10)
        order.append("step 1")
        time.sleep(1)                           # long enough for the waiter to say it is waiting
        turn.next_step(client)
        order.append("step 2")
    t.join(10)
    assert order == ["step 1", "chat", "step 2"]
    assert client.activated == 1                # the agent may have loaded another model


def test_a_step_costs_nothing_when_nobody_waits(tmp_path, monkeypatch):
    monkeypatch.setattr(LongTurn, "GAP", 60)
    client = Client()
    with LongTurn(str(tmp_path)) as turn:
        turn.next_step(client)
    assert client.activated == 0


def test_the_model_is_free_while_a_person_decides(tmp_path):
    with LongTurn(str(tmp_path)) as turn:
        with turn.released(), model_turn(str(tmp_path), timeout=0.1):
            pass
        with pytest.raises(TimeoutError), model_turn(str(tmp_path), timeout=0.1):
            pass


def test_the_lock_is_free_after_a_failed_run(tmp_path):
    try:
        with LongTurn(str(tmp_path)):
            raise RuntimeError("model error")
    except RuntimeError:
        pass
    with model_turn(str(tmp_path), timeout=0.1):
        pass


def test_a_run_that_had_to_wait_does_not_give_way_to_itself(tmp_path, monkeypatch):
    held, client = threading.Event(), Client()

    def agent():
        with model_turn(str(tmp_path)):
            held.set()
            time.sleep(1.5)
    t = threading.Thread(target=agent)
    t.start()
    assert held.wait(10)
    monkeypatch.setattr(LongTurn, "GAP", 60)
    with LongTurn(str(tmp_path)) as turn:
        turn.next_step(client)
    t.join(10)
    assert client.activated == 0


def test_the_phone_and_a_waiting_chat_can_see_who_has_the_model(tmp_path):
    home = str(tmp_path)
    assert using(home) is None and in_use(home) == "waiting for the model"
    with LongTurn(home, who="@builder", doing="Using generate_image"):
        now = using(home)
        assert (now["who"], now["doing"]) == ("@builder", "Using generate_image") and time.time() - now["since"] < 60
        assert in_use(home) == "waiting for the model: @builder is using it (Using generate_image)"
    assert using(home) is None
    with open(lock_path(home) + ".user", "w") as f:             # left behind by a process that was killed
        f.write('{"who": "@ghost", "doing": "", "since": 0}')
    assert using(home) is None


def test_a_pause_stops_an_agent_between_steps_and_it_goes_on_where_it_was(tmp_path):
    home, order, stepped, chatted = str(tmp_path), [], threading.Event(), threading.Event()

    def agent():
        with model_turn(home, who="@builder"):
            order.append("step 1")
            stepped.set()
            assert chatted.wait(10) or True
            assert give_way(lambda: order.append("memory freed"))
            order.append("step 2")

    t = threading.Thread(target=agent)
    t.start()
    assert stepped.wait(10)
    pause(True, home)
    assert paused(home) and using(home)["who"] == "@builder"     # still finishing its step
    chatted.set()
    with model_turn(home, who="Your chat", owner=True, timeout=20):
        order.append("chat")
        assert not give_way()                                    # the owner's own turn is never paused
        assert using(home)["owner"]
    with pytest.raises(TimeoutError), model_turn(home, owner=True, timeout=0.1), model_turn(home, owner=True, timeout=0.1):
        pass
    time.sleep(1)
    assert order == ["step 1", "memory freed", "chat"] and in_use(home) == "waiting: the GPU is paused"
    pause(False, home)
    t.join(10)
    assert order[-1] == "step 2" and using(home) is None and paused(home) is None


def test_a_run_that_starts_during_a_pause_waits_for_its_end(tmp_path):
    home, ran = str(tmp_path), []
    pause(True, home)

    def agent():
        with model_turn(home):
            ran.append(1)
    t = threading.Thread(target=agent)
    t.start()
    time.sleep(1)
    assert not ran
    pause(False, home)
    t.join(10)
    assert ran and not give_way()


def test_two_agents_do_not_trade_places_every_step(tmp_path):
    waiting, order, client = threading.Event(), [], Client()

    def other():
        with model_turn(str(tmp_path), timeout=20, on_wait=waiting.set):
            order.append("other")
    with LongTurn(str(tmp_path)) as turn:
        t = threading.Thread(target=other)
        t.start()
        assert waiting.wait(10)
        time.sleep(1)
        turn.next_step(client)
        order.append("step 2")
    t.join(10)
    assert order == ["step 2", "other"] and client.activated == 0


def test_a_job_handed_to_another_agent_lets_a_person_in_too(tmp_path):
    from harness import gpu
    did = []
    client = type("C", (), {"activate": lambda self: did.append("mine again")})()
    gpu.between_steps(client)                             # nobody holds a long turn: nothing to give up
    with LongTurn(str(tmp_path)) as turn:
        open(lock_path(str(tmp_path)) + ".waiting", "w").close()
        turn.GAP = 0
        gpu.between_steps(client)
        assert did == ["mine again"] and gpu._long is turn
    assert gpu._long is None


def test_resuming_works_while_agents_look_at_the_pause(tmp_path):
    home, over = str(tmp_path), threading.Event()

    def look():
        while not over.is_set():
            paused(home)
    readers = [threading.Thread(target=look) for _ in range(4)]
    for r in readers:
        r.start()
    try:
        for _ in range(100):
            pause(True, home)
            pause(False, home)
            assert paused(home) is None
    finally:
        over.set()
        for r in readers:
            r.join()


def _stand(home, order, name, **kind):
    waiting = threading.Event()

    def go():
        with model_turn(home, timeout=30, on_wait=waiting.set, who=name, **kind):
            order.append(name)
    t = threading.Thread(target=go)
    t.start()
    assert waiting.wait(10)
    return t


def test_a_self_test_stays_out_of_the_gaps_of_a_film(tmp_path, monkeypatch):
    from harness import gpu
    home, order = str(tmp_path), []
    monkeypatch.setattr(gpu, "QUIET", 3600.0)       # never by itself: once in ten the self-test asked just before the film let go and took the card on the old answer (12-30)
    with model_turn(home, soon=True):
        t = _stand(home, order, "self-test", spare=True)
    time.sleep(1)
    with model_turn(home, soon=True, timeout=30):
        order.append("the film's next step")
    monkeypatch.setattr(gpu, "QUIET", 0.0)
    t.join(30)
    assert order == ["the film's next step", "self-test"]


def test_the_line_goes_by_what_the_work_is_for_and_then_by_who_came_first(tmp_path, monkeypatch):
    monkeypatch.setattr("harness.gpu.QUIET", 0.0)
    home, order = str(tmp_path), []
    with model_turn(home):
        line = []
        for n, k in (("self-test", {"spare": True}), ("agent 1", {}), ("agent 2", {}), ("film 1", {"soon": True}), ("film 2", {"soon": True}), ("owner", {"owner": True})):
            line.append(_stand(home, order, n, **k))
            time.sleep(.05)                                         # two that come in the same tick of the clock are in no order
        time.sleep(1.2)
    for t in line:
        t.join(30)
    assert order == ["owner", "film 1", "film 2", "agent 1", "agent 2", "self-test"]


def test_an_agent_that_waited_an_hour_goes_before_a_new_film_and_a_dead_waiter_holds_nobody(tmp_path):
    import os

    from harness import gpu
    home, order = str(tmp_path), []
    dead = gpu._Place(lock_path(home), "owner", time.time())
    os.utime(os.path.join(dead.folder, dead.name), (1, 1))
    with model_turn(home):
        line = [_stand(home, order, "film", soon=True), _stand(home, order, "agent", since=time.time() - 3700)]
        time.sleep(1.2)
    for t in line:
        t.join(30)
    assert order == ["agent", "film"] and os.listdir(dead.folder) == []


def test_a_shift_of_hours_still_lets_a_film_in(tmp_path):
    home, order, client = str(tmp_path), [], Client()
    with LongTurn(home) as turn:
        turn._since = time.time() - 9 * 3600                     # it began long ago
        t = _stand(home, order, "film", soon=True)
        time.sleep(1.2)
        turn.next_step(client)
        order.append("step 2")
    t.join(10)
    assert order == ["film", "step 2"] and client.activated == 1


def test_it_is_written_down_what_the_time_went_to(tmp_path, monkeypatch):
    import json

    from harness import gpu
    home = str(tmp_path)
    monkeypatch.setattr(gpu, "SAMPLE", 0.05)
    monkeypatch.setattr(gpu, "_busy", lambda: 80)
    with model_turn(home, who="@builder", doing="a kit"):
        time.sleep(0.4)
    s = gpu.spent(home)["by"]
    assert [(b["who"], b["kind"], b["busy"], b["turns"]) for b in s] == [("@builder", "agent", 80, 1)] and 0.3 < s[0]["seconds"] < 3
    with open(tmp_path / "gpu-log.jsonl", "a") as f:             # began 30 hours ago and took 10: 4 of them lie in the last 24
        f.write("broken\n" + json.dumps({"at": time.time() - 30 * 3600, "who": "Studio", "doing": "", "kind": "soon", "seconds": 36000, "waited": 5, "busy": None}) + "\n")
    s = gpu.spent(home)
    assert s["by"][0]["who"] == "Studio" and abs(s["by"][0]["seconds"] - 4 * 3600) < 60 and s["by"][0]["busy"] is None and s["span"] == 24 * 3600
