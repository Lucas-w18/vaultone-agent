const test = require("node:test");
const assert = require("node:assert/strict");
const { voiceLevel, sentences, hasWords, plain } = require("../harness/gateway/static/voice.js");

function meter() {
  let state = { floor: .003, echo: 0, loud: 0, warmup: 250 };
  return (rms, duration, playing = false) => {
    const actions = [];
    for (let i = 0; i < duration; i += 25) {
      state = voiceLevel(state, rms, 25, playing);
      if (state.action) actions.push(state.action);
    }
    return actions;
  };
}

test("room noise, a click and a short pause don't send a turn", () => {
  const listen = meter();
  assert.deepEqual(listen(.018, 2000), []);
  assert.deepEqual(listen(.08, 75), []);
  assert.deepEqual(listen(.026, 500), []);
  assert.deepEqual(listen(.12, 350), ["start"]);
  assert.deepEqual(listen(.018, 875), []);
  assert.deepEqual(listen(.08, 200), []);
  assert.deepEqual(listen(.018, 875), []);
  assert.deepEqual(listen(.018, 25), ["end"]);
});

test("measure residual echo and require 250 ms of louder sound", () => {
  const listen = meter();
  listen(.002, 500);
  assert.deepEqual(listen(.03, 2000, true), []);
  assert.deepEqual(listen(.055, 300, true), []);
  assert.deepEqual(listen(.2, 225, true), []);
  assert.deepEqual(listen(.2, 25, true), ["interrupt"]);
  assert.deepEqual(listen(.002, 900), ["end"]);
  assert.deepEqual(listen(.02, 200), ["start"]);
});

test("streaming sentences preserve decimals, quotes and the unfinished tail", () => {
  const first = sentences("Ask Dr. Jones. It costs 3.");
  assert.deepEqual(first, { ready: ["Ask Dr. Jones."], rest: "It costs 3." });
  const next = sentences(first.rest + '14. "Really?!" Yes\nMore');
  assert.deepEqual(next.ready, ["It costs 3.14.", '"Really?!"', "Yes"]);
  assert.deepEqual(sentences(next.rest, true), { ready: ["More"], rest: "" });
});

test("discard silence and noise annotations, keep short answers", () => {
  for (const text of ["", "  ", "...", "[noise]", "(Music).", "[background noise]"]) assert.equal(hasWords(text), false);
  for (const text of ["No.", "5", "はい"]) assert.equal(hasWords(text), true);
});

test("formatting is not read aloud", () => {
  assert.equal(plain("- **Peas** go in `March`, see [the guide](https://a.b/c)"), "Peas go in March, see the guide");
  assert.equal(plain("Look at https://a.b/c?d now, snake_case stays"), "Look at a link now, snake_case stays");
  assert.equal(hasWords(plain("|---|---|")), false);
});
