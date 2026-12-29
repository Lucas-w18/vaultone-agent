# Trend formats: keep the shape, bring your own story

A trend is a shape people already know, so they get the joke in one second. Its shape is free to use. Its original sound,
characters, footage and exact words belong to somebody: make your own.

## Is it worth joining?

1. Look it up today (web_search "<name> trend", then the newest results). When did it start, is it still growing, what changed
   this week? Most formats live two to six weeks. Late in the wave only a turn on the format still travels.
2. Watch or read three good ones. Write down: the first second, the length, how often the picture changes, the voice, the
   sound, the turn, the last line.
3. Say in one sentence what yours adds. "The same, about us" is not enough; "the rule turns against the person who told it" is.

Then add it below: name, date, shape, look, sound, why it works, how to build it.

## "In this town ..." (since November 2026)

- **Shape:** a flat narrator states one strange rule everybody follows, "except me". Three examples, each more absurd. Then
  "but not me": the narrator works, with short breaths of effort between the lines. A big day; everybody laughs; the thing
  nobody else can do wins it; silence. Then the turn: the whole town copies the narrator, and the narrator is alone again.
- **Look:** a toy town in simple 3D, blocky people, flat daylight. A new shot every 1 to 2 seconds. One word on screen at a time.
- **Sound:** a voice that never reacts, a little too fast. Breaths on the cut. A quiet plucked loop that stops dead at the win.
- **Why it works:** calm voice against absurd pictures; a rule clear in the first second; a turn that punishes the hero.
- **Length:** 35 s tells it, 60 to 75 s gives the turn room. About 3 words a second.
- **Build:** copy `scripts/toytown.example.json`, write your own rule and shots, then follow the head of `scripts/toytown.py`.
  People: shirt, legs, skin, hair, hat, bun, glasses, robot, tall. Places: street, road, room, kitchen, chapel, stairs, race. Doing: idle walk
  run carry climb dance cheer laugh point sit chew open feed lie tired off shrug proud clap. Anything else you add in the page.
- **Good rules** are true of people today and pushed too far: everybody has a robot for it, nobody finishes a sentence,
  everybody films it, grandmothers run the gym. Weak rules are only random.

## "Never do this to a ..." (toy road, since December 2026)

- **Shape:** a warning in the first second. Somebody in a hurry does it anyway, three times, each time worse. The viewer has seen what is at
  stake, he has not. Silence while it breaks. Then he arrives, and what he broke was for him. The last word leads back to the first.
- **Look:** the toy town on the `road`. Vehicles are cast members: `{"vehicle": "car|sport|van|scooter", "paint": "#e2574c", "cargo": "cake|boxes"}`; people ride with
  `{"who": "me", "in": "car", "do": "steer|rage|shock"}`. Vehicles do: drive, idle, honk, brake, spill, spilt; `"smoke": true`. `at` with four numbers drives them, face 180 comes back.
- **Captions:** `"pairs": true` in the story puts two or three short words together.
- **Build:** `scripts/toyroad.example.json` is the whole film (18 s). toytown.py prints STORY: and VOICE: lines, fix them.

## Cut-out history (a true story with drawn dolls, December 2026)

One voice says "I" from the first second, and what it says really happened. Read two sources first; say only what both agree on.
- **Shape:** the danger in the first line. Who, where, when in 5 s. One turn that goes against what everybody expects, said in four words with a second of
  quiet around it. What is usually left out. How it reaches the viewer's own life; the last line is for them.
- **Picture:** thick dark outlines, flat colour, one soft shadow, one light. A new place for every line, and the camera always travels: up from the boots,
  into the glasses, out over hundreds. One colour world per part (day, fire, night, paper, lamplight).
- **Build:** `scene.py take film-dolls myfilm`, rewrite the lines and the scenes, record the voice, `frame.py`, render, `narrate.py`, `bed.py wonder` under it.

## One frame, many years (a history told in one fixed frame, December 2026)

Everything stays in its place and only the picture changes, so the eye rests and the story can run fast. Good for "how X changed", before and after, a build
from start to finish.
- **Shape:** what everybody believes, with its best picture (2 s). "But the story starts nine years before that": the counter runs backwards through all the
  pictures to come, 2 s. Then forward, one step at a time, 3 to 7 s each. Near the end the oldest and newest side by side, a sentence that says what it
  means, and only then a person on the full screen.
- **Page:** black. From the top: a thin line with a dot that travels, the year large and light in a monospaced face beside one name in red, a square picture
  as wide as the page allows, a tiny grey line saying where the picture is from, then the spoken sentence in two lines. The bottom quarter stays empty for the app.
- **Words:** the whole sentence stands there in grey and turns white word by word with the voice. Nothing jumps.
- **Change:** the digits of the year roll like a counter, the name types itself, the new picture comes through thin upright blinds from one corner.
- **Every picture does one thing** the sentence says: a drawing draws itself, one photo becomes four, a red box finds the mistake, a prompt is typed, a clock
  runs in the corner, a stamp lands. A picture that only stands there is cut.
- **Build:** `scene.py take film-frame myfilm`, rewrite `film-frame.data.js`, record the voice, `frame.py`, render, `narrate.py`.
- **Honest:** real pictures with their source under them, or your own, named as such. A person made by AI is labelled.

## Shapes that come back every year

| Shape | The first second | The turn | How to build |
|---|---|---|---|
| Everybody but me | the rule | the hero becomes the rule | toy town |
| Ranking | number 5 is already good | number 1 is not what they expect | kinetic type or flat vector, a big number that stamps in |
| Day in the life of a thing | "6:00. The alarm goes off. I am the alarm." | the thing has feelings about you | clay or stick figure |
| What if | the impossible thing is already happening | the consequence nobody thought of | flat vector, checked facts |
| Which one wins | five marbles drop | the last one passes at the end | physics toy with a seed, sounds on every hit |
| Two people, one line each | the same face twice | the second one is right | stick figure or toy town, cut on every line |
| Explained badly | a confident wrong claim | it turns out nearly true | whiteboard doodle |

## Writing it

- Read it aloud with no picture. If the turn isn't clear from the words, the pictures won't save it.
- Specific beats big: "Grandma has not slept since March" beats "Grandma is very tired".
- Every example is a different person, place and size of shot. The third one is the most absurd and the shortest.
- One line may be cut from every script. Cut it.
