"""Portable audition exports and verified, offline rebuilds."""
from __future__ import annotations

import hashlib
import io
import json
from zipfile import BadZipFile, ZipFile, ZipInfo

from .core import RequestRejected

from .foley import MAX_RECIPE, _require, _unique_keys, prepare_foley, write_foley
from .paths import validate_name
from .studio_space import space_extras

MAX_BUNDLE = 4 * 1024 * 1024
MAX_MANIFEST = 64 * 1024
DEPENDENCIES = ("numpy", "scipy")


def _json_bytes(obj):
    return (json.dumps(obj, indent=2, sort_keys=True) + "\n").encode()


def _bundle_entries(prepared, *, space="dry", bake=False):
    recipe, manifest, audio = prepared
    credits = [
        f"{key}: {source['title']} by {source['author']}\n"
        f"{source['url']}\n{source['license']} ({source['license_url']})"
        for key, source in sorted(manifest["sources"].items())
    ]
    entries = {"recipe.json": recipe,
            "manifest.json": _json_bytes(manifest),
            "CREDITS.txt": ("\n\n".join(credits) + "\n").encode(), **audio}
    extra, settings = space_extras(audio, space, bake=bake)
    if settings:
        _require(not set(entries) & set(extra), "room filename conflicts with a dry take")
        entries.update(extra)
        entries["space.json"] = _json_bytes(settings)
    return entries


def bundle_bytes(prepared, *, space="dry", bake=False):
    output = io.BytesIO()
    # Fixed ZIP metadata makes repeated exports reproducible.
    with ZipFile(output, "w") as archive:
        for name, data in _bundle_entries(prepared, space=space, bake=bake).items():
            archive.writestr(ZipInfo(name), data)
    return output.getvalue()


def rebuild_bundle(path, source_folder, folder, *, root=None, strict_toolchain=False):
    """Restore exact archive contents; permit differing dependency versions only if bytes match."""
    _require(type(strict_toolchain) is bool, "strict_toolchain must be a boolean")
    _require(validate_name(source_folder) != validate_name(folder),
             "source and output folders must differ")
    with open(path, "rb") as source:
        data = source.read(MAX_BUNDLE + 1)
    _require(len(data) <= MAX_BUNDLE, "studio ZIP exceeds size limit")
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            _require(len(names) == len(set(names)) and len(names) <= 17,
                     "unexpected or duplicate studio ZIP entries")
            for name, limit in (("recipe.json", MAX_RECIPE), ("manifest.json", MAX_MANIFEST)):
                _require(archive.getinfo(name).file_size <= limit, "studio ZIP metadata exceeds size limit")
            recipe = archive.read("recipe.json")
            expected = json.loads(archive.read("manifest.json"), object_pairs_hook=_unique_keys)
            settings = None
            if "space.json" in names:
                _require(archive.getinfo("space.json").file_size <= 4096, "space metadata exceeds limit")
                settings = json.loads(archive.read("space.json"), object_pairs_hook=_unique_keys)
                _require(isinstance(settings, dict) and isinstance(settings.get("id"), str)
                         and settings.get("mode") in ("baked", "separate"), "invalid space settings")
    except (BadZipFile, KeyError, NotImplementedError, ValueError, RecursionError, RuntimeError) as exc:
        raise RequestRejected("invalid studio ZIP") from exc
    _require(isinstance(expected, dict) and expected.get("recipe_sha256") == hashlib.sha256(recipe).hexdigest(),
             "saved recipe does not match its manifest")
    prepared = prepare_foley(source_folder, root=root, raw_recipe=recipe)
    recipe_bytes, current_manifest, audio = prepared
    archived_versions = {key: expected.get(key) for key in DEPENDENCIES}
    _require(all(isinstance(version, str) and 0 < len(version) <= 128
                 and version == version.strip() and version.isascii() and version.isprintable()
                 for version in archived_versions.values()), "invalid archived dependency versions")
    current_versions = {key: current_manifest[key] for key in DEPENDENCIES}
    toolchain_changed = archived_versions != current_versions
    _require(not (strict_toolchain and toolchain_changed),
             "archived NumPy/SciPy versions differ from the current toolchain")
    # Reconstruct the canonical archived manifest. Only the dependency labels
    # can differ; renderer, source data, QA and take hashes must still agree.
    archived_manifest = {**current_manifest, **archived_versions}
    _require(archived_manifest == expected,
             "rebuild does not match the saved manifest; check source recordings and renderer versions")
    space = settings["id"] if settings else "dry"
    bake = bool(settings and settings["mode"] == "baked")
    expected_entries = _bundle_entries((recipe_bytes, archived_manifest, audio), space=space, bake=bake)
    _require(set(names) == set(expected_entries), "studio ZIP is missing or adds files")
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            for name, content in expected_entries.items():
                _require(archive.getinfo(name).file_size == len(content)
                         and archive.read(name) == content,
                         f"saved file does not match exact rebuild: {name}")
    except (BadZipFile, NotImplementedError, RuntimeError) as exc:
        raise RequestRejected("corrupt or unsupported studio ZIP") from exc
    room_files = {name: value for name, value in expected_entries.items()
                  if name in ("space.json", "space-ir.wav") or name.startswith("baked/")}
    if toolchain_changed:
        current_manifest = {**current_manifest, "rebuild_toolchain": {
            "archived": archived_versions, "current": current_versions,
        }}
        prepared = (recipe_bytes, current_manifest, audio)
    return write_foley(prepared, folder, root=root, room_files=room_files)
