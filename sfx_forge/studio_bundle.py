"""Portable audition exports and verified, offline rebuilds."""
from __future__ import annotations

import hashlib
import io
import json
from zipfile import BadZipFile, ZipFile, ZipInfo

from .core import RequestRejected

from .foley import MAX_RECIPE, _require, _unique_keys, prepare_foley, write_foley
from .paths import validate_name

MAX_BUNDLE = 2 * 1024 * 1024
MAX_MANIFEST = 64 * 1024


def _bundle_entries(prepared):
    recipe, manifest, audio = prepared
    credits = [
        f"{key}: {source['title']} by {source['author']}\n"
        f"{source['url']}\n{source['license']} ({source['license_url']})"
        for key, source in sorted(manifest["sources"].items())
    ]
    return {"recipe.json": recipe,
            "manifest.json": (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode(),
            "CREDITS.txt": ("\n\n".join(credits) + "\n").encode(), **audio}


def bundle_bytes(prepared):
    output = io.BytesIO()
    # Fixed ZIP metadata makes repeated exports reproducible.
    with ZipFile(output, "w") as archive:
        for name, data in _bundle_entries(prepared).items():
            archive.writestr(ZipInfo(name), data)
    return output.getvalue()


def rebuild_bundle(path, source_folder, folder, *, root=None):
    _require(validate_name(source_folder) != validate_name(folder),
             "source and output folders must differ")
    with open(path, "rb") as source:
        data = source.read(MAX_BUNDLE + 1)
    _require(len(data) <= MAX_BUNDLE, "studio ZIP exceeds size limit")
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            _require(len(names) == len(set(names)) and len(names) <= 9,
                     "unexpected or duplicate studio ZIP entries")
            for name, limit in (("recipe.json", MAX_RECIPE), ("manifest.json", MAX_MANIFEST)):
                _require(archive.getinfo(name).file_size <= limit, "studio ZIP metadata exceeds size limit")
            recipe = archive.read("recipe.json")
            expected = json.loads(archive.read("manifest.json"), object_pairs_hook=_unique_keys)
    except (BadZipFile, KeyError, NotImplementedError, ValueError, RecursionError, RuntimeError) as exc:
        raise RequestRejected("invalid studio ZIP") from exc
    _require(isinstance(expected, dict) and expected.get("recipe_sha256") == hashlib.sha256(recipe).hexdigest(),
             "saved recipe does not match its manifest")
    prepared = prepare_foley(source_folder, root=root, raw_recipe=recipe)
    _require(prepared[1] == expected,
             "rebuild does not match the saved manifest; check source recordings and renderer versions")
    expected_entries = _bundle_entries(prepared)
    _require(set(names) == set(expected_entries), "studio ZIP is missing or adds files")
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            for name, content in expected_entries.items():
                _require(archive.getinfo(name).file_size == len(content)
                         and archive.read(name) == content,
                         f"saved file does not match exact rebuild: {name}")
    except (BadZipFile, NotImplementedError, RuntimeError) as exc:
        raise RequestRejected("corrupt or unsupported studio ZIP") from exc
    return write_foley(prepared, folder, root=root)
