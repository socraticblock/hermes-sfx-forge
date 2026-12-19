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
