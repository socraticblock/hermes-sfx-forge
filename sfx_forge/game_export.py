"""Export approved cue banks and their local provenance, without game integration."""
from __future__ import annotations

import hashlib
import io
from pathlib import Path
from zipfile import ZipFile, ZipInfo

from .event_workflow import _digest, _load_approvals, _load_trace, _resolve
from .foley import _require
from .paths import validate_name, workspace_root
from .request_workflow import _load_index
from .studio_bundle import _bundle_entries, _json_bytes

FORMAT = "sfx-studio-approved-export-v1"
MAX_CUES = 16


def export_approved(approvals, *, library, root=None, trace=None, cues=(), bundle):
    """Create a new deterministic, cue-bank-only ZIP from exact saved decisions."""
    validate_name(library)
    decisions = _load_approvals(approvals)
    selected = [validate_name(cue) for cue in cues] if cues else list(decisions)
    _require(1 <= len(selected) <= MAX_CUES and len(set(selected)) == len(selected),
             "select 1–16 distinct approved cue IDs")
    _require(set(selected) <= decisions.keys(), "every selected cue must have a saved approval")
    trace_specs = _load_trace(trace)[3] if trace is not None else {}
    workspace = workspace_root(root)
    index = _load_index(workspace, library)
    cache, entries, mapping = {}, {}, {"format": FORMAT, "cues": {}}

    for cue in sorted(selected):
        decision = decisions[cue]
        spec = decision.get("intent") or trace_specs.get(cue)
        _require(spec is not None, f"legacy approval needs a trace for cue: {cue}")
        _require(_digest(spec) == decision["intent_sha256"]
                 and (cue not in trace_specs or _digest(trace_specs[cue]) == decision["intent_sha256"]),
                 f"intent changed for approved cue: {cue}")
        status, reason, match = _resolve(spec, decision, index, workspace, cache)
        _require(status == "approved", f"cannot reproduce approved cue {cue}: {status} ({reason})")
        desc, approved_audio, prepared = match
        _require(_digest(desc) == decision["asset_sha256"] and desc["set"] == decision["set"],
                 f"asset changed for approved cue: {cue}")

        prefix = f"cues/{cue}/"
        space = desc["space"]
        baked = space != "dry"
        pack = _bundle_entries(prepared, space=space, bake=baked)
        takes = []
        _require(len(desc["takes"]) == len(approved_audio), f"invalid approved bank: {cue}")
        for item, audio in zip(desc["takes"], approved_audio):
            path = ("baked/" if baked else "") + item["file"]
            _require(pack.get(path) == audio and hashlib.sha256(audio).hexdigest() == item["sha256"],
                     f"export differs from approved take: {cue}/{item['file']}")
            takes.append({"file": prefix + path, "sha256": item["sha256"]})

        row = {"set": decision["set"], "intent_sha256": decision["intent_sha256"],
               "asset_sha256": decision["asset_sha256"], "intent": spec,
               "space": space, "delivery": "baked" if baked else "dry",
               "recipe": prefix + "recipe.json", "manifest": prefix + "manifest.json",
               "credits": prefix + "CREDITS.txt", "takes": takes}
        if baked:
            row["space_settings"] = prefix + "space.json"
        mapping["cues"][cue] = row
        entries.update({prefix + name: data for name, data in pack.items()})

    entries["cue-map.json"] = _json_bytes(mapping)
    zipped = io.BytesIO()
    with ZipFile(zipped, "w") as archive:
        for name in sorted(entries):
            archive.writestr(ZipInfo(name), entries[name])
    with Path(bundle).open("xb") as output:
        output.write(zipped.getbuffer())
    return mapping
