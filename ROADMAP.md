# Game Audio Studio roadmap

**Next milestone:** a first-time developer can judge one real cue in context and
use the exact result in a disposable game without help from the author. The
Studio succeeds even if the right decision is **keep current** or **neither**.

## Starting point

The preview can match curated recordings, audition timestamped events, compare
two sounds over the same bed, remember a blind choice, and export exact approved
WAVs with a cue map and credits. A small browser fixture has played the exported
gravel set. These are workflow checks, not creative approval or a public release.

The current first-listen example gets a developer to gravel audio from a source
checkout. Its bundled trace is simulated. To try A/B, the developer still has to
make and align a reference track. The installed package includes the request
desk but not the demo manifests. Those are the first gaps to close.

## 1. Build one complete example that ships no private assets

- [ ] Record a short event trace from a tiny example game. Include an audible
  cue, a pause, and at least one intentional silence or unmatched event.
- [ ] Prepare a documented, rights-cleared incumbent and a genuinely different
  candidate. Use the same timing and context for both. Label reconstructed
  context as such; don't imply it is a capture.
- [ ] Provide one command or launch path after setup that opens the blind
  player. Supply the reference and timing rather than making the newcomer
  assemble them. Keep any asset download explicit and verify its hash.
- [ ] Document install-to-listen, choose, approve deliberately, export, and
  play the map in the receiver. The Studio must never edit the game.

**Pass:** From a clean documented Linux setup, someone new can hear both
versions and explain which does the game's job better without author help.
Record time to first audio and any detours. Keeping current or choosing neither
produces no replacement. A separate explicit approval exports only matching
bytes, and the receiver plays them from the map. Unmatched cues stay unmatched.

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

## 3. Prepare a preview release for approval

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
