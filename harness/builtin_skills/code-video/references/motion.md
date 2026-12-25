# motion.js: every call

A page is `<section>`s, 1080x1920 each, plus a list of calls with times in seconds. Everything is a function of t; you never write a loop.

```html
<!doctype html><meta charset="utf-8"><script src="motion.js"></script>
<section id="one">
  <div class="huge" id="h1" style="position:absolute;left:80px;top:170px;width:920px"><div data-fit>ONE COIN.</div></div>
  <svg width="1080" height="1920"><circle id="coin" cx="540" cy="1100" r="300" fill="var(--pop)"/></svg>
</section>
<section id="two" data-ground="night">...</section>
<script>
film(12, { accent: "#d8431f" });
words("#h1", -1, { out: 2.4 });
cut(3, "#two", { match: ["#coin", "#sun"] });
</script>
```

| Call | Options |
|---|---|
| `film(seconds, {accent, paper, ink, size, grain, blur, steps})` | first call. One accent colour makes the rest. size [1920,1080] for wide. grain 0 to 2, blur 0 to 1. `steps: 12`: stop motion, 12 poses a second; an element with `data-boil` trembles like paper put down again |
| `words(what, at, {how, by, every, out, order})` | how: rise (default), drop, blur, ink, slam, grow, cut. by: word, letter, line. out: when it leaves. at -1: there from frame one |
| `move(what, at, {...})` | x y scale sx sy turn rx ry z skew show blur draw count wght wdth or any `--name`. `y: [200, 0]` from, to; `y: 200` from where it is now. for: seconds. every: gap between several. order: end, centre. pivot: "50% 100%" or [x, y] of the drawing. drag: 8 lets it trail. as: n => text for count. stay: true if it is on screen before it moves |
| `look(at, where, {fill, for, at, tilt})` | camera of the `.world` in that section. where: "#thing", "all", [centre x, centre y, width seen], or a function of t. fill: share of the frame the thing takes. `at: [.5, .6]`: where in the frame. Layers: several `.world` with `data-depth=".4"` (far) or `"1.4"` (near) |
| `cut(at, "#section", {...})` | nothing: hard cut. `match: ["#a", "#b"]`: a becomes b, for two things of the same shape. `from: "#button"`: the button grows into the next scene; give that section its colour. `push: "up"` |
| `each((t, frame) => ...)` | draw anything yourself: `P(t, a, b)` goes 0 to 1 between two times, `ease(p, "glide")`, `through(t, [[0, 5], [2, 9]])` one smooth path through values, `mix(a, b, k)`, `now("#x", "y", t)` where a move has got to. Set a changing number only `if (t === frame)` |
| `sound(name, at, volume)` | a file beside the page, or tick click tap pop knock thud hit whoosh air paper swell key bell note:E5. Its loudest moment lands on `at` |
| `beat(100, .2)` | gives `b`; `b(4)` is the time of beat 4 at 100 a minute, the first at .2 s |

Eases: settle (arrivals, the default), glide (camera, heavy things), leave (exits, picked by itself when show or scale goes to 0),
snap, bounce, swing (draws back first), linear (only for what never stops); or a number .4 to 1 for a spring, or four bezier numbers.

Colours in every section: `var(--bg) --fg --pop --soft --line --accent --on`; pop and soft are already checked for contrast. Grounds:
`data-ground="paper | night | accent | deep | tint"`. Type: `huge` (condensed poster), `title`, `serif`, `text`, `num`, `code`; `data-fit` on a line makes
it as wide as its box. Text inside a picture that nobody has to read: `data-prop`.

## Moves worth stealing

- The headline leaves at 2.4, the picture moves at 2.6, the next headline comes at 3.1. Never both at once.
- Steps that speed up: `[.3, .7, 1, 1.25, 1.45].forEach((at, i) => move("#list", at, {y: -140 * (i + 1), for: .3}))`, then stop on the one that matters.
- A tap: finger glides in 1 s, `scale: .78, for: .12`, the button `scale: .93` 0.02 s later, then `cut(..., {from: "#button"})`.
- A chart that zooms out: frame width and height as `mix(a, b, wide)` or `a * (b / a) ** wide` with one `wide = ease(P(t, 5, 11), "glide")`.
- A number and its picture come from the same variable, so they can't disagree.
