---
name: game-audio-review
description: Prepare a game sound comparison from actual events or an explicitly labeled reconstruction, get one human taste decision, and return the exact approved asset with credits. Use for requests such as fixing a gate sound or making gravel footsteps read correctly in a scene.
---

The human decides how it should feel. You do the reversible setup, source checks,
timing, preview, and offline handoff. Don't ask a reviewer to install the tool,
unpack a ZIP, or carry a JSON file between chats.

1. Identify the single gameplay job and where the actual event fires. Prefer a
   short event capture in a disposable build. Prepare a cue-only incumbent track
   aligned to that trace; add a separate cue-free bed when you can obtain one.
   If you have to reconstruct timing or context, label it. Don't call it a live
   capture. Don't add unrequested instrumentation to a user's production game.
2. Match the action, material and direction in the installed catalog. If it
   lacks a good match, follow [source discovery](../../SOUND_SOURCES.md) and
   its [source directory](../../sound-sources.json). For a sourcing request,
   show distinct, individually playable dry options before asking for any
   in-game capture; don't pad to a fixed count. Respect preview and export rights.
   A dry pick is permission to audition the selected option, not approval of the
   game mix. Use the paired review below only when scene context is needed.
   Distinguish recorded, designed and layered sounds; never invent a match.
3. Run `sfx-forge studio-review prepare` using the [agent guide](../../AGENT_REVIEW.md).
   Keep the full session token and returned file path together. Privately attach
   the phone WAV to the intended reviewer. Say that version 1 plays before the
   pause and version 2 after it. Don't reveal which one is the candidate before
   asking the reviewer. Send only audio cleared for that audience.
4. Accept a clear choice for that exact clip. Ask only if the version or which
   clip they're answering is ambiguous. Resolve the session yourself, saving a new
   bundle only if the reviewer selected the candidate. Keep-current and neither
   must not change the game. A listening choice is not authorization to edit,
   merge, deploy, or make the game assets public.
5. Give the authorized integrator the approved cue map, files and credits. Leave
   the game alone unless integration was approved separately. Report the
   result and any unresolved gaps; don't ask the owner to shuttle artifacts.

The Studio has no microphone, chatbot, or universal game capture adapter. The
host agent already receiving voice or chat messages supplies the reviewer's
explicit choice to the local CLI.
