# Request walkthrough: gravel footsteps

These two manifests are a reproducible curated example, not a bundled recording
or a new license grant. The sample is [Joseph Sardin’s Footsteps on gravels #1](https://bigsoundbank.com/steps-on-gravels-s0510.html),
which the recordist labels CC0. Save the publisher's [mono BWF source](https://bigsoundbank.com/UPLOAD/bwf-en/0510.wav) as
`examples/gravel/gravel-recipe/sardin-gravel-0510.wav`; its SHA-256 is in the recipe.
The tool does not download anything. For a different source or changed source bytes,
audit the new recording, reselect its trim bounds and update its digest first.

### First listen, from a fresh checkout

From the repo root on Linux, install the tool. Downloading the single original
CC0 recording is explicit; the Studio itself makes no external calls.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install .
curl --fail --location 'https://bigsoundbank.com/UPLOAD/bwf-en/0510.wav' \
  --output examples/gravel/gravel-recipe/sardin-gravel-0510.wav
printf '%s  %s\n' 346f52d1529a960a849d480aba5de9fb0819936aeb85238c58cdb90a504bdbb8 \
  examples/gravel/gravel-recipe/sardin-gravel-0510.wav | sha256sum --check
sfx-forge studio-serve --root examples/gravel --library request-library
```

Open the local address printed in the terminal. Choose **Try gravel footsteps**.
If there is no recording yet, the desk names the file you need; return here,
check its hash and try again. You can also use the installed command line:

```sh
sfx-forge studio "footsteps on gravel" --root examples/gravel --library request-library --json
sfx-forge studio "footsteps on gravel" --root examples/gravel --library request-library --folder gravel-takes --json
```

The first invocation only plans; it reports the walking default without declaring the source file verified. The
second exports three different recorded contacts with source sample positions
and rights/provenance fields. It never installs those results in any game.
Try `"running footsteps on gravel"` or `"footsteps on stone"` against this
one-pack library: both should report no match, with no sound output. Load the
exported WAVs into the [listening desk](../../studio/audition.html) to compare
them with another set. The filename, hash and raw-wave QA do not certify taste.

### Listen, Keep, rebuild

In the local browser desk, submit `footsteps on gravel`
to hear the three distinct contacts in sequence. **Keep** downloads a ZIP containing
the WAVs, credits, exact recipe and result manifest. Previewing creates no saved pack.

The equivalent command-line export and rebuild are:

```sh
sfx-forge studio "footsteps on gravel" --library request-library --root examples/gravel --bundle gravel-walk.zip
sfx-forge studio-rebuild gravel-walk.zip --source-folder gravel-recipe --folder rebuilt-gravel --root examples/gravel
```

Keep does not bundle the raw source. To rebuild, retain the original local WAV with
the same filename and hash. The saved recipe replaces the need for the original source recipe file.
Rebuild verifies every saved member byte for byte. It accepts changed dependency
versions only if the output still matches exactly and records the difference;
`--strict-toolchain` also requires the original versions. It never substitutes
recordings or replaces an existing pack.

### Give the same sound a space

In the request desk, change **Space** while the same steps are playing. Dry is
the original recording. Stone Corridor adds close reflections; Vaulted Chamber
adds a longer tail. Keep stores the selected room as a separate `space.json` and
wet-only `space-ir.wav`. The three dry WAVs do not change. Use the game's own
room system or the supplied impulse response, not both on the same sound.

For agents, discover the stable IDs and pass the one you want. No prompt model,
API, or manual browser clicks:

```sh
sfx-forge studio-catalog --library request-library --root examples/gravel --json
sfx-forge studio-spaces --json
sfx-forge studio --action step --material gravel --gait walk --library request-library --root examples/gravel \
  --space stone-corridor --bundle gravel-corridor.zip --json
sfx-forge studio "footsteps on gravel" --library request-library --root examples/gravel \
  --space vaulted-chamber --bake-space --bundle gravel-vault.zip --json
```

Only ask for `--bake-space` to get drop-in processed WAVs under `baked/`. Those
are additional files, not replacements. `studio-rebuild` checks the stored room,
original WAVs and any baked WAVs against a deterministic render before writing
the restored pack with its room files and bakes. Room treatments are procedural mono effects, not measured
models of particular rooms.

### From gameplay events to a review

Ask your agent to export events from a short play session. A trace uses
`sfx-studio-event-trace-v1`, a `duration_ms` (up to 30 seconds), and an `events`
array of timestamps with a stable `cue` ID and `action`. Supply `material` and
`gait` from the game when known, not from a guess. Optionally mark
`priority: "important"`, `silent: true`, or a named `space`. Reuse an ID for the
same cue intent. The included sample is a simulated, engine-neutral trace.

```sh
sfx-forge studio-events examples/gravel/sample-events.json \
  --root examples/gravel --library request-library --out /tmp/sfx-first-review --json
```

Open `review.html` in that output folder to hear the audition or read
`report.json` from an agent. Matched footsteps use three real takes in rotation.
Unmatched events stay unfilled and are counted; intentionally quiet events are
not treated as gaps. Use `--ambience bed.wav` to hear the timeline over a local,
cue-free mono 44.1 kHz PCM16 bed. Set `--ambience-credit` to record its source
and only share a mix if the bed is cleared. The mix is for audition, not a shipped game mix
or a claim about what a player can hear.

After you decide a cue is right, run the same trace again with
`--approve gravel-walk --reviewed /tmp/sfx-first-review/review-receipt.json --out /tmp/sfx-kept-review`.
This is a separate dry-bank approval, not an A/B choice or mix approval. Listen
to the individual WAVs on the dry review page. Future runs can take its
`--approvals /tmp/sfx-kept-review/approvals.json`. An intact approved set stays
pinned even if the catalog default changes. Changed, new and missing material
stays visible; existing approvals are not replaced unless you explicitly
approve a candidate. A no-output run prints just the report. Nothing writes to
the game or calls an LLM.

### Compare against a current cue without changing the game

For a fairer listen, export a **cue-only** reference WAV aligned to the exact
same start and duration as the event trace. Add a separate, cue-free context
bed. Both inputs must be mono 44.1 kHz PCM16. Do not use a reference containing
the ambience as well, or the bed will play twice.

```sh
sfx-forge studio-events trace.json --root examples/gravel --library request-library \
  --reference-track current-cues.wav --reference-credit 'Current game cue, isolated capture' \
  --ambience clean-bed.wav --ambience-credit 'Captured game ambience' \
  --ambience-gain 0 --out /tmp/sfx-compare --json
```

Use 0 dB only for a bed already at its intended level. The player in
`review.html` switches A/B at the same point and uses the same ambience and
one shared peak-safety adjustment. A cue-only RMS or sample-peak gap of 3 dB
or more is flagged; this is not perceptual loudness matching. Match cues
beforehand if you want to compare texture rather than level;
only share tracks and context audio you have permission to share.


### Export what you actually approved

You do not need to repeat the text request or copy files from the review folder:

```sh
sfx-forge studio-export --approvals /tmp/sfx-kept-review/approvals.json \
  --root examples/gravel --library request-library --bundle game-audio.zip --json
```

Unpack the ZIP and use the cue IDs in `cue-map.json` to find each cue's WAV
files (paths are relative to the unpacked folder). Keep the credits and recipe
with the assets. Call your engine's sound player at the matching game event;
the Studio never edits your project. A named room approval maps to the exact
baked WAVs auditioned, with dry takes and the room settings included. Don't add
the same room a second time in the game.

The exporter stops before writing if an approved sound cannot be rebuilt exactly.
It will not pick the new catalog default, export unapproved cues, or replace a ZIP.
Use `--cue gravel-walk` to select an approved cue. For an approval file made by an
older Studio build, add `--trace` with the original event JSON to recover the
recorded intent.

Paired comparisons open blind. **Version 1** and **Version 2** switch at the
same playhead position; the identities are revealed when you choose a version
or **Neither**. Add `--review-note 'What should the player understand?'` for a
short listening prompt. Download the choice JSON, then pass it back as
`--decision comparison-choice.json` on a later render. It is reused only when
the exact pair and event timeline match. To approve a paired candidate, use
the same trace, reference and bed, the paired review receipt, the downloaded
choice, and `--approve`. Every exported take needs at least one complete,
non-silent placement before the end fade. Extend the recording if a take
is cut off. Keeping the current sound or choosing neither never approves,
exports, or installs a replacement. Older v1 receipts lack the review mode;
make a fresh receipt before signing off.

For a single confirmed mechanical latch release, an agent may use a curated
`action: "latch"` set with `material: "metal"`, `gait: null`, and one credited
take. The trace should trigger it only when the release succeeds. An unsounded
wall movement can be explicitly marked `silent: true`; a missing sound should
be left as a gap rather than substituted. The interactive request desk is still
a footstep pilot.
