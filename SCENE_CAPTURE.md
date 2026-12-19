# Capture a browser game cue for Studio review

The browser tap records one selected cue bus and the rest of a scene as two
aligned tracks. It uses the game's Web Audio clock, not a microphone, frame
count, inferred cadence, or video. One short run supplies the inputs for
[the agent review workflow](AGENT_REVIEW.md).

## Connect it in a disposable build

Serve [capture.mjs](studio/capture.mjs) and
[capture-worklet.mjs](studio/capture-worklet.mjs) together on localhost or HTTPS.
Use a running **44.1 kHz Web Audio context** that the game has unlocked.
Give the tap two different existing audio outputs in that context:

- **Current cue:** only the sound under review, as the game actually plays it.
- **Context:** balanced music, ambience, and other effects, without that cue.

Keep their existing connections to the speakers. The tap adds silent recording
connections. In a simple linear mixer, tap each after the desired review gain.
If shared compression, sidechain ducking or spatial audio makes the tracks
dependent, document that limitation; a mono two-track preview cannot recreate
every aspect of the real mix. Use real playtest clips if an isolated comparison
would be misleading. An already-mixed recording is not a valid two-bus input.

```js
import { startSceneCapture } from "./capture.mjs";

// Call from an opt-in review harness after the game starts the AudioContext.
// Use game-owned buses, not the context destination.
const capture = await startSceneCapture({
  context: audioContext, current: footstepBus, ambience: otherAudioBus,
  durationMs: 6000, label: "Courtyard walk",
});
```

In the existing playback method, after the game's source has successfully been
scheduled, give the recorder the **same** scheduled time and effective review
gain/rate. Do not replace movement or derive step timing from animation speed.

```js
// Inside the game's existing cue playback callback:
if (capture && when >= capture.startTime && when < capture.endTime) {
  capture.mark({ when, cue: "courtyard-steps", action: "step",
    material: "stone", gait: "walk", gain: stepGain, rate: stepRate });
}
```

The clock values are in audio-context seconds; the saved event trace uses
relative integer milliseconds. The captured span can be 0.5–30 seconds. Allow
the sound to finish near the end of the take rather than deliberately cutting
off its tail. Start with one cue. Leave sounds the game did not play out of the
trace. Event gain and rate affect the candidate audition, **not** the captured
reference or the exported dry sound files.

When `capture.done` resolves, save the trace object as `trace.json`, the
`referenceWav` bytes as `current.wav`, and the `ambienceWav` bytes as
`ambience.wav`. In an agent-run browser, read these values programmatically.
No player has to download anything. An application can also offer local
downloads, as the example route does.

## Compare and hand off

```sh
sfx-forge studio-review prepare trace.json \
  --library request-library --root ./local-cue-library \
  --cue courtyard-steps --reference-track current.wav \
  --reference-credit 'Captured game cue bus' \
  --ambience ambience.wav --ambience-gain 0 \
  --ambience-credit 'Captured context, selected cue removed by routing' \
  --out courtyard-review --json
```

A zero bed adjustment preserves the captured mix balance; the Studio can
apply one common peak safety trim. It does not automatically match perceived
loudness. If a candidate is noticeably louder, fix or disclose the mismatch
before seeking a taste decision. Share the review audio privately, retain
the session token, and collect the decision as described in the agent guide.
The capture and review never publish or install anything.

## Try the tiny game

Follow the [first-run walkthrough](examples/first-run/README.md). Open
**Example game**, then use **Capture this walk**. The gravel source starts
in the running browser while the example's context runs on its separate bus.
The example is a disposable demonstration, not a capture or audio integration
of any commercial game.
