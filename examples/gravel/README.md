# Request walkthrough: gravel footsteps

These two manifests are a reproducible curated example, not a bundled recording
or a new license grant. The sample is [Joseph Sardin’s Footsteps on gravels #1](https://bigsoundbank.com/steps-on-gravels-s0510.html),
which the recordist labels CC0. Save the publisher's [mono BWF source](https://bigsoundbank.com/UPLOAD/bwf-en/0510.wav) as
`examples/gravel/gravel-recipe/sardin-gravel-0510.wav`; its SHA-256 is in the recipe.
The tool does not download anything. For a different source or changed source bytes,
audit the new recording, reselect its trim bounds and update its digest first.

From the repo root (the documented Linux CLI):

```sh
sfx-forge studio "footsteps on gravel" --root examples/gravel --library request-library --json
sfx-forge studio "footsteps on gravel" --root examples/gravel --library request-library --folder gravel-takes --json
```

The first invocation only plans and reports the stated walking default. The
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
the same filename and hash. The saved recipe replaces the need for the original
source recipe file. The rebuild checks the manifest and WAV hashes (including
renderer and library versions) before writing to a new output folder. It will not
silently substitute recordings or replace an existing pack.

### Give the same sound a space

In the request desk, change **Space** while the same steps are playing. Dry is
the original recording. Stone Corridor adds close reflections; Vaulted Chamber
adds a longer tail. Keep stores the selected room as a separate `space.json` and
wet-only `space-ir.wav`. The three dry WAVs do not change. Use the game's own
room system or the supplied impulse response, not both on the same sound.

For agents, discover the stable IDs and pass the one you want. No prompt model,
API, or manual browser clicks:

```sh
sfx-forge studio-spaces --json
sfx-forge studio "footsteps on gravel" --library request-library --root examples/gravel \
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
cue-free mono 44.1 kHz PCM16 bed. The mix is for audition, not a shipped game mix
or a claim about what a player can hear.

After you decide a cue is right, run the same trace again with
`--approve gravel-walk --reviewed /tmp/sfx-first-review/report.json --out /tmp/sfx-kept-review`.
The reviewed report pins the audio and intent you actually heard. Future runs can take its
`--approvals /tmp/sfx-kept-review/approvals.json`. An intact approved set stays
pinned even if the catalog default changes. Changed, new and missing material
stays visible; existing approvals are not replaced unless you explicitly
approve a candidate. A no-output run prints just the report. Nothing writes to
the game or calls an LLM.
