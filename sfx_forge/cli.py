"""Command-line interface: generate and verify, with a JSON mode."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .core import RequestRejected, generate_pack, verify_file, verify_pack
from .paths import PathRejected, workspace_root
from .presets import preset_names
from .cue_plans import cue_names, cue_plan


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sfx-forge", description="Deterministic game SFX synthesis and delivery gate.")
    sub = p.add_subparsers(dest="command", required=True)

    g = sub.add_parser("generate", help="render presets into a pack folder")
    g.add_argument("--preset", action="append", choices=preset_names(), help="repeatable; default: all")
    g.add_argument("--seed", type=int, default=0)
    g.add_argument("--folder", default="pack")
    g.add_argument("--root", default=None)
    g.add_argument("--overwrite", action="store_true")
    g.add_argument("--json", action="store_true")

    v = sub.add_parser("verify", help="verify a file or a pack folder")
    v.add_argument("path", nargs="?", default=None)
    v.add_argument("--folder", default=None)
    v.add_argument("--preset", action="append", choices=preset_names())
    v.add_argument("--root", default=None)
    v.add_argument("--json", action="store_true")

    f = sub.add_parser("foley", help="render an offline licensed recorded Foley recipe")
    f.add_argument("--source-folder", required=True)
    f.add_argument("--folder", required=True)
    f.add_argument("--root", default=None)
    f.add_argument("--json", action="store_true")

    c = sub.add_parser("foley-search", help="search a local recorded Foley catalog")
    c.add_argument("--folder", required=True)
    c.add_argument("--root", default=None)
    c.add_argument("--action")
    c.add_argument("--material")
    c.add_argument("--query", default="")
    c.add_argument("--limit", type=int, default=8)
    c.add_argument("--json", action="store_true")

    design = sub.add_parser("cue-plan", help="show a curated game cue design brief, not audio")
    design.add_argument("cue", choices=cue_names())
    design.add_argument("--json", action="store_true")

    request = sub.add_parser("studio", help="resolve a plain-language sound request to curated recordings")
    request.add_argument("description", nargs="?")
    request.add_argument("--action", help="exact catalog action ID, e.g. step")
    request.add_argument("--material", help="exact catalog material ID, e.g. gravel")
    request.add_argument("--gait", choices=("walk", "run"), help="optional exact pace")
    request.add_argument("--weight", choices=("heavy", "light"), help="optional exact gate weight")
    request.add_argument("--library", required=True)
    request.add_argument("--root", default=None)
    output = request.add_mutually_exclusive_group()
    output.add_argument("--folder", help="render an unpacked set in the workspace")
    output.add_argument("--bundle", type=Path, help="keep WAVs, credits and recipe together in a new ZIP")
    request.add_argument("--space", choices=("dry", "stone-corridor", "vaulted-chamber"), default="dry",
                         help="keep a space setting and wet-only room response with --bundle")
    request.add_argument("--bake-space", action="store_true",
                         help="also export processed WAVs in the bundle without replacing the dry takes")
    request.add_argument("--json", action="store_true")

    catalog = sub.add_parser("studio-catalog", help="list curated request coverage and exact IDs")
    catalog.add_argument("--library", required=True)
    catalog.add_argument("--root", default=None)
    catalog.add_argument("--json", action="store_true")

    spaces = sub.add_parser("studio-spaces", help="list stable IDs for offline room effects")
    spaces.add_argument("--json", action="store_true")

    rebuild = sub.add_parser("studio-rebuild", help="rebuild a kept ZIP with its local source WAVs")
    rebuild.add_argument("bundle", type=Path)
    rebuild.add_argument("--source-folder", required=True)
    rebuild.add_argument("--folder", required=True)
    rebuild.add_argument("--root", default=None)
    rebuild.add_argument("--strict-toolchain", action="store_true",
                         help="require the archived dependency versions even when output bytes match")
    rebuild.add_argument("--json", action="store_true")

    events = sub.add_parser("studio-events", help="audition a game event trace and report cue changes")
    events.add_argument("trace", type=Path)
    events.add_argument("--library", required=True)
    events.add_argument("--root", default=None)
    events.add_argument("--approvals", type=Path, help="previously pinned cue decisions")
    events.add_argument("--approve", action="append", default=[], metavar="CUE",
                        help="explicitly approve one cue in the saved output (repeatable)")
    events.add_argument("--reviewed", type=Path, help="the audition receipt or older report, required with --approve")
    events.add_argument("--out", type=Path, help="new folder for preview, review page and JSON")
    events.add_argument("--ambience", type=Path, help="optional local, cue-free mono 44.1 kHz PCM16 context bed")
    events.add_argument("--reference-track", type=Path, help="cue-only reference WAV aligned to the exact trace duration")
    events.add_argument("--decision", type=Path, help="compare an exported keep/prefer/neither decision against this exact pair")
    events.add_argument("--review-note", help="one short line describing what the player needs to hear")
    events.add_argument("--reference-credit", help="optional provenance of the supplied reference")
    events.add_argument("--ambience-gain", type=float, default=-18,
                        help="comparison bed gain in dB; set 0 for an already levelled captured bed")
    events.add_argument("--ambience-credit", help="optional source/credit for the supplied context bed")
    events.add_argument("--json", action="store_true")

    review = sub.add_parser("studio-review", help="prepare a phone comparison or record its human choice")
    modes = review.add_subparsers(dest="review_action", required=True)
    prepare_review = modes.add_parser("prepare", help="render one contextual cue for a human reviewer")
    prepare_review.add_argument("trace", type=Path)
    prepare_review.add_argument("--library", required=True)
    prepare_review.add_argument("--root", default=None)
    prepare_review.add_argument("--reference-track", type=Path, required=True,
                                help="cue-only incumbent WAV aligned to the trace")
    prepare_review.add_argument("--ambience", type=Path, help="optional cue-free mix/ambience WAV")
    prepare_review.add_argument("--ambience-gain", type=float, default=0,
                                help="gain in dB for the provided bed; defaults to an already levelled bed")
    prepare_review.add_argument("--reference-credit")
    prepare_review.add_argument("--ambience-credit")
    prepare_review.add_argument("--review-note")
    prepare_review.add_argument("--cue", required=True, help="one focal cue ID in the event trace")
    prepare_review.add_argument("--out", type=Path, required=True, help="new local session directory")
    prepare_review.add_argument("--json", action="store_true")

    resolve_review = modes.add_parser("resolve", help="apply a reviewer's explicit choice to this exact comparison")
    resolve_review.add_argument("session_dir", type=Path)
    resolve_review.add_argument("--expected-session", required=True, help="full token returned by prepare")
    resolve_review.add_argument("--choice", required=True, choices=("1", "2", "neither", "keep-current"),
                                help="literal human choice; version numbers map to this session only")
    resolve_review.add_argument("--bundle", type=Path, help="new offline export ZIP if the candidate was chosen")
    resolve_review.add_argument("--reason", help="optional reviewer explanation")
    resolve_review.add_argument("--json", action="store_true")

    export = sub.add_parser("studio-export", help="package exact approved cues for a game, without installing them")
    export.add_argument("--approvals", type=Path, required=True, help="saved approvals.json from an audition")
    export.add_argument("--library", required=True)
    export.add_argument("--root", default=None)
    export.add_argument("--trace", type=Path, help="original trace for approvals saved by earlier Studio versions")
    export.add_argument("--cue", action="append", default=[], help="include a specific approved cue (repeatable)")
    export.add_argument("--bundle", type=Path, required=True, help="new ZIP containing reviewed WAVs and cue map")
    export.add_argument("--json", action="store_true")

    server = sub.add_parser("studio-serve", help="open the private local request studio on loopback")
    server.add_argument("--library", required=True)
    server.add_argument("--root", default=None)
    server.add_argument("--port", type=int, default=0)

    sub.add_parser("presets", help="list preset names")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "presets":
            print("\n".join(preset_names()))
            return 0
        if args.command == "generate":
            manifest = generate_pack(presets=args.preset, seed=args.seed, folder=args.folder,
                                     root=args.root, overwrite=args.overwrite)
            if args.json:
                print(json.dumps(manifest, indent=2, sort_keys=True))
            else:
                for cue in manifest["cues"]:
                    print(f"{cue['preset']:8} {cue['duration_ms']:4} ms  "
                          f"{cue['sample_count']:6} samples  {cue['sha256'][:12]}  "
                          f"{'pass' if cue['passed'] else 'FAIL'}")
            return 0 if manifest["passed"] else 1
        if args.command == "cue-plan":
            plan = cue_plan(args.cue)
            if args.json:
                print(json.dumps(plan, indent=2, sort_keys=True))
            else:
                print(f"{plan['cue']}: {plan['goal']}")
                print(f"Start from {plan['approach']}. Not a rendered asset.")
                for variant in plan["variants"]:
                    print(f"- {variant['name']}: {variant['reason']}")
                print(f"Reject if: {plan['reject_if']}")
            return 0
        if args.command == "foley":
            from .foley import render_foley
            result = render_foley(args.source_folder, args.folder, root=args.root)
            print(json.dumps(result, indent=2, sort_keys=True) if args.json
                  else f"Rendered {len(result['takes'])} recorded takes to {args.folder}")
            return 0
        if args.command == "foley-search":
            from .foley_catalog import find_recordings
            result = find_recordings(args.folder, root=args.root, action=args.action,
                                     material=args.material, query=args.query, limit=args.limit)
            if args.json:
                print(json.dumps(result, indent=2, sort_keys=True))
            else:
                print(f"{result['matched']} matches; {result['excluded_metadata']} excluded")
                for entry in result["matches"]:
                    print(f"{entry['id']}: {entry['recording']['title']} / {entry['recording']['author']}")
            return 0
        if args.command == "studio-catalog":
            from .paths import workspace_root
            from .request_workflow import _load_index
            sets = _load_index(workspace_root(args.root), args.library)
            data = [{"id": row["id"], "action": row["action"], "material": row["material"],
                     "gait": row["gait"], "default": row["default"], "reason": row["reason"],
                     "availability": "not-checked", "kind": row.get("kind", "recording"),
                     **({"weight": row["weight"]} if "weight" in row else {})} for row in sets]
            print(json.dumps({"format": "sfx-studio-catalog-v1", "sets": data}, indent=2)
                  if args.json else "\n".join(f"{x['id']}: {x['action']} / {x['material']} / {x['gait']}" for x in data)
                  or "No curated sets.")
            return 0
        if args.command == "studio-spaces":
            from .studio_space import list_spaces
            options = list_spaces()
            print(json.dumps({"format": "sfx-studio-space-list-v1", "spaces": options}, indent=2)
                  if args.json else "\n".join(f"{x['id']}: {x['description']}" for x in options))
            return 0
        if args.command == "studio":
            if args.space != "dry" and args.bundle is None:
                raise RequestRejected("--space requires --bundle; dry recordings remain unchanged")
            if args.bake_space and (args.bundle is None or args.space == "dry"):
                raise RequestRejected("--bake-space requires --bundle and a non-dry space")
            from .request_workflow import handle_request
            intent = None
            if any(x is not None for x in (args.action, args.material, args.gait, args.weight)):
                if args.description is not None or args.action is None or args.material is None:
                    raise RequestRejected("use either a description or --action and --material, with optional --gait or --weight")
                from .request_intent import structured_intent
                intent = structured_intent(args.action, args.material, args.gait, args.weight)
            if args.description is None and intent is None:
                raise RequestRejected("provide a sound description or --action and --material")
            result = handle_request(args.description, library=args.library, root=args.root,
                                    folder=args.folder, audition=args.bundle is not None, intent=intent)
            if args.bundle is not None and result["status"] == "rendered":
                from .studio_bundle import bundle_bytes
                data = bundle_bytes(result.pop("_prepared"), space=args.space, bake=args.bake_space)
                # A user-specified path, created exclusively; never replace an export.
                with args.bundle.open("xb") as target:
                    target.write(data)
                result["bundle"] = str(args.bundle)
                result["space"] = {"id": args.space, "mode": "baked" if args.bake_space else "separate" if args.space != "dry" else "dry"}
            if args.json:
                print(json.dumps(result, indent=2, sort_keys=True))
            else:
                print(f"{result['status']}: {result['reason']}")
                for assumption in result["assumptions"]:
                    print(assumption)
                for option in result["intent"].get("request_options", []):
                    print(f"- {option}")
                if suggestion := result["intent"].get("suggested_request"):
                    print(f"Try ‘{suggestion['description']}’ only if the omitted details aren't required.")
                if result["selected"]:
                    print(f"{result['selected']['id']}: {result['selected']['reason']}")
                if result["status"] == "rendered":
                    print(f"Rendered {len(result['manifest']['takes'])} takes to {result.get('bundle', result.get('folder'))}")
            return 0 if result["status"] in ("planned", "rendered") else 2 if result["status"] == "unavailable" else 3
        if args.command == "studio-rebuild":
            from .studio_bundle import rebuild_bundle
            result = rebuild_bundle(args.bundle, args.source_folder, args.folder, root=args.root,
                                    strict_toolchain=args.strict_toolchain)
            print(json.dumps(result, indent=2, sort_keys=True) if args.json
                  else f"Rebuilt {len(result['takes'])} verified takes to {args.folder}")
            if not args.json and "rebuild_toolchain" in result:
                change = result["rebuild_toolchain"]
                print(f"All saved files matched; toolchain changed from {change['archived']} to {change['current']}.")
            return 0
        if args.command == "studio-events":
            from .event_workflow import run_events
            report = run_events(args.trace, library=args.library, root=args.root, approvals=args.approvals,
                                approve=args.approve, reviewed=args.reviewed, ambience=args.ambience,
                                ambience_credit=args.ambience_credit, output=args.out,
                                reference=args.reference_track, reference_credit=args.reference_credit,
                                ambience_gain_db=args.ambience_gain, decision=args.decision, review_note=args.review_note)
            if args.json:
                print(json.dumps(report, indent=2, sort_keys=True))
            else:
                print(f"{report['event_count']} events; {len(report['changes'])} cues to review.")
                for cue in report["changes"]:
                    print(f"- {cue['cue']}: {cue['status']} ({cue['event_count']})")
                if args.out:
                    print(f"Open {args.out / 'review.html'} to listen.")
            return 0
        if args.command == "studio-review":
            from .review_session import prepare_session, resolve_session
            if args.review_action == "prepare":
                result = prepare_session(
                    args.trace, library=args.library, root=args.root, reference=args.reference_track,
                    out=args.out, cue=args.cue, ambience=args.ambience, ambience_gain_db=args.ambience_gain,
                    reference_credit=args.reference_credit, ambience_credit=args.ambience_credit,
                    review_note=args.review_note)
                if not args.json:
                    print(f"Share only {args.out / 'phone-review.wav'} with the intended reviewer.")
                    print("The JSON report and local session details are for the agent, not the blind audition.")
            else:
                result = resolve_session(args.session_dir, choice=args.choice,
                                         expected_session=args.expected_session,
                                         bundle=args.bundle, reason=args.reason)
            print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
            return 0
        if args.command == "studio-export":
            from .game_export import export_approved
            manifest = export_approved(args.approvals, library=args.library, root=args.root,
                                       trace=args.trace, cues=args.cue, bundle=args.bundle)
            if args.json:
                print(json.dumps(manifest, indent=2, sort_keys=True))
            else:
                print(f"Exported {len(manifest['cues'])} approved cue(s) to {args.bundle}. No game was changed.")
            return 0
        if args.command == "studio-serve":
            from .studio_server import serve_studio
            serve_studio(root=args.root, library=args.library, port=args.port)
            return 0
        if args.command == "verify":
            if args.folder:
                result = verify_pack(args.folder, root=args.root, presets=args.preset)
            elif args.path:
                result = verify_file(Path(args.path))
            else:
                raise RequestRejected("verify needs a path or --folder")
            print(json.dumps(result, indent=2, sort_keys=True) if args.json
                  else f"{'pass' if result.get('passed') else 'FAIL'}  {result}")
            return 0 if result.get("passed") else 1
    except (RequestRejected, PathRejected) as exc:
        print(json.dumps({"error": str(exc), "kind": "rejected"})
              if getattr(args, "json", False) else f"error: {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"error": str(exc), "kind": "failed"})
              if getattr(args, "json", False) else f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
