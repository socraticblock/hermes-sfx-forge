# Game Audio Studio roadmap

**Next milestone:** a first-time developer can judge one real cue in context and
use the exact result in a disposable game without help from the author. The
Studio succeeds even if the right decision is **keep current** or **neither**.

## Starting point

The preview can match curated recordings, audition timestamped events, compare
two sounds over the same bed, remember a blind choice, and export exact approved
WAVs with a cue map and credits. A small browser fixture has played the exported
gravel set. These are workflow checks, not creative approval or a public release.

The [first-run demo](examples/first-run/README.md) supplies a saved game trace,
two aligned versions and a disposable game that plays the exported cue map.
It runs from a source checkout; the installed package still includes the request
desk, not the demo. The earlier standalone gravel example still uses a simulated
trace.

## 1. Prove one complete first run

- [x] Capture the tiny game route, with a pause, eight gravel steps and five
  unmatched boardwalk steps.
- [x] Prepare a blind comparison with the example game's generated incumbent,
  real recorded gravel and a shared procedural outdoor bed.
- [x] Verify a clean Linux install, explicit source download, same-position A/B,
  and deliberate approval. Keeping current and choosing neither export nothing.
  The receiver plays the exact three approved WAVs; no boardwalk substitution.
- [ ] Watch a first-time listener complete the guide and see whether the cues
  are easy to judge. Headless Chromium verified playback and the download path
  at 390 px; it did not judge taste or test a physical phone speaker.

## 2. Validate one real one-shot in context

- [ ] Privately capture a short authorized game scene with a confirmed
  interaction, the following outcome, and an untriggered control. Review it
  on a phone with the actual scene mix.
- [ ] Ask one question: does the cue communicate the successful action
  without being mistaken for what happens afterward? Preserve the incumbent
  if there is no clear improvement.

**Pass:** The listener can tell when the interaction succeeds in context.
A dry preference and an approved asset are not approval of the game mix.
Nothing is installed in a live game as part of this milestone.

## 3. Remove the review handoff from the owner's job

The [agent workflow](AGENT_REVIEW.md) lets a coding assistant attach one
numbered comparison, receive a short reply and prepare the corresponding
credited export. The person does not move a ZIP or decision file between
chats. The Studio itself is still local: the agent supplies game timings,
the reference and context, delivers the clip, and receives the reply.

- [ ] Observe a fresh agent do the whole job for an unfamiliar team. Count
  capture and setup time, not just the time spent choosing on a phone.
- [ ] Confirm the reviewer can keep the current cue, say neither, or
  approve a candidate without any installation or manual file handoff.

## 4. Remove per-scene audio reconstruction

- [x] The [browser capture tap](SCENE_CAPTURE.md) records synchronized
  incumbent and context tracks plus event timing, gain, and playback rate.
- [x] Verify the tiny demo produces Studio inputs by walking the route,
  rather than reconstructing timing from a formula.
- [x] Validate a second browser game in a disposable local session, without
  shipping project-specific assets or changing live game code.

This first pass requires two explicit Web Audio buses in a 44.1 kHz
context. It is not a universal game or video capture tool.

## 5. Prepare a preview release for approval

- [ ] Repeat the documented first run and export from a clean checkout or
  installed distribution, whichever the guide promises. Test recoverable
  missing sources, stale choices, and changed approved bytes.
- [ ] Verify rights and credits for every shipped asset. Keep the old
  command compatible. State tested platforms and remaining limits clearly.
- [ ] Prepare a default-branch discovery link, a short preview note, and
  the release candidate. The owner decides when to merge, rename, or publish.

**Later, only when real traces justify it:** add another curated cue family or
a game-specific capture adapter. Defer video recognition, an in-app LLM, a
timeline editor, and a large catalog. Keep the offline core and exact export
working before widening scope.
