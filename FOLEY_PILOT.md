# Agent SFX Studio: offline Foley pilot

This branch introduces an experimental opt-in command for local, genuinely
recorded CC0 sources. The existing `generate`, `verify` and Hermes plugin
are unchanged. No account, audio corpus, network, GPU, new package dependency,
or automatic game integration is included. Linux is the supported environment
for this pilot. The code cannot verify whether a claimed license or recording
history is true; check each original source yourself.

## Run

Use `sfx-forge foley --root /path/to/workspace --source-folder ingredients --folder audition --json`.
Both folder arguments are bare lowercase IDs. The source folder must contain
verified WAV masters and a `manifest.json` recipe like the following. Replace
the example metadata and hash with those of a real original recording; this is
not a bundled sound or an endorsed recording.

```json
{
  "format": "recorded-foley-recipe-v1",
  "event": "stone-step",
  "sources": {
    "stone-steps": {
      "title": "Original recording title",
      "author": "Original recordist",
      "url": "https://example.com/original-recording",
      "license": "CC0-1.0",
      "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
      "kind": "recorded",
      "sha256": "REPLACE_WITH_THE_ORIGINAL_WAV_SHA256"
    }
  },
  "takes": [
    {"id":"step-01","layers":[{"source":"stone-steps","first":8000,"end":24000,"offset_ms":0,"gain_db":-3}]},
    {"id":"step-02","layers":[{"source":"stone-steps","first":39000,"end":55000,"offset_ms":0,"gain_db":-3}]},
    {"id":"step-03","layers":[{"source":"stone-steps","first":72000,"end":88000,"offset_ms":0,"gain_db":-3}]}
  ]
}
```

The filename must be the source ID with `.wav`. Sample ranges are
`[first, end)` at the **source** sample rate. Layer one begins at 0 ms;
an optional second layer may start up to 250 ms later. Prefer different
recorded contacts over pitch-shifted copies. Mono signed PCM (16, 24, or 32 bit,
8–96 kHz), up to 16 MiB per source. Up to four sources, six two-second takes.
The host has no arbitrary path callback; only the human running the CLI sets
the root. Input and output open through the existing no-follow path helpers.

Exports are 44.1 kHz, 16-bit mono WAV with modest short edge fades, DC removal,
and a ceiling applied only if necessary. No artificial reverb or pitch changes.
The output manifest carries the matched input-byte hashes, source credits,
recipe hash, renderer version, per-take layers, exact WAV hashes and quality results.
Optional source metadata can record an `acquired_from` URL and whether the input
is an `original`, `derived`, or `unknown` representation. Matching input bytes
is not evidence that the file is a recorder’s original master. Same
recipe and source bytes with the same implementation and NumPy/SciPy build
are expected to reproduce the WAVs. This is not a cross-platform byte identity
promise, license proof, or aesthetic rating.

Use a fresh output folder/ID. Individual writes are atomic, not a multi-file
transaction; an interrupted pack without a complete manifest is not a result.
The existing synthesis `verify` intentionally does not interpret Foley
manifests. The pilot runs the delivery gate and verifies written output hashes
when rendering. No file is installed into a game by this command.

## Search a local catalog

`sfx-forge foley-search --root /path/to/workspace --folder catalog --action step --material stone --query "dry boot" --json`

The catalog folder's `manifest.json` contains
`{"format":"recorded-foley-catalog-v1","records":[...]}`. Each row has:
`id` (the source ID), `action`, `material`, `tags` (short descriptions), and
`recording` (the exact original/derived provenance object shown above).
Example action: `step`; example material: `stone`; example tags:
`["boot","dry","near","paving proxy"]`. Search uses local metadata, never a
download. Action and material are exact filters; every query word must appear
somewhere in the action, material, tags, title or author. Results contain the
recording object ready to copy into a render recipe. Only declared recorded
CC0 records with complete metadata are returned; uncertain and restricted
records are excluded. Re-check rights and input bytes separately.

## Listen in context without uploading audio

Open [studio/audition.html](studio/audition.html) directly in a Web Audio-capable
browser, then select 1–6 short PCM WAV files for each set. Optionally select an
10–120 second ambience WAV and set its playback level. Both sets play eight
steps at the same chosen cadence and start the same ambience at the same
position. “Play blind pair” randomizes order and keeps it hidden until playback
finishes. Use “Stop” to interrupt. Headroom is shared; approximate level match
changes volume across a whole set, not take by take. Confirm loudness by ear.
Cadence, level match, and ambience settings apply on the next playback.

The desk loads audio from local file pickers only. It does not write files,
transmit data, infer licensing, or modify an export. An audition is not an
in-game mix or approval to replace any asset. The page ships without recordings.

## Choose a cue before rendering

`sfx-forge cue-plan arcane-burst --json` describes the event, recommended
physical/recorded, hybrid or synthetic approach, and a short set of distinct
listening hypotheses. Other starters are `blade-swing`, `bow-release`, and
`stone-step`. These are deliberately curated **design briefs**, not rendered
audio. In a comparison vary one property at a time: a longer tail,
a different material texture, or a heavier perceived motion. Do not make
loudness, pitch, and timing all move together. Separate a motion cue from
a cue that confirms a hit; judge both in the actual intended event.

## Plain-language request to a curated set

`sfx-forge studio "footsteps on gravel" --library request-library --root /path/to/workspace --json`
returns the selected action, material, gait if stated, set rationale and
any assumption. Add `--folder my-takes` to render the planned set. Use
[the gravel walkthrough](examples/gravel/README.md) for a complete example.

This first decision engine supports a bounded English vocabulary for
footsteps on gravel, stone or wood. The configured library determines which
of those actually has a usable set. If pace is omitted, a unique default marked by the catalog curator is required. Explicit speed, material and other
qualifiers aren't silently replaced. When an exact set is missing or
several compete without a marked default, it returns a no-output result.
In the request path each pack has three separate recorded takes from the
same credited recording; duplicate time ranges, mislabeled recipe identity,
unverified input bytes or failed WAV checks stop the render. The curatorial
choice is not a model prediction about artistic quality.

## Use the same request engine in a browser

Start the local request studio:

```sh
sfx-forge studio-serve --root examples/gravel --library request-library
```

Open the loopback URL printed by the command on the same computer. Select
“Find a set” to inspect the choice without writing files, then “Render 3
takes” to save and audition them. The separate listening desk is for
side-by-side comparisons. It remains an offline file and has no installation
or upload step. Preview streaming holds the last four rendered sets for this server process;
exported packs remain in the workspace. Stop with Ctrl+C; this is not a
network service or hosted app. The renderer does not install any sound into
a game.
