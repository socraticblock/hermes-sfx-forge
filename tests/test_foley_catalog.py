import json

import pytest

from sfx_forge.cli import main
from sfx_forge.core import RequestRejected
from sfx_forge.foley_catalog import find_recordings


def catalog(root, duplicate=False):
    folder = root / "catalog"
    folder.mkdir()
    base = {"title": "Worn boot on a stone slab", "author": "Recordist",
            "url": "https://example.com/master", "license": "CC0-1.0", "kind": "recorded",
            "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
            "sha256": "0" * 64}
    def record(key, *, surface="stone", kind="recorded", license="CC0-1.0"):
        return {"id":key, "action":"step", "material":surface, "tags":["dry", "boot"],
                "recording":dict(base, kind=kind, license=license)}
    rows = [record("z-stone"),record("a-stone"),record("wood",surface="wood"),
            record("synthetic",kind="generated"),record("restricted",license="CC-BY")]
    if duplicate:
        rows.append(record("a-stone"))
    (folder / "manifest.json").write_text(json.dumps(
        {"format":"recorded-foley-catalog-v1","records":rows}),encoding="utf-8")


def test_catalog_cli_filters_ranks_and_limits_without_audio(tmp_path,capsys):
    catalog(tmp_path)
    assert main(["foley-search","--root",str(tmp_path),"--folder","catalog","--action","step",
                 "--material","stone","--query","dry boot","--limit","1","--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["matched"] == 2 and report["excluded_metadata"] == 2
    assert [x["id"] for x in report["matches"]] == ["a-stone"]
    assert report["matches"][0]["recording"]["license"] == "CC0-1.0"


def test_catalog_no_match_is_not_a_rights_approval(tmp_path):
    catalog(tmp_path)
    result = find_recordings("catalog",root=tmp_path,query="water wet")
    assert result["matches"] == [] and result["excluded_metadata"] == 2


def test_catalog_refuses_ambiguous_ids(tmp_path):
    catalog(tmp_path, duplicate=True)
    with pytest.raises(RequestRejected,match="duplicate catalog ID"):
        find_recordings("catalog",root=tmp_path)
