#!/usr/bin/env python3
"""Workspace and project management.

  python project.py init [PATH]                         # create the workspace folders
  python project.py new --name my-reel [--format short|long|auto] [--style NAME] [--src FILE ...]
  python project.py list
  python project.py status [--project NAME]
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vecommon as vc  # noqa: E402


def cmd_init(a):
    root = vc.init_workspace(Path(a.path or "."))
    print(f"workspace ready: {root}")
    for d in ["references", "raw footage", "export", "styles", "projects", "fonts", "music"]:
        print(f"  {d}/")


def newest_raw(ws):
    files = [p for p in (ws / "raw footage").glob("*") if p.suffix.lower() in vc.VIDEO_EXT]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return files


def cmd_new(a):
    ws = vc.find_workspace(a.root)
    if not (ws / vc.WORKSPACE_MARKER).exists():
        vc.init_workspace(ws)
    srcs = [Path(s) for s in (a.src or [])]
    if not srcs:
        raw = newest_raw(ws)
        if not raw:
            vc.die(f"no video in '{ws / 'raw footage'}'. Put your clip there or pass --src.")
        srcs = [raw[0]]
    srcs = [(s if s.is_absolute() else (Path.cwd() / s)).resolve() for s in srcs]
    for s in srcs:
        if not s.exists():
            vc.die(f"source not found: {s}")
    infos = [vc.probe(s) for s in srcs]
    fmt = a.format
    if fmt == "auto":
        fmt = "short" if infos[0]["orientation"] == "vertical" and infos[0]["duration"] < 240 else "long"
    name = vc.safe_name(a.name or srcs[0].stem)
    proj = vc.project_dir(ws, name)
    if (proj / "edit.json").exists() and not a.force:
        vc.die(f"project '{name}' exists. Use --force to overwrite or pick another --name.")
    for d in ["transcripts", "versions", "cache", "inspect", "render"]:
        (proj / d).mkdir(parents=True, exist_ok=True)

    marker = vc.load_json(ws / vc.WORKSPACE_MARKER, {})
    style = a.style or marker.get("default_style", {}).get(fmt, f"{fmt}-default")
    sources, segments = {}, []
    for i, (s, info) in enumerate(zip(srcs, infos)):
        key = chr(ord("A") + i) if i < 26 else f"S{i}"
        try:
            rel = s.relative_to(ws).as_posix()
        except ValueError:
            rel = str(s)
        sources[key] = rel
        segments.append({"id": f"s{i + 1:03d}", "src": key, "in": 0.0, "out": round(info["duration"], 3),
                         "zoom": 1.0, "note": "full clip (run auto_cut.py)"})
    edl = {
        "project": name,
        "format": fmt,
        "style": style,
        "created": time.strftime("%Y-%m-%d %H:%M"),
        "sources": sources,
        "segments": segments,
        "captions": {},
        "music": None,
    }
    vc.save_json(proj / "edit.json", edl)
    print(f"project created: {proj}")
    print(f"  format: {fmt}   style: {style}")
    for k, v in sources.items():
        i = infos[list(sources).index(k)]
        print(f"  source {k}: {v}  ({vc.fmt_time(i['duration'])}, {i['width']}x{i['height']}, {i['fps']:.2f}fps)")
    print("next: python transcribe.py --project", name, " then  python auto_cut.py --project", name)


def cmd_list(a):
    ws = vc.find_workspace(a.root)
    for p in sorted((ws / "projects").glob("*")):
        edl = vc.load_json(p / "edit.json")
        if not edl:
            continue
        vs = vc.versions(p)
        print(f"{p.name:30s} {edl.get('format'):6s} style={edl.get('style')}  versions={len(vs)}"
              + (f"  latest=v{vs[-1]['n']}" if vs else ""))


def cmd_status(a):
    ws = vc.find_workspace(a.root)
    proj = vc.resolve_project(ws, a.project)
    edl = vc.load_json(proj / "edit.json")
    st = vc.effective_settings(ws, edl)
    fps = vc.out_fps(ws, edl, st)
    vs = vc.versions(proj)
    print(f"project: {proj.name}  format={edl['format']}  style={edl.get('style')}")
    print(f"segments: {len(edl['segments'])}   output length: {vc.fmt_time(vc.total_duration(edl, fps))}  fps={fps}")
    for k in edl["sources"]:
        tp = vc.transcript_path(proj, vc.src_path(ws, edl, k))
        print(f"  source {k}: {edl['sources'][k]}  transcript={'yes' if tp.exists() else 'NO'}")
    for v in vs:
        print(f"  v{v['n']}: {v.get('file')}  {vc.fmt_time(v.get('duration', 0))}  {v.get('created', '')}  {v.get('summary', '')}")
    notes = vc.load_json(proj / "notes.json", [])
    open_notes = [n for n in notes if n.get("status", "open") == "open"]
    if open_notes:
        print(f"open notes ({len(open_notes)}):")
        for n in sorted(open_notes, key=lambda n: n["t"]):
            print(f"  [v{n.get('version')}] {vc.fmt_time(n['t'])}  {n['text']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=None, help="workspace root (default: search upward from cwd)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init")
    p.add_argument("path", nargs="?")
    p = sub.add_parser("new")
    p.add_argument("--name")
    p.add_argument("--format", default="auto", choices=["auto", "short", "long"])
    p.add_argument("--style")
    p.add_argument("--src", nargs="*")
    p.add_argument("--force", action="store_true")
    sub.add_parser("list")
    p = sub.add_parser("status")
    p.add_argument("--project")
    a = ap.parse_args()
    {"init": cmd_init, "new": cmd_new, "list": cmd_list, "status": cmd_status}[a.cmd](a)


if __name__ == "__main__":
    main()
