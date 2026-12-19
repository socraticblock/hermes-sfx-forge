# Game audio studio (preview)

**Promise:** get a few purposeful, game-ready sound directions from a plain
description, compare them under the same playback conditions, and export
reproducible audio with a clear source history. No paid API or specific agent
should be required.

## Why sound families, not a bag of clips

A cue has a player-facing job. Ask what happened, when the player should hear
it, what it is made of, how often it repeats, and which other cues must stay
audible. A swing or release is not a confirmed impact. A charge must read while
charging, not imply damage. Layered magic can have a common recognizable
signature without every phase sounding identical. Frequent actions should not
have tails that pile up. Distinguishing cues by loudness alone obscures the mix.

A direction is a named aesthetic or gameplay trade-off, not a random seed.
Examples: compact and readable for repeated casts; a more resonant tail for
a rarer event; subtle recorded or synthesized texture without a louder
transient. Once a direction is accepted, natural take variation within that
direction is a separate step. A longer tail is not automatically stronger or
better.

## Workflow

1. Describe the job in ordinary words; settle on the event, cue phases,
   material/perspective, intended repetition, and sounds it must not cover.
2. Choose the cheapest convincing source: verified recorded Foley for physical
   texture; physically inspired resonance or other synthesis for controlled
   color; hybrid when each layer contributes. Don't use synthesis to disguise
   a poor recording. For inventions such as magic, artistic clarity outranks
   realism. [Physically-based sound synthesis background](https://soundlab.cs.princeton.edu/publications/2001_siggraph_ssp.pdf).
3. Render only two or three distinct directions. Keep the same event timestamps,
   listening cadence and rough loudness when testing an aesthetic difference.
   Label the hypothesis and what would make it fail; do not confuse repeatable
   output or clean technical QA with listening approval.
4. Compare the full action, then rapid repeats and the actual mix at player scale.
   Use phone speaker plus mono/headphones where relevant. Preserve critical
   timing, headroom, and clarity when music, ambience and action overlap.
5. Export dry masters, event/phase labels, recipe/renderer version, known source
   lineage and output checks. The receiving game still owns events, voices,
   gains, approved mix and integration. Nothing automatically replaces an asset.

## Build order and current boundary

- Offline foundation: search a small local recorded catalog, render
  reproducible Foley variations, validate WAVs and export provenance.
- Listening desk: compare local takes at equal cadence, optionally blind
  under the same bed. It is a standalone file, not game runtime or hosting.
- Request desk: type, listen at a sensible cadence, and keep a reproducible
  bundle. Room treatments stay separate unless explicitly baked.
- Gameplay event review: import a bounded timeline, audition exact matches over a
  local bed, find gaps, and carry forward only explicitly reviewed choices.
  Approved exports carry exact WAVs, cue IDs, credits and recipes to the game.
  Game capture adapters and broader source libraries are outside this slice.
- Later synthetic study: one arcane family with charge, release and
  impact; a small number of authored directions. Compare the whole event,
  including how release and sound-of-impact avoid blending together on repeat.
  Parts remain individually exportable. The study is not a generic prompt
  generator and does not claim recorded physical realism.
- Next, only once this workflow is convincing: a physical family that keeps
  motion/release and confirmed contact distinct, then a hybrid with a real
  source layer. Fewer polished families are more useful than hundreds of
  undifferentiated presets. Keep the old SFX Forge CLI and optional integration
  working while the tool matures.
- A public demo must have documented reusable rights or entirely generated
  audio, a clean install path, precise evidence labels, and no private game
  audio or restricted archive material. A branch is not a release.

**Quality bar:** can a developer who isn't a sound designer choose and export
one coherent family quickly, hear why alternatives differ in context, tell
exactly what is recorded or synthesized, and reproduce the selected result?
If not, improve that path before expanding the library.

## Catalog and search

Start with a small, browsable catalog of repeatable game cues, not a bulk
download. A starter pack and optional, explicitly installed local packs
are the product direction, not a description of what's included today.
The public demo currently starts with one curated gravel family. Private
game recordings and comparisons never become starter-pack assets by default.

Match the action, material, and any explicit constraints. Keep recorded
events separate from recipes built from recordings. Prefer a verified
recording candidate over a recipe for the same intent; if the preferred
source is not installed, explain the gap rather than silently replacing it.
Ask about direction only when that would change the cue. For example,
a stone gate rising, a metal latch releasing and a wooden chest opening
are three requests, not three results for the same keyword.

The [first-run demo](examples/first-run/README.md) is the entry point for
developers; it needs no fork, account or AI model. A hosted no-install
listen remains a release decision, not a prerequisite for testing locally.
