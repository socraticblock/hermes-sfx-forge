"""Route a supported plain-language request to an exact, reviewed Foley set."""

from __future__ import annotations

import json
import re

from .core import RequestRejected
from .foley import _object, _read, _require, _text, _unique_keys, prepare_foley, write_foley
from .paths import PathRejected, open_pack, validate_name, workspace_root
from .request_intent import interpret_request

INDEX_FORMAT = "recorded-foley-request-library-v1"
RESULT_FORMAT = "sfx-studio-request-result-v1"
MAX_INDEX_BYTES = 128 * 1024
CURATED_TAKE_COUNT = {"step": 3, "latch": 1}


def _load_index(root, library):
    with open_pack(root, library) as (_, fd):
        try:
            doc = json.loads(_read(fd, "manifest.json", MAX_INDEX_BYTES), object_pairs_hook=_unique_keys)
        except (ValueError, RecursionError) as exc:
            raise RequestRejected("invalid request library manifest") from exc
    _object(doc, "format sets", "request library")
    sets = doc["sets"]
    _require(doc["format"] == INDEX_FORMAT and isinstance(sets, list) and len(sets) <= 200,
             "expected a v1 request library with at most 200 curated sets")
    ids = set()
    for entry in sets:
        _object(entry, "id action material gait folder default reason", "curated set")
        for key in ("id", "action", "material", "folder"):
            validate_name(entry[key])
        _require((entry["action"] == "step" and entry["gait"] in ("walk", "run"))
                 or (entry["action"] == "latch" and entry["gait"] is None),
                 "curated sets support walking/running footsteps or one-shot latch releases")
        _require(type(entry["default"]) is bool, "default must be yes or no")
        _text(entry["reason"], "curator rationale")
        _require(entry["id"] not in ids, "duplicate curated set ID")
        ids.add(entry["id"])
    return sets


def handle_request(text, *, library, root=None, folder=None, audition=False, intent=None):
    """Plan without an output folder, or render one exact curated set."""
    validate_name(library)
    if folder is not None:
        validate_name(folder)
        _require(folder != library, "output folder must not be the library index")
    if intent is None:
        intent = interpret_request(text)
    result = {"format": RESULT_FORMAT, "status": intent["status"], "intent": intent,
              "assumptions": [], "reason": None, "selected": None}
    if intent["status"] != "understood":
        result["reason"] = "The request could not be resolved without guessing."
        return result
    workspace = workspace_root(root)
    choices = [
        item for item in _load_index(workspace, library)
        if item["action"] == intent["action"] and item["material"] == intent["material"]
        and (intent["gait"] is None or item["gait"] == intent["gait"])
    ]
    defaults = [item for item in choices if item["default"]]
    if not choices:
        result.update(status="no-match", reason="No curated recorded set matches the requested action, material and pace. Nothing was substituted.")
        return result
    if intent["gait"] is not None and len(choices) == 1:
        selected = choices[0]
    elif len(defaults) == 1:
        selected = defaults[0]
    else:
        result.update(status="needs-clarification", reason="No unique curatorial default for this request. Specify a pace or configure a single default.",
                      choices=[{"id": item["id"], "gait": item["gait"], "reason": item["reason"]} for item in choices])
        return result
    if intent["gait"] is None and selected["action"] == "step":
        result["assumptions"].append(f"No pace was specified; selected the curated {selected['gait']} set.")
    result.update(status="planned", selected=selected,
                  reason=("Exact action and material match; using one credited recording for three separate contacts."
                          if selected["action"] == "step" else
                          "Exact action and material match; using one credited one-shot release."))
    result["availability"] = "not-checked"
    if not audition and folder is None:
        result["reason"] = "Exact catalog match; local audio has not been checked."
        return result
    _require(folder != selected["folder"], "output folder must not be the source recipe")
    try:
        prepared = prepare_foley(selected["folder"], root=workspace, curated_event=selected["id"],
                                 curated_takes=CURATED_TAKE_COUNT[selected["action"]])
    except PathRejected as exc:
        cause = exc.__cause__
        filename = getattr(cause, "filename", None)
        if isinstance(cause, FileNotFoundError) and isinstance(filename, str) and re.fullmatch(
            r"[a-z0-9][a-z0-9_-]{0,39}\.wav", filename
        ):
            result.update(status="unavailable", availability="missing-source",
                          missing_source=filename,
                          reason=f"Missing {filename}. Put the original WAV in the {selected['folder']} folder "
                                 "inside your Studio root. See the gravel walkthrough in the README.")
            return result
        raise
    result["availability"] = "verified"
    if audition:
        result.update(status="rendered", manifest=prepared[1], _prepared=prepared)
    else:
        manifest = write_foley(prepared, folder, root=workspace)
        result.update(status="rendered", folder=folder, manifest=manifest)
    return result
