"""A local, blind listening handoff. Only the phone WAV and prompt go to the listener."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
from tempfile import TemporaryDirectory

from .event_workflow import CHOICE, _data, run_events
from .foley import _require
from .game_export import export_approved
from .paths import validate_name, workspace_root
from .review_media import create_phone_preview

FORMAT = "sfx-studio-review-session-v1"
PENDING = "sfx-studio-resolution-pending-v1"
PROMPT = "Listen to both versions. Reply first, second, or neither."
_CHOICES = {k: value for value, keys in (
    ("1", ("1", "one", "first", "the first", "the first one", "version 1", "version one")),
    ("2", ("2", "two", "second", "the second", "the second one", "version 2", "version two")),
    ("keep-current", ("keep-current", "keep current", "keep the current sound")),
    ("neither", ("neither", "neither one", "neither version")),
) for k in keys}


def _encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=True, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def _id(obj):
    return hashlib.sha256(_encode(obj)).hexdigest()


def _hash(path, limit=64 * 1024 * 1024):
    info = path.stat()
    _require(stat.S_ISREG(info.st_mode) and info.st_size <= limit, "review file exceeds limits or is not a regular file")
    h = hashlib.sha256()
    with path.open("rb") as f:
        n = 0
        for chunk in iter(lambda: f.read(65536), b""):
            n += len(chunk)
            _require(n <= limit, "review file exceeds limits")
            h.update(chunk)
    return h.hexdigest()


def _snapshot(report, receipt, cue):
    rows = [row for row in report["cues"] if row["approval_token"] is not None]
    _require([r["cue"] for r in rows] == [cue],
             "prepare exactly one auditionable cue, matching the requested cue; nothing was approved")
    complete = set(rows[0]["fully_presented_takes"])
    _require(complete == {take["file"] for take in rows[0]["match"]["takes"]},
             "review is incomplete: to audition every take, each needs a complete placement before the end fade")
    play = report["playback"]
    return {"pair": play["comparison"]["pair_sha256"], "order": play["comparison"]["order"],
            "receipt": _hash(receipt), "reference": play["reference"],
            "ambience": play["ambience"], "assignments": play["assignments"],
            "bank": rows[0]["match"], "auditioned_takes": rows[0]["fully_presented_takes"]}


def prepare_session(trace, *, library, root, reference, out, cue, ambience=None,
                    ambience_gain_db=0, reference_credit=None, ambience_credit=None, review_note=None):
    """Create an exclusive local session; a saved session_id identifies the exact audition."""
    cue = validate_name(cue)
    _require(reference is not None, "a current reference track is required")
    dest = Path(out).absolute()
    opts = {"root": str(workspace_root(root)), "library": validate_name(library),
            "reference": str(Path(reference).resolve(strict=True)),
            "ambience": str(Path(ambience).resolve(strict=True)) if ambience is not None else None,
            "ambience_gain_db": ambience_gain_db if ambience is not None else -18.0,
            "reference_credit": reference_credit, "ambience_credit": ambience_credit,
            "review_note": review_note}
    trace = str(Path(trace).resolve(strict=True))
    dest.mkdir(exist_ok=False)
    try:
        review = dest / "review"
        report = run_events(trace, **opts, output=review)
        snap = _snapshot(report, review / "review-receipt.json", cue)
        media = create_phone_preview(review, snap["order"], dest / "phone-review.wav")
        state = {"format": FORMAT, "cue": cue, "trace": trace, "trace_sha256": _hash(Path(trace)),
                 "session_path": str(dest.resolve()), "options": opts, "snapshot": snap, "media": media}
        (dest / "session.json").write_bytes(_encode(state))
    except BaseException:
        shutil.rmtree(dest)
        raise
    return {"session_id": _id(state), "session_dir": str(dest), "cue": cue, "media": media,
            "phone_preview": str(dest / "phone-review.wav"),
            "level_check": report["playback"]["comparison"]["level_check"], "prompt": PROMPT}


def _lock_session(fd):
    """Hold an OS lock so a dead process cannot leave the session un-resolvable."""
    try:
        import fcntl
    except ImportError:  # pragma: no cover - Windows
        import msvcrt
        if os.fstat(fd).st_size == 0:
            os.write(fd, b"\0")
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError:
            _require(False, "session is already being resolved")
        def release():
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        return release
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        _require(False, "session is already being resolved")
    return lambda: fcntl.flock(fd, fcntl.LOCK_UN)


def resolve_session(session_dir, *, choice, expected_session, bundle=None, reason=None):
    """Resolve an explicit ordinal against the pinned blind order, never installing audio."""
    text = str(choice).strip().lower().rstrip(".!") if type(choice) in (str, int) else ""
    pick = _CHOICES.get(text)
    _require(pick is not None, "ambiguous choice; reply first, second, or neither")
    _require(reason is None or (isinstance(reason, str) and len(reason) <= 500 and
             all(ord(c) >= 32 or c in "\n\t" for c in reason)), "invalid comparison reason")
    session = Path(session_dir).resolve(strict=True)
    state = _data(session / "session.json", 4 * 1024 * 1024)
    _require(isinstance(state, dict) and state.get("format") == FORMAT and _id(state) == expected_session
             and state.get("session_path") == str(session), "wrong or stale review session")
    snap = state["snapshot"]
    _require(_hash(session / "phone-review.wav") == state["media"]["sha256"] and
             _hash(session / "review" / "review-receipt.json") == snap["receipt"] and
             _hash(Path(state["trace"])) == state["trace_sha256"], "review audio, trace or receipt changed")
    outcome = (pick if pick in ("neither", "keep-current") else
               {"candidate": "prefer-candidate", "reference": "keep-current"}[snap["order"][int(pick) - 1]])
    candidate = outcome == "prefer-candidate"
    _require(not candidate or bundle is not None, "candidate needs an explicit output bundle")
    target = Path(bundle).absolute() if candidate else None
    if target is not None:
        _require(not target.resolve().is_relative_to(session),
                 "deliver the approved bundle outside the private review session")
    lock_fd = os.open(session / ".resolving.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        unlock = _lock_session(lock_fd)
    except BaseException:
        os.close(lock_fd)
        raise
    try:
        prior = session / "resolved.json"
        _require(not os.path.lexists(prior), "session was already resolved; prepare a new review to choose again")
        pending_path = session / ".resolve-pending.json"
        pending = None
        if os.path.lexists(pending_path):
            pending = _data(pending_path, 4096)
            _require(isinstance(pending, dict)
                     and set(pending) == {"format", "pair_sha256", "choice", "bundle"}
                     and pending["format"] == PENDING and pending["pair_sha256"] == snap["pair"]
                     and pending["choice"] in ("prefer-candidate", "keep-current", "neither")
                     and (pending["bundle"] is None or isinstance(pending["bundle"], str)),
                     "invalid pending resolution record")
            same_target = (target is not None and pending["bundle"] is not None
                           and Path(pending["bundle"]).resolve() == target.resolve())
            _require(pending["choice"] == outcome and
                     (same_target if target is not None else pending["bundle"] is None),
                     "an interrupted export has a pending decision; resolve with the same choice and output bundle")
        with TemporaryDirectory(dir=session) as folder:
            tmp = Path(folder)
            choice_doc = {"format": CHOICE, "pair_sha256": snap["pair"], "choice": outcome,
                          "reason": (reason or "").strip()}
            (tmp / "choice.json").write_bytes(_encode(choice_doc))
            review = tmp / "review"
            report = run_events(state["trace"], **state["options"], output=review, decision=tmp / "choice.json",
                                reviewed=session / "review" / "review-receipt.json",
                                approve=(state["cue"],) if candidate else ())
            fresh = _snapshot(report, review / "review-receipt.json", state["cue"])
            _require(fresh == snap and report["playback"]["comparison"]["decision_status"] == "current",
                     "review is stale; prepare a new comparison")
            media = create_phone_preview(review, fresh["order"], tmp / "check.wav")
            _require(media == state["media"], "phone comparison changed; prepare a fresh review")
            result = {"session_id": expected_session, "cue": state["cue"], "choice": outcome,
                      "version": int(pick) if pick in ("1", "2") else None,
                      "status": "exported" if candidate else outcome, "bundle": None,
                      "reason": choice_doc["reason"]}
            if target is not None:
                # Atomic, exclusive publication of complete bytes in the target filesystem.
                with TemporaryDirectory(dir=target.parent) as staged:
                    data = Path(staged) / "bundle.zip"
                    mapping = export_approved(review / "approvals.json", library=state["options"]["library"],
                                              root=state["options"]["root"], trace=state["trace"],
                                              cues=(state["cue"],), bundle=data)
                    bundle_sha = _hash(data)
                    result.update(bundle=str(target), bundle_sha256=bundle_sha,
                                  cue_map=mapping, auditioned_takes=fresh["auditioned_takes"])
                    if os.path.lexists(target):
                        # An interrupted attempt may have published this exact bundle
                        # before resolved.json. Adopt identical bytes only; never replace
                        # an existing file that differs.
                        _require(target.is_file() and not target.is_symlink() and _hash(target) == bundle_sha,
                                 "output bundle already exists with different content; choose a new path")
                    else:
                        if pending is None:
                            # The pending decision and destination precede publication so a
                            # retry cannot settle the same session differently.
                            pending_tmp = tmp / "pending.json"
                            pending_tmp.write_bytes(_encode({
                                "format": PENDING, "pair_sha256": snap["pair"],
                                "choice": outcome, "bundle": str(target),
                            }))
                            os.link(pending_tmp, pending_path)
                        os.link(data, target)
            receipt = tmp / "resolved.json"
            receipt.write_bytes(_encode(result))
            os.link(receipt, prior)
            try:
                pending_path.unlink(missing_ok=True)
            except OSError:
                pass
            return result
    finally:
        unlock()
        os.close(lock_fd)
