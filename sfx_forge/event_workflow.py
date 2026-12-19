"""Match a bounded game trace, preview its timing, and carry decisions forward."""
from __future__ import annotations

from collections import Counter
from html import escape
import hashlib
import json
from pathlib import Path
import re

from .core import RequestRejected
from .foley import _require, _unique_keys
from .paths import PathRejected, validate_name, workspace_root
from .request_workflow import _load_index, prefer_recordings, prepare_curated
from .studio_space import baked_takes, room_impulse, space_names

TRACE = "sfx-studio-event-trace-v1"
REPORT = "sfx-studio-event-report-v1"
APPROVALS = "sfx-studio-event-approvals-v1"
REVIEW = "sfx-studio-review-receipt-v2"
CHOICE = "sfx-studio-comparison-choice-v1"
CHOICES = ("keep-current", "prefer-candidate", "neither")
MAX_REVIEW_BYTES = 4 * 1024 * 1024
MAX_JSON = 96 * 1024
MAX_AMBIENCE = 4 * 1024 * 1024
_HASH = re.compile(r"[a-f0-9]{64}")


def _read(path, limit):
    with Path(path).open("rb") as stream:
        data = stream.read(limit + 1)
    _require(len(data) <= limit, "input exceeds the audition size limit")
    return data


def _data(path, limit=MAX_JSON):
    try:
        return json.loads(_read(path, limit), object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError) as exc:
        raise RequestRejected("invalid event or approval JSON") from exc


def _fields(d, required, optional=()):
    return isinstance(d, dict) and set(required) <= set(d) <= set(required) | set(optional)


def _digest(d):
    return hashlib.sha256(json.dumps(d, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _load_trace(path):
    doc = _data(path)
    _require(_fields(doc, ("format", "duration_ms", "events"), ("label",))
             and doc["format"] == TRACE, "expected a v1 event trace")
    span = doc["duration_ms"]
    _require(type(span) is int and 500 <= span <= 30000, "trace duration must be 500–30000 ms")
    _require(isinstance(doc["events"], list) and 1 <= len(doc["events"]) <= 128, "expected 1–128 events")
    label = doc.get("label", "Gameplay audition")
    _require(isinstance(label, str) and 1 <= len(label) <= 120, "invalid trace label")
    events, specs = [], {}
    for e in doc["events"]:
        _require(_fields(e, ("at_ms", "cue", "action"), ("material", "gait", "space", "priority", "silent", "gain", "rate")),
                 "invalid event fields")
        at = e["at_ms"]
        _require(type(at) is int and 0 <= at < span, "event must be within the trace")
        cue, action = validate_name(e["cue"]), validate_name(e["action"])
        material = validate_name(e["material"]) if e.get("material") is not None else None
        gait, space = e.get("gait"), e.get("space", "dry")
        _require(gait in (None, "walk", "run") and space in space_names(), "unknown gait or room")
        priority, silent = e.get("priority", "normal"), e.get("silent", False)
        _require(priority in ("normal", "important") and type(silent) is bool, "invalid event priority or silence")
        spec = {"action": action, "material": material, "gait": gait, "space": space, "silent": silent}
        _require(cue not in specs or specs[cue] == spec, "one cue ID cannot refer to conflicting sound requests")
        specs[cue] = spec
        # Per-play values belong to the trace, not the reusable sound identity.
        playback = {}
        for key, lo, hi in (("gain", 0, 2), ("rate", 0.5, 2)):
            if key in e:
                v = e[key]
                _require(type(v) in (int, float) and lo <= v <= hi,
                         f"event {key} must be a number from {lo} to {hi}")
                playback[key] = float(v)
        events.append((at, cue, priority, playback) if playback else (at, cue, priority))
    _require(len(specs) <= 16, "at most 16 distinct cues per trace")
    events.sort(key=lambda e: e[0])
    return label, span, events, specs


def _load_approvals(path):
    if path is None:
        return {}
    doc = _data(path)
    _require(_fields(doc, ("format", "cues")) and doc["format"] == APPROVALS
             and isinstance(doc["cues"], dict) and len(doc["cues"]) <= 200,
             "expected a v1 cue approvals file")
    for key, item in doc["cues"].items():
        validate_name(key)
        _require(_fields(item, ("intent_sha256", "set", "asset_sha256"), ("intent",)), "invalid approval")
        validate_name(item["set"])
        for field in ("intent_sha256", "asset_sha256"):
            _require(isinstance(item[field], str) and _HASH.fullmatch(item[field]), "invalid approval digest")
        if "intent" in item:
            spec = item["intent"]
            _require(_fields(spec, ("action", "material", "gait", "space", "silent"))
                     and spec["gait"] in (None, "walk", "run") and spec["space"] in space_names()
                     and spec["silent"] is False, "invalid saved cue intent")
            validate_name(spec["action"])
            validate_name(spec["material"])
            _require(_digest(spec) == item["intent_sha256"], "saved cue intent does not match its digest")

    return doc["cues"]



def _load_choice(path):
    raw = _data(path, 4096)
    _require(_fields(raw, ("format", "pair_sha256", "choice"), ("reason",))
             and raw["format"] == CHOICE and raw["choice"] in CHOICES
             and isinstance(raw["pair_sha256"], str) and _HASH.fullmatch(raw["pair_sha256"]),
             "expected a Studio comparison choice")
    reason = raw.get("reason", "")
    _require(isinstance(reason, str) and len(reason) <= 500
             and all(ord(c) >= 32 or c in "\n\t" for c in reason), "invalid comparison reason")
    return {**raw, "reason": reason.strip()}

def _resolve(spec, previous, index, workspace, cache):
    if spec["silent"]:
        return "intentional-silence", "The trace explicitly requests no audio.", None
    if spec["material"] is None:
        return "unknown-material", "No material was provided. Nothing was substituted.", None
    choices = [row for row in index if row["action"] == spec["action"]
               and row["material"] == spec["material"] and (spec["gait"] is None or row["gait"] == spec["gait"])]
    if not choices:
        return "no-match", "No exact recorded set for this action, material and pace.", None
    pinned = next((row for row in choices if previous and row["id"] == previous["set"]), None)
    ranked = prefer_recordings(choices)
    defaults = [row for row in ranked if row["default"]]
    preferred = ranked[0] if len(ranked) == 1 and (spec["gait"] is not None or spec["action"] != "step") else (
        defaults[0] if len(defaults) == 1 else None)
    def prepare(row):
        key = (row["id"], spec["space"])
        if key not in cache:
            try:
                prepared = prepare_curated(row, workspace)
                _, manifest, audio = prepared
                room = room_impulse(spec["space"]) if spec["space"] != "dry" else None
                if room:
                    audio, _ = baked_takes(audio, room)
                desc = {"set": row["id"], "gait": row["gait"], "space": spec["space"],
                        "recipe_sha256": manifest["recipe_sha256"], "sources": manifest["sources"],
                        "takes": [{"file": name, "sha256": hashlib.sha256(data).hexdigest()}
                                  for name, data in audio.items()]}
                cache[key] = (desc, tuple(audio.values()), prepared)
            except (RequestRejected, PathRejected, OSError):
                cache[key] = None
        return cache[key]

    if pinned:
        saved = prepare(pinned)
        if saved is not None and _digest(saved[0]) == previous["asset_sha256"]:
            return "approved", "Same approved sound, even if the catalog default changed.", saved
    if preferred is None:
        return "needs-clarification", "No unique curated sound. Specify a pace or curate one default.", None
    candidate = prepare(preferred)
    if candidate is None:
        return "unavailable", "The exact set exists but its local recording or recipe did not verify.", None
    return "candidate", preferred["reason"], candidate


def run_events(trace, *, library, root=None, approvals=None, approve=(), reviewed=None,
               ambience=None, ambience_credit=None, output=None,
               reference=None, reference_credit=None, ambience_gain_db=-18.0,
               decision=None, review_note=None):
    """Preview a trace; only explicitly approved IDs enter the saved decision file."""
    label, duration, events, specs = _load_trace(trace)
    if ambience_credit is not None:
        _require(ambience is not None and isinstance(ambience_credit, str)
                 and 1 <= len(ambience_credit.strip()) <= 500
                 and not any(ord(c) < 32 for c in ambience_credit), "valid ambience credit requires --ambience")
        ambience_credit = ambience_credit.strip()
    if reference_credit is not None:
        _require(reference is not None and isinstance(reference_credit, str)
                 and 1 <= len(reference_credit.strip()) <= 500
                 and not any(ord(c) < 32 for c in reference_credit), "valid reference credit requires --reference-track")
        reference_credit = reference_credit.strip()
    _require(reference is None or output is not None, "--reference-track requires --out")
    _require(ambience_gain_db == -18.0 or (reference is not None and ambience is not None),
             "--ambience-gain requires both --reference-track and --ambience")

    _require(decision is None or (reference is not None and output is not None),
             "--decision requires a paired audition and --out")
    saved_choice = _load_choice(decision) if decision is not None else None
    if review_note is not None:
        _require(reference is not None and isinstance(review_note, str) and 1 <= len(review_note.strip()) <= 300
                 and not any(ord(c) < 32 for c in review_note), "review note requires a reference and up to 300 characters")
        review_note = review_note.strip()
    decisions = _load_approvals(approvals)
    review_tokens = {}
    reviewed_pair = None
    expected_preview = None
    if approve:
        if output is None or reviewed is None:
            raise RequestRejected("explicit approvals require a new --out directory and the --reviewed report")
        reviewed_path = Path(reviewed)
        reviewed_dir = reviewed_path.parent
        review = _data(reviewed, MAX_REVIEW_BYTES)
        _require(isinstance(review, dict), "expected a saved audition receipt or report")
        expected_preview = None
        _require(review.get("format") != "sfx-studio-review-receipt-v1",
                 "old receipt cannot distinguish dry and paired review; prepare a fresh review")
        if review.get("format") == REVIEW:
            _require(_fields(review, ("format", "preview_sha256", "cues", "mode"), ("pair_sha256",))
                     and review["mode"] in ("dry-bank", "paired")
                     and ("pair_sha256" in review) == (review["mode"] == "paired")
                     and isinstance(review["preview_sha256"], str)
                     and _HASH.fullmatch(review["preview_sha256"])
                     and isinstance(review["cues"], dict) and len(review["cues"]) <= 16,
                     "invalid audition receipt")
            review_tokens = {validate_name(name): token for name, token in review["cues"].items()}
            reviewed_pair = review.get("pair_sha256")
            expected_preview = review["preview_sha256"]
        else:
            # v1 reports from earlier versions still work, even if past the trace size limit.
            _require(review.get("format") == REPORT and isinstance(review.get("cues"), list)
                     and len(review["cues"]) <= 16 and isinstance(review.get("playback"), dict),
                     "expected a saved audition receipt or report")
            paired_report = review["playback"].get("comparison")
            reviewed_pair = None
            if isinstance(paired_report, dict):
                reviewed_pair = paired_report.get("pair_sha256")
            expected_preview = review["playback"].get("sha256")
            for item in review["cues"]:
                _require(isinstance(item, dict), "invalid reviewed cue")
                name = validate_name(item.get("cue"))
                _require(name not in review_tokens, "duplicate cue in reviewed report")
                review_tokens[name] = item.get("approval_token")
        _require(reviewed_pair is None or (isinstance(reviewed_pair, str) and _HASH.fullmatch(reviewed_pair)),
                 "invalid reviewed pair identifier")
        _require(reference is not None or reviewed_pair is None,
                 "paired receipt cannot approve a dry bank; prepare a separate dry review")
        _require(len(approve) == len(set(approve)) and set(approve) <= set(specs),
                 "approve each cue ID at most once and only if it appears in the trace")
        # The browser decision binds to the exact preview audio that was presented.
        if expected_preview is not None:
            _require(isinstance(expected_preview, str) and _HASH.fullmatch(expected_preview),
                     "invalid reviewed preview digest")
            try:
                shown_preview = _read(reviewed_dir / "preview.wav", MAX_REVIEW_BYTES)
            except OSError as exc:
                raise RequestRejected("the audition preview audio is missing; prepare a fresh comparison") from exc
            _require(hashlib.sha256(shown_preview).hexdigest() == expected_preview,
                     "the audition preview audio changed since it was heard; prepare a fresh comparison")
    workspace = workspace_root(root)
    index = _load_index(workspace, library)
    cache, rows, matches = {}, {}, {}
    counts = Counter(cue for _, cue, *_ in events)
    positions = {k: [] for k in specs}
    for timestamp, cue, priority, *attrs in events:
        positions[cue].append({"at_ms": timestamp, "priority": priority, **(attrs[0] if attrs else {})})
    important = Counter(cue for _, cue, priority, *_ in events if priority == "important")
    for cue, spec in specs.items():
        intent_hash = _digest(spec)
        prev = decisions.get(cue)
        saved = prev if prev and prev["intent_sha256"] == intent_hash else None
        status, reason, match = _resolve(spec, saved, index, workspace, cache)
        candidate = None
        if match:
            desc, audio, _ = match
            candidate = {"intent_sha256": intent_hash, "set": desc["set"], "asset_sha256": _digest(desc)}
            matches[cue] = audio
        changed = status != "approved"
        change = ("changed" if prev and changed else "new" if changed else "unchanged")
        if status == "intentional-silence":
            change = "changed" if prev else "excluded"
        if cue in approve:
            _require(candidate is not None, f"cannot approve unmatched cue: {cue}")
            _require(review_tokens.get(cue) == candidate,
                     f"cue changed since the audition: {cue}; review a fresh export")
            decisions[cue] = {**candidate, "intent": spec}
            change = "explicitly-approved"
            status = "approved"
            reason = ("Candidate chosen in the pinned comparison; only the cue bank is approved."
                      if reference is not None else "Dry cue bank approved separately. This does not approve the overall mix.")
        rows[cue] = {"cue": cue, "status": status, "change": change, "event_count": counts[cue],
                     "priority": "important" if cue in important else "normal", "reason": reason,
                     "intent": spec, "match": match[0] if match else None, "approval_token": candidate,
                     "events": positions[cue]}
    _require(len(decisions) <= 200, "approval file would exceed 200 cues")
    gaps = {"unknown-material", "no-match", "needs-clarification", "unavailable"}
    coverage = {
        "auditionable_events": sum(counts[k] for k in matches),
        "important_gap_events": sum(important[k] for k in important if rows[k]["status"] in gaps),
        "gap_events": sum(counts[k] for k in rows if rows[k]["status"] in gaps),
        "intentional_silence_events": sum(counts[k] for k in rows
                                         if rows[k]["status"] == "intentional-silence"),
        "take_reuse": [
            {"cue": k, "event_count": counts[k], "distinct_takes": len(matches[k])}
            for k in sorted(matches) if counts[k] >= 3 * len(matches[k])
        ],
    }
    sorted_rows = sorted(rows.values(), key=lambda d: (d["priority"] != "important", d["cue"]))
    report = {"format": REPORT, "coverage": coverage, "label": label, "duration_ms": duration, "event_count": len(events),
              "cues": sorted_rows,
              "changes": [{k: d[k] for k in ("cue", "status", "change", "priority", "event_count", "reason", "events")}
                          for d in sorted_rows if d["change"] not in ("unchanged", "excluded")],
              "absent_approvals": sorted(set(decisions) - set(rows)), "playback": None}
    if output is None:
        _require(ambience is None, "--ambience requires --out")
        return report
    from .event_preview import render_event_comparison, render_event_preview
    take_index = Counter()
    placement, assignments = [], []
    for at, cue, _, *attrs in events:
        if cue in matches:
            bank = matches[cue]
            i = take_index[cue] % len(bank)
            placement.append((at, bank[i], *attrs))
            assignments.append({"at_ms": at, "cue": cue, "take": rows[cue]["match"]["takes"][i]["file"], **(attrs[0] if attrs else {})})
            take_index[cue] += 1
    bed = _read(ambience, MAX_AMBIENCE) if ambience else None
    ref = _read(reference, MAX_AMBIENCE) if reference else None
    reference_wav = None
    if ref is not None:
        reference_wav, wav, stats = render_event_comparison(
            duration, placement, reference=ref, ambience=bed, ambience_gain_db=ambience_gain_db)
    else:
        wav, stats = render_event_preview(duration, placement, ambience=bed)
    preview_hash = hashlib.sha256(wav).hexdigest()
    if approve and expected_preview is not None:
        _require(expected_preview == preview_hash,
                 "reviewed preview digest does not match the regenerated comparison; prepare a fresh comparison")
    report["playback"] = {"file": "preview.wav", "sha256": preview_hash, "stats": stats,
                          "assignments": assignments,
                          "ambience": {"sha256": hashlib.sha256(bed).hexdigest(),
                                       "credit": ambience_credit, "license_verified": False}
                                      if bed is not None else None}
    if reference_wav is not None:
        report["playback"]["reference"] = {
            "file": "reference.wav", "preview_sha256": hashlib.sha256(reference_wav).hexdigest(),
            "source_sha256": hashlib.sha256(ref).hexdigest(), "credit": reference_credit,
            "license_verified": False, "same_context_bed": bed is not None,
            "notes": "Timing and context are shared. Individual cue loudness was not automatically matched.",
        }
        if approve and reviewed is not None and reviewed_pair is not None:
            try:
                shown_reference = _read(Path(reviewed).parent / "reference.wav", MAX_AMBIENCE)
            except OSError as exc:
                raise RequestRejected("the audition reference audio is missing; prepare a fresh comparison") from exc
            _require(hashlib.sha256(shown_reference).hexdigest() == hashlib.sha256(reference_wav).hexdigest(),
                     "the audition reference audio changed since it was heard; prepare a fresh comparison")

    complete = {cue: set() for cue in matches}
    for i in stats["fully_presented_indices"]:
        event = assignments[i]
        complete[event["cue"]].add(event["take"])
    pair, order = None, None
    if reference_wav is not None:
        pair = _digest({"schema": CHOICE, "reference": report["playback"]["reference"]["preview_sha256"],
                        "candidate": preview_hash, "duration_ms": duration, "events": events,
                        "intents": specs, "assignments": assignments})
        order = ["reference", "candidate"] if int(pair[0], 16) % 2 == 0 else ["candidate", "reference"]
        if approve and reviewed_pair is not None:
            # The browser plays these neutral presentation copies, not preview/reference.
            for version, role in enumerate(order, 1):
                data = reference_wav if role == "reference" else wav
                name = f"version-{version}.wav"
                try:
                    shown_version = _read(reviewed_dir / name, MAX_REVIEW_BYTES)
                except OSError as exc:
                    raise RequestRejected(f"the audition {name} audio is missing; prepare a fresh comparison") from exc
                _require(hashlib.sha256(shown_version).hexdigest() == hashlib.sha256(data).hexdigest(),
                         f"the audition {name} audio changed since it was heard; prepare a fresh comparison")
        current_choice = None
        if saved_choice and saved_choice["pair_sha256"] == pair:
            _require(bool(placement) or saved_choice["choice"] != "prefer-candidate",
                     "a comparison without auditionable cues cannot prefer the candidate")
            current_choice = saved_choice
        if approve:
            _require(reviewed_pair == pair, "review receipt does not identify the current pair; prepare a fresh comparison")
            _require(current_choice and current_choice["choice"] == "prefer-candidate",
                     "comparison decision does not support approving a candidate; review the current pair first")
            for cue in approve:
                _require(complete[cue] == {take["file"] for take in rows[cue]["match"]["takes"]},
                         f"paired approval requires a complete placement for every take of {cue}; record a longer scene")
        report["playback"]["comparison"] = {"pair_sha256": pair, "order": order,
                                            "candidate_available": bool(placement), "review_note": review_note,
                                            "level_check": stats["comparison"]["level_check"],
                                            "incomplete_cues": [cue for cue in sorted(matches) if complete[cue] !=
                                                                {take["file"] for take in rows[cue]["match"]["takes"]}],
                                            "decision": current_choice,
                                            "decision_status": "current" if current_choice else
                                                               "stale" if saved_choice else "unrecorded"}
    heard = {cue: set() for cue in matches}
    for event in assignments:
        if event.get("gain", 1) > 0:
            heard[event["cue"]].add(event["take"])
    for cue in matches:
        rows[cue]["auditioned_takes"] = sorted(heard[cue])
        rows[cue]["fully_presented_takes"] = sorted(complete[cue])
        rows[cue]["bank_files"] = [f"takes/{cue}/{take['file']}" for take in rows[cue]["match"]["takes"]]
    output = Path(output)
    output.mkdir(exist_ok=False)
    (output / "preview.wav").write_bytes(wav)
    if reference_wav is not None:
        (output / "reference.wav").write_bytes(reference_wav)
        if order is None:
            raise AssertionError("missing comparison order")
        # Neutral presentation copies: the blind page never names the roles.
        for version, role in enumerate(order, 1):
            (output / f"version-{version}.wav").write_bytes(reference_wav if role == "reference" else wav)
    for cue, bank in matches.items():
        dst = output / "takes" / cue
        dst.mkdir(parents=True)
        for item, data in zip(rows[cue]["match"]["takes"], bank):
            (dst / item["file"]).write_bytes(data)
    _save(output / "review-receipt.json", {"format": REVIEW, "preview_sha256": preview_hash,
                                           "mode": "paired" if pair is not None else "dry-bank",
                                           "cues": {k: rows[k]["approval_token"] for k in matches},
                                           **({"pair_sha256": pair} if pair is not None else {})})
    (output / "review.html").write_text(_review_html(report), encoding="utf-8")
    _save(output / "approvals.json", {"format": APPROVALS, "cues": decisions})
    # Report written last as the completion marker.
    _save(output / "report.json", report)
    return report


def _save(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


def _review_html(report):
    label = escape(report["label"])
    entries = []
    blind_pair = report["playback"].get("comparison")
    for e in report["cues"]:
        if e["change"] in ("unchanged", "excluded"):
            continue
        buttons = []
        for stamp in e["events"]:
            at = stamp["at_ms"]
            seconds, millis = divmod(at, 1000)
            minutes, seconds = divmod(seconds, 60)
            buttons.append(f'<button type="button" data-at="{at}">Listen at {minutes}:{seconds:02d}.{millis:03d}</button>')
        bank = ""
        if e.get("bank_files") and not blind_pair:
            count = len(e["fully_presented_takes"])
            banks = "".join(f'<p>Take {i} <audio controls preload="none" src="{escape(file)}"></audio></p>'
                            for i, file in enumerate(e["bank_files"], 1))
            bank = (f'<details><summary>Hear all {len(e["bank_files"])} takes '
                    f'({count} fully present in timeline)</summary>{banks}</details>')
        entries.append(f"<li><strong>{escape(e['cue'])}</strong> · {escape(e['status'])} · "
                       f"{e['event_count']} event(s)<br>{escape(e['reason'])}<br>"
                       + " ".join(buttons) + bank + "</li>")
    listing = "".join(entries) or "<li>No changes from the saved approvals.</li>"
    coverage = report["coverage"]
    summary = (f"{coverage['auditionable_events']} matched · "
               f"{coverage['gap_events']} unmatched ({coverage['important_gap_events']} important) · "
               f"{coverage['intentional_silence_events']} intentionally quiet")
    reuse = "".join(f"<li>{escape(x['cue'])}: {x['event_count']} events use "
                    f"{x['distinct_takes']} takes. Listen for repetition.</li>"
                    for x in coverage["take_reuse"])
    if reuse:
        reuse = "<h2>Take reuse</h2><ul>" + reuse + "</ul>"
    bed = report["playback"]["ambience"]
    context = (f'<p>Context bed: {escape(bed["credit"] or "uncredited local recording")}. '
               'Confirm you can share the bed before distributing the mix.</p>') if bed else ""
    paired = report["playback"].get("comparison")
    comparison, decision_script, track, current_status = "", "", "preview.wav", ""
    level_notice = ""
    if paired:
        from .blind_review import BLIND_SCRIPT, blind_controls
        comparison = blind_controls(paired)
        warning = paired["level_check"]["warning"]
        if warning:
            level_notice = f'<p role="status">{escape(warning)}</p>'
        if paired["incomplete_cues"]:
            level_notice += ("<p>This comparison does not fully present every take. Extend the scene "
                             "or review the dry bank separately before approving a replacement.</p>")
        decision_script = BLIND_SCRIPT
        track = "version-1.wav"
        if paired["decision_status"] == "stale":
            current_status = "<p>The scene or audio changed. The old comparison choice was not reused.</p>"
    if paired:
        links = ""
    else:
        links = ('<p><a href="report.json">Full report and credits</a> · '
                 '<a href="review-receipt.json">Review receipt</a> · '
                 '<a href="approvals.json">Saved decisions</a></p>')
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{label}</title>
<style>body{{max-width:40em;margin:2em auto;padding:0 1em;background:#19201f;color:#edf2eb;
font:1.05em/1.5 system-ui}}audio{{width:100%;margin:.5em 0}}li{{margin:.7em 0}}a{{color:#ade1c7}}
button{{min-height:44px;padding:.3em .65em;margin:.25em .15em 0 0;background:#2f413a;color:#fff;border:1px solid #8bac9e;border-radius:.4em}}
button:focus-visible,summary:focus-visible{{outline:2px solid #e7d095;outline-offset:2px}}
</style>
</head><body><h1>{label}</h1><p>{summary}</p>
<audio id="timeline" controls preload="metadata" src="{track}"></audio>{comparison}{level_notice}{current_status}{context}
<h2>Cues to check</h2><ul>{listing}</ul>{reuse}
<p>Listen for timing and clarity. Unmatched cues are not substituted. This does not change the game.</p>
{links}
<script>
const timeline=document.getElementById("timeline");
const switches=[...document.querySelectorAll("[data-track]")];
let pending=null;
timeline.addEventListener("loadedmetadata",()=>{{
  if(!pending||timeline.getAttribute("src")!==pending.track)return;
  const change=pending;pending=null;
  timeline.currentTime=Math.min(change.at,Math.max(0,timeline.duration-.02));
  if(change.playing)timeline.play().catch(()=>{{}});
}});
for(const control of switches){{
  control.addEventListener("click",()=>{{
    const track=control.dataset.track;
    if(track===timeline.getAttribute("src"))return;
    pending={{track,at:pending?.at??timeline.currentTime,playing:pending?.playing??!timeline.paused}};
    for(const button of switches)button.setAttribute("aria-pressed",String(button===control));
    timeline.src=track;
  }});
}}
for(const button of document.querySelectorAll("[data-at]")){{
  button.addEventListener("click",()=>{{
    const seek=()=>{{timeline.currentTime=Math.max(0,Number(button.dataset.at)/1000-.35);timeline.play().catch(()=>{{}});}};
    if(pending){{
      pending.at=Math.max(0,Number(button.dataset.at)/1000-.35);pending.playing=true;
    }}else if(timeline.readyState>0)seek();else timeline.addEventListener("loadedmetadata",seek,{{once:true}});
  }});
}}
for(const player of document.querySelectorAll("audio")){{
  player.addEventListener("play",()=>{{for(const other of document.querySelectorAll("audio"))if(other!==player)other.pause();}});
}}
{decision_script}
</script>
</body></html>"""
