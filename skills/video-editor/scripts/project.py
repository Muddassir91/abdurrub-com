#!/usr/bin/env python3
"""Workspace and project management.

  python project.py init [PATH]                  # create the studio folders, READMEs, brand kit, default SFX
  python project.py raw                          # list Raw/<video> folders and what's inside
  python project.py new --video "Day 6 Claude Editor" [--src FILE ...] [--format short|long|auto] [--style NAME] [--target 60]
  python project.py list
  python project.py status [--project NAME]
  python project.py approve [--project NAME] [--version N]   # copy the approved version to Exports/

Raw/<video>/ holds the clip(s) plus that video's own assets. With exactly one video file in it, that file is
the A-roll. With several (e.g. a talking head + screen recordings), pass the A-roll clip(s) with --src;
everything else in the folder stays available as B-roll/assets.
"""
import argparse
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vecommon as vc  # noqa: E402


def cmd_init(a):
    root = vc.init_workspace(Path(a.path or "."))
    print(f"studio ready: {root}")
    for key, rel in vc.DIRS.items():
        print(f"  {rel}/")
    print("  Brand Kit/brand-kit.md  (your rule book)\n  Assets/SFX/  pop, click, whoosh, ding, riser (generated)")


def video_files(folder: Path):
    return sorted([p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in vc.VIDEO_EXT],
                  key=lambda p: p.name.lower())


def cmd_raw(a):
    ws = vc.find_workspace(a.root)
    raw = vc.wdir(ws, "raw")
    folders = sorted([p for p in raw.iterdir() if p.is_dir()], key=lambda p: p.stat().st_mtime, reverse=True) \
        if raw.exists() else []
    loose = video_files(raw) if raw.exists() else []
    if not folders and not loose:
        print(f"nothing in {raw}. Make a folder per video, e.g. 'Raw/Day 6 Claude Editor/', and put the clip in it.")
    for f in folders:
        print(f"{f.name}/")
        for p in sorted(f.rglob("*")):
            if p.is_file() and p.name != "README.md":
                extra = ""
                if p.suffix.lower() in vc.VIDEO_EXT:
                    i = vc.probe(p)
                    extra = f"  video {vc.fmt_time(i['duration'])} {i['width']}x{i['height']} {i['orientation']}" \
                            + ("" if i["has_audio"] else " (no audio)")
                print(f"    {p.relative_to(f).as_posix()}{extra}")
    for p in loose:
        if p.parent == raw:
            print(f"(loose file) {p.name}")


def cmd_new(a):
    ws = vc.find_workspace(a.root)
    if not (ws / vc.WORKSPACE_MARKER).exists():
        vc.init_workspace(ws)
    raw = vc.wdir(ws, "raw")
    folder = None
    if a.video:
        folder = raw / a.video
        if not folder.is_dir():
            cands = [p for p in raw.iterdir() if p.is_dir() and a.video.lower() in p.name.lower()]
            if len(cands) != 1:
                vc.die(f"no single folder in Raw matching '{a.video}'. Folders: {[p.name for p in raw.iterdir() if p.is_dir()]}")
            folder = cands[0]
    srcs = []
    for s in a.src or []:
        p = Path(s)
        if not p.is_absolute():
            p = (folder / p) if folder and (folder / p).exists() else (Path.cwd() / p)
        srcs.append(p.resolve())
    if not srcs:
        if folder is None:
            dirs = sorted([p for p in raw.iterdir() if p.is_dir()], key=lambda p: p.stat().st_mtime, reverse=True)
            if not dirs:
                vc.die("no video folder in Raw/. Create Raw/<video name>/ with the clip inside, or pass --src.")
            folder = dirs[0]
        vids = video_files(folder)
        if not vids:
            vc.die(f"no video file in {folder}")
        if len(vids) > 1:
            print(f"{folder.name} has several videos; choose the A-roll (talking head) with --src:")
            for v in vids:
                i = vc.probe(v)
                print(f"  {v.relative_to(folder).as_posix()}  {vc.fmt_time(i['duration'])} {i['width']}x{i['height']}"
                      f" {'audio' if i['has_audio'] else 'NO audio'}")
            sys.exit(3)
        srcs = vids
    for s in srcs:
        if not s.exists():
            vc.die(f"source not found: {s}")
    infos = [vc.probe(s) for s in srcs]
    fmt = a.format
    if fmt == "auto":
        if a.target:
            fmt = "short" if a.target <= 180 else "long"
        else:
            fmt = "short" if infos[0]["orientation"] == "vertical" and infos[0]["duration"] < 240 else "long"
    name = vc.safe_name(a.name or (folder.name if folder else srcs[0].stem))
    proj = vc.project_dir(ws, name)
    if (proj / "edit.json").exists() and not a.force:
        vc.die(f"project '{name}' exists. Use --force to start over or pick another --name.")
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
        "target_seconds": a.target,
        "raw_folder": folder.relative_to(ws).as_posix() if folder else None,
        "created": time.strftime("%Y-%m-%d %H:%M"),
        "sources": sources,
        "segments": segments,
        "captions": {},
        "overlays": [],
        "beats": [],
        "music": None,
        "face_box": None,
    }
    vc.save_json(proj / "edit.json", edl)
    print(f"project created: {proj}")
    print(f"  format: {fmt}   style: {style}" + (f"   target: {a.target}s" if a.target else ""))
    for k, v in sources.items():
        i = infos[list(sources).index(k)]
        print(f"  A-roll {k}: {v}  ({vc.fmt_time(i['duration'])}, {i['width']}x{i['height']}, {i['fps']:.2f}fps)")
    if folder:
        others = [p for p in folder.rglob("*") if p.is_file() and p.resolve() not in srcs and p.name != "README.md"]
        if others:
            print("  assets in the video folder (usable as B-roll/overlays):")
            for p in others:
                print(f"    {p.relative_to(ws).as_posix()}")
    print("next: transcribe.py, then auto_cut.py")


def cmd_list(a):
    ws = vc.find_workspace(a.root)
    for p in sorted(vc.wdir(ws, "projects").glob("*")):
        edl = vc.load_json(p / "edit.json")
        if not edl:
            continue
        vs = vc.versions(p)
        appr = [v["n"] for v in vs if v.get("approved")]
        print(f"{p.name:32s} {edl.get('format'):6s} style={edl.get('style')}  versions={len(vs)}"
              + (f"  latest=v{vs[-1]['n']}" if vs else "") + (f"  approved=v{appr[-1]}" if appr else ""))


def cmd_status(a):
    ws = vc.find_workspace(a.root)
    proj = vc.resolve_project(ws, a.project)
    edl = vc.load_json(proj / "edit.json")
    st = vc.effective_settings(ws, edl)
    fps = vc.out_fps(ws, edl, st)
    vs = vc.versions(proj)
    print(f"project: {proj.name}  format={edl['format']}  style={edl.get('style')}  target={edl.get('target_seconds')}")
    print(f"segments: {len(edl['segments'])}  overlays: {len(edl.get('overlays') or [])}  beats: {len(edl.get('beats') or [])}"
          f"   output length: {vc.fmt_time(vc.total_duration(edl, fps))}  fps={fps}")
    for k in edl["sources"]:
        tp = vc.transcript_path(proj, vc.src_path(ws, edl, k))
        print(f"  source {k}: {edl['sources'][k]}  transcript={'yes' if tp.exists() else 'NO'}")
    for v in vs:
        print(f"  v{v['n']}: {v.get('file')}  {vc.fmt_time(v.get('duration', 0))}  {v.get('created', '')}  "
              f"{'APPROVED ' if v.get('approved') else ''}{v.get('summary', '')}")
    if vs and edl != vc.version_edl(proj, vs[-1]["n"]):
        print("  (edit.json has changes that are not rendered yet)")
    notes = vc.load_json(proj / "notes.json", [])
    open_notes = [n for n in notes if n.get("status", "open") in ("open", "sent")]
    if open_notes:
        print(f"open notes ({len(open_notes)}):")
        for n in sorted(open_notes, key=lambda n: n.get("t", 0)):
            where = f"beat {n['beat']}" if n.get("beat") else vc.fmt_time(n.get("t", 0))
            print(f"  [v{n.get('version')}] {where}  {n.get('kind', 'note')}: {n['text']}")


def cmd_approve(a):
    ws = vc.find_workspace(a.root)
    proj = vc.resolve_project(ws, a.project)
    vs = vc.versions(proj)
    if not vs:
        vc.die("nothing rendered yet")
    n = int(str(a.version).lstrip("vV")) if a.version else vs[-1]["n"]
    meta = next((v for v in vs if v["n"] == n), None)
    if not meta:
        vc.die(f"no v{n}")
    if meta.get("draft"):
        vc.die(f"v{n} is a draft render (low quality). Render a final version first: render.py --project {proj.name}")
    exp = vc.wdir(ws, "exports")
    exp.mkdir(exist_ok=True)
    out = exp / f"{proj.name}.mp4"
    if out.exists():
        out = exp / f"{proj.name}_v{n}.mp4"
    shutil.copy(ws / meta["file"], out)
    if meta.get("srt") and (ws / meta["srt"]).exists():
        shutil.copy(ws / meta["srt"], out.with_suffix(".srt"))
    meta["approved"] = True
    meta["exported_to"] = out.relative_to(ws).as_posix()
    vc.save_json(proj / "versions" / f"v{n}.json", {k: v for k, v in meta.items() if k != "n"})
    print(f"APPROVED v{n} -> {out}")
    print("Now update Brand Kit/brand-kit.md with the rules learned this round (see SKILL.md, 'Learning loop').")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=None, help="workspace root (default: search upward from cwd)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init")
    p.add_argument("path", nargs="?")
    sub.add_parser("raw")
    p = sub.add_parser("new")
    p.add_argument("--video", help="folder name inside Raw/")
    p.add_argument("--name")
    p.add_argument("--format", default="auto", choices=["auto", "short", "long"])
    p.add_argument("--style")
    p.add_argument("--target", type=float, help="target length in seconds")
    p.add_argument("--src", nargs="*")
    p.add_argument("--force", action="store_true")
    sub.add_parser("list")
    p = sub.add_parser("status")
    p.add_argument("--project")
    p = sub.add_parser("approve")
    p.add_argument("--project")
    p.add_argument("--version")
    a = ap.parse_args()
    {"init": cmd_init, "raw": cmd_raw, "new": cmd_new, "list": cmd_list, "status": cmd_status,
     "approve": cmd_approve}[a.cmd](a)


if __name__ == "__main__":
    main()
