# First run: hear, decide, then try it in a game

A tiny browser game walks across gravel, pauses, and continues onto a
boardwalk. Compare two ways the gravel could sound. This is a disposable
example, not a FORNWARD integration or release.

## 1. Get to the blind comparison

From this source checkout on Linux, with Python 3.10+:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
python examples/first-run/demo.py prepare --download
```

Open the **Listen** address printed in the terminal. Press Play, switch
between Version 1 and Version 2, and listen for recognizable gravel on
each step. Both versions use the same game-event timing and outdoor bed.
Pick whichever does the job better, or **Neither**. Then download the
choice JSON. A choice does not install anything.

The game trace was saved from a run of the included browser game. The
incumbent is that example game's generated crunch. The challenger uses
three separate contacts from [Joseph Sardin's CC0 gravel recording][gravel].
The bed is procedural, not a microphone capture. The comparison matches
initial midrange cue energy approximately; it does not judge quality or
perceived loudness for you. The unfilled boardwalk cue should stay unfilled.

The only audio download is explicit and checked against the pinned SHA-256.
If you already have the [publisher's original WAV][wav], replace
`--download` with `--source /path/to/0510.wav`. A mismatched recording is
rejected before the demo is written. After setup, everything runs offline.
Reopen an existing demo with `python examples/first-run/demo.py serve`;
use `--out` to prepare or reopen a differently named output folder.

## 2. Export only if the challenger earns it

If you picked the current sound or **Neither**, stop. Nothing needs replacing.
If you preferred the challenger, deliberately approve it in a second terminal
with the same virtual environment active (use the path where you saved the choice):

```sh
python examples/first-run/demo.py approve ~/Downloads/comparison-choice.json
```

This verifies the choice still names the exact comparison you heard. It writes
`gravel-demo-output/game-audio.zip` and unpacks that same export into the example
game's `game-pack`. The ZIP contains the cue map, exact WAVs, credits and recipe.
It does not edit any other game. It will not replace an existing export.

## 3. Walk the route

Open the **Example game** address printed by the server. Click **Walk the route**.
After approval, the example reads `game-pack/cue-map.json` directly. You'll
hear the approved gravel on the first surface, the brief pause, then no
footsteps over the boardwalk. The bed continues. **Save event trace** exports
the engine-neutral event list used to build the demo. No account or model
is needed.

For an agent or another game, use the Studio's standard
[`studio-events` and `studio-export` commands][agent], not this demo helper.
The helper is included in the source checkout, not a standalone installed
package command.

[gravel]: https://bigsoundbank.com/steps-on-gravels-s0510.html
[wav]: https://bigsoundbank.com/UPLOAD/bwf-en/0510.wav
[agent]: ../gravel/README.md#from-gameplay-events-to-a-review
