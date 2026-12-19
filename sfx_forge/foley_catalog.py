"""Small offline index of locally curated Foley source records."""

from __future__ import annotations

import json
import re

from .core import RequestRejected
from .foley import _object, _read, _require, _text, _unique_keys, validate_recording_metadata
from .paths import open_pack, validate_name, workspace_root

CATALOG_FORMAT = "recorded-foley-catalog-v1"
MAX_CATALOG = 512 * 1024


def _words(value):
    return set(re.findall(r"[^\W_]+", value.casefold()))


def find_recordings(folder, *, root=None, action=None, material=None, query="", limit=8):
    """Filter eligible metadata. Never load, download, or certify audio bytes."""
    validate_name(folder)
    for value, label in ((action, "action"), (material, "material")):
        if value is not None:
            validate_name(value)
    _require(isinstance(query, str) and len(query) <= 120, "query is limited to 120 characters")
    _require(type(limit) is int and 1 <= limit <= 30, "limit must be 1..30")
    with open_pack(workspace_root(root), folder) as (_, fd):
        raw = _read(fd, "manifest.json", MAX_CATALOG)
    try:
        catalog = json.loads(raw, object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError) as exc:
        raise RequestRejected("invalid Foley catalog JSON") from exc
    _object(catalog, "format records", "catalog")
    records = catalog["records"]
    _require(catalog["format"] == CATALOG_FORMAT and isinstance(records, list)
             and len(records) <= 500, "expected a v1 catalog with up to 500 entries")
    hits, excluded, seen = [], 0, set()
    terms = _words(query)
    for record in records:
        _object(record, "id action material tags recording", "record")
        key = validate_name(record["id"])
        _require(key not in seen, f"duplicate catalog ID: {key}")
        seen.add(key)
        event_action = validate_name(record["action"])
        surface = validate_name(record["material"])
        tags = record["tags"]
        _require(isinstance(tags, list) and len(tags) <= 16, f"invalid tags: {key}")
        for tag in tags:
            _text(tag, "tag")
        try:
            validate_recording_metadata(key, record["recording"])
        except (ValueError, RequestRejected):
            excluded += 1
            continue
        if (action is not None and event_action != action) or (material is not None and surface != material):
            continue
        meta = record["recording"]
        title_terms = _words(meta["title"])
        tag_terms = _words(" ".join([event_action, surface, *tags]))
        if terms <= title_terms | tag_terms | _words(meta["author"]):
            score = 2 * len(terms & tag_terms) + len(terms & title_terms)
            hits.append((score, key, record))
    hits.sort(key=lambda x: (-x[0], x[1]))
    return {"format": CATALOG_FORMAT, "license_filter": "recorded CC0-1.0 only",
            "matched": len(hits), "excluded_metadata": excluded,
            "matches": [record for _, _, record in hits[:limit]],
            "note": "Local metadata only; input hashes and rights are not source certification."}
