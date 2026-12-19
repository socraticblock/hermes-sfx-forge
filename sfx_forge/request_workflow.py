"""Route a supported plain-language request to an exact, reviewed Foley set."""

from __future__ import annotations

import json
import re

from .core import RequestRejected
from .foley import (MAX_RECIPE, MAX_WAV, RECIPE_FORMAT, _object, _read, _require, _text,
                    _unique_keys, prepare_foley, write_foley)
from .paths import PathRejected, open_pack, open_regular, validate_name, workspace_root
from .request_intent import ONE_SHOTS, interpret_request

INDEX_FORMAT = "recorded-foley-request-library-v1"
RESULT_FORMAT = "sfx-studio-request-result-v1"
MAX_INDEX_BYTES = 128 * 1024
CURATED_TAKE_COUNT = {"step": 3, **dict.fromkeys(ONE_SHOTS, 1)}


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
        required = {"id", "action", "material", "gait", "folder", "default", "reason"}
        _require(isinstance(entry, dict) and required <= entry.keys() <= required | {"kind", "weight"},
                 "invalid curated set fields")
        for key in ("id", "action", "material", "folder"):
            validate_name(entry[key])
        _require((entry["action"] == "step" and entry["gait"] in ("walk", "run"))
                 or (entry["action"] in ONE_SHOTS and entry["gait"] is None),
                 "curated sets support footsteps and named mechanical one-shots")
        kind = entry.get("kind", "recording")
        _require(kind == "recording" or (kind == "recorded-recipe" and entry["action"] in ONE_SHOTS),
                 "only mechanical one-shots may use layered recording recipes")
        _require("weight" not in entry or (entry["action"] in ("gate-rise", "gate-lower", "gate-slide")
                                           and entry["weight"] in ("heavy", "light")),
                 "only a gate set may specify heavy or light")
        _require(type(entry["default"]) is bool, "default must be yes or no")
        _text(entry["reason"], "curator rationale")
        _require(entry["id"] not in ids, "duplicate curated set ID")
        ids.add(entry["id"])
    return sets


def describe_catalog(library, root=None):
    """List local sets and the presence of sources, without decoding or trusting them."""
    workspace = workspace_root(root)
    entries = _load_index(workspace, library)
    availability = {}
    for row in entries:
        folder = row["folder"]
        if folder in availability:
            continue
        try:
            with open_pack(workspace, folder) as (_, fd):
                recipe = json.loads(_read(fd, "manifest.json", MAX_RECIPE), object_pairs_hook=_unique_keys)
                _object(recipe, "format event sources takes", "catalog recipe")
                sources = recipe["sources"]
                _require(recipe["format"] == RECIPE_FORMAT and isinstance(sources, dict)
                         and 1 <= len(sources) <= 16, "invalid catalog sources")
                for name in sources:
                    with open_regular(fd, validate_name(name) + ".wav", max_bytes=MAX_WAV):
                        pass
            availability[folder] = "sources-present"
        except (OSError, ValueError, RecursionError) as exc:
            availability[folder] = ("missing-files" if isinstance(exc, FileNotFoundError)
                                    or isinstance(exc.__cause__, FileNotFoundError) else "unavailable")
    return {"format": "sfx-studio-catalog-v1", "sets": [
        {"id": row["id"], "action": row["action"], "material": row["material"], "gait": row["gait"],
         "default": row["default"], "reason": row["reason"], "kind": row.get("kind", "recording"),
         "availability": availability[row["folder"]],
         **({"weight": row["weight"]} if "weight" in row else {})} for row in entries]}


def prefer_recordings(choices):
    """An exact recording outranks a layered approximation for the same intent."""
    return [item for item in choices if item.get("kind", "recording") == "recording"] or choices


def prepare_curated(row, root):
    return prepare_foley(row["folder"], root=root, curated_event=row["id"],
                         curated_takes=CURATED_TAKE_COUNT[row["action"]],
                         layered_recipe=row.get("kind") == "recorded-recipe")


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
        result["reason"] = ("This request type is not searchable in the Studio catalog."
                            if intent["status"] == "unsupported" else "The request could not be resolved without guessing.")
        return result
    workspace = workspace_root(root)
    choices = [
        item for item in _load_index(workspace, library)
        if item["action"] == intent["action"] and item["material"] == intent["material"]
        and (intent["gait"] is None or item["gait"] == intent["gait"])
        and ("weight" not in intent or item.get("weight") == intent["weight"])
    ]
    choices = prefer_recordings(choices)
    defaults = [item for item in choices if item["default"]]
    if not choices:
        result.update(status="no-match", reason="No curated sound matches the requested details. Nothing was substituted.")
        return result
    if len(choices) == 1 and (intent["gait"] is not None or intent["action"] in ONE_SHOTS):
        selected = choices[0]
    elif len(defaults) == 1:
        selected = defaults[0]
    else:
        result.update(status="needs-clarification", reason="No unique curated set for this request. Specify the distinguishing detail or configure a single default.",
                      choices=[{"id": item["id"], "gait": item["gait"], "reason": item["reason"]} for item in choices])
        return result
    if intent["gait"] is None and selected["action"] == "step":
        result["assumptions"].append(f"No pace was specified; selected the curated {selected['gait']} set.")
    if intent.get("material_defaulted"):
        result["assumptions"].append("No material was supplied for the lever or latch; looking for a metal mechanism.")
    kind = selected.get("kind", "recording")
    result.update(status="planned", selected=selected, match_kind=kind, availability="not-checked",
                  reason=("A curated recipe for this action, assembled from recordings; not a recording of the complete action."
                          if kind == "recorded-recipe" else "Exact catalog match for the requested details."))
    if not audition and folder is None:
        result["reason"] += " Local audio has not been checked."
        return result
    _require(folder != selected["folder"], "output folder must not be the source recipe")
    try:
        prepared = prepare_curated(selected, workspace)
    except PathRejected as exc:
        cause = exc.__cause__
        filename = getattr(cause, "filename", None)
        if isinstance(cause, FileNotFoundError) and filename == selected["folder"]:
            result.update(status="unavailable", availability="missing-pack",
                          reason=f"The matching set is listed but its {selected['folder']} pack is not installed. Nothing was substituted.")
            return result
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
