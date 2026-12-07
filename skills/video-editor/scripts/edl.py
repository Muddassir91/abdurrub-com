#!/usr/bin/env python3
"""Inspect and surgically edit a project's edit.json. This is how timestamp notes get fixed.

TIME BASIS: --at/--from/--to are OUTPUT times (what the viewer sees) of the CURRENT edit.json, which
equals the latest rendered version until you change it. When applying several notes, apply them from
the LATEST timestamp to the EARLIEST so earlier timestamps don't shift. `inspect` reads a rendered
version (default: latest).

  show     [--around T] [--window 6]               segments + spoken words, output timeline
  inspect  --at T [--version N]                     where T lands + frame sheets to LOOK at
  cut      --from A --to B                          remove an output range
  split    --at T
  delete   (--seg ID | --at T)
  nudge    (--seg ID | --at T) [--in D] [--out D]   move a segment's source in/out by D seconds
                                                     (--in +0.3 trims 0.3s off the start, --out -0.5 ends earlier)
  zoom     --from A --to B --level 1.15 [--cx 0.5 --cy 0.4]
  set      (--seg ID | --at T) key=value ...         zoom, cx, cy, crop_x, crop_y, volume_db, flip
  insert   --src A --in X --out Y [--after ID | --before ID]   add source footage (e.g. restore a take)
  caption  --from A --to B (--hide | --show | --position-y 0.75)
  caption  --replace WORD NEW                        global spelling fix in captions
  caption  --set key=value ...                        global caption style (size, font, words, color...)
  word     --at T --text NEW                          fix one transcribed word at output time T
  overlay  list                                       overlays with output times + warnings (face, hook)
  overlay  add --at T --dur 1.5 type=text text="3 *free* tools" pos=upper anim=pop
  overlay  add --at T --dur 2 type=broll file=screenrec.mp4 mode=full
  overlay  add --at T --json '{"type":"html","html":"<div>...</div>","css":"..."}'
  overlay  set --id o3 [--at T] [--dur D] key=value ...   (key=null removes a key)
  overlay  rm  --id o3
           (--at is output time; it's stored as a SOURCE anchor so it stays on the same word. --fixed pins it
            to output time instead, for intros/outros)
  face     --x 0.3 --y 0.15 --w 0.4 --h 0.35 | --clear   face box (fractions) graphics must avoid
  grid     --at T [--source]                          frame with a labelled 10% grid, to measure positions
  music    set --file NAME [--db -24] [--start S] [--hook-db 4 --hook-seconds 5]
  music    cue --at T --dur 2 --db 6                  louder/quieter (+/- dB) for a moment (a drop, a reveal)
  music    off
  reset    --version N                                edit.json := that version's edit list
  undo                                                restore edit.json.bak (one level)
"""
import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vecommon as vc  # noqa: E402

EPS = 1e-3


class Ctx:
    def __init__(self, a):
        self.ws = vc.find_workspace(a.root)
        self.proj = vc.resolve_project(self.ws, a.project)
        self.edl = vc.load_json(self.proj / "edit.json")
        self.st = vc.effective_settings(self.ws, self.edl)
        self.fps = vc.out_fps(self.ws, self.edl, self.st)

    def save(self, msg):
        shutil.copy(self.proj / "edit.json", self.proj / "edit.json.bak")
        vc.save_json(self.proj / "edit.json", self.edl)
        with open(self.proj / "changes.log", "a", encoding="utf-8") as f:
            f.write(msg + "\n")
        print(msg)
        print(f"new length: {vc.fmt_time(vc.total_duration(self.edl, self.fps))}  segments: {len(self.edl['segments'])}"
              "  (edit.json saved; run render.py to make the next version)")

    def seg_by(self, a):
        if getattr(a, "seg", None):
            for i, s in enumerate(self.edl["segments"]):
                if s["id"] == a.seg:
                    return i
            vc.die(f"no segment {a.seg}")
        loc = vc.locate(self.edl, self.fps, vc.parse_time(a.at))
        if not loc:
            vc.die("time outside the timeline")
        return loc["index"]


def words_in(ctx, edl=None):
    edl = edl or ctx.edl
    return vc.output_words(edl, vc.load_words(ctx.proj, ctx.ws, edl), ctx.fps)


def split_at(ctx, t) -> int:
    """Split so that a segment boundary exists at output time t. Returns index of segment starting at t."""
    lay = vc.layout(ctx.edl, ctx.fps)
    for item in lay:
        if abs(item["start"] - t) < EPS:
            return item["index"]
        if item["start"] < t < item["end"]:
            if t - item["start"] < 1 / ctx.fps or item["end"] - t < 1 / ctx.fps:
                return item["index"] + (1 if t - item["start"] >= item["end"] - t else 0)
            s = item["seg"]
            cut = s["in"] + (t - item["start"])
            a, b = dict(s), dict(s)
            a["out"] = round(cut, 3)
            b["in"] = round(cut, 3)
            b["id"] = vc.next_seg_id(ctx.edl)
            ctx.edl["segments"][item["index"]:item["index"] + 1] = [a, b]
            return item["index"] + 1
    return len(ctx.edl["segments"])


# ----------------------------------------------------------------------------- read-only

def cmd_show(ctx, a):
    lay = vc.layout(ctx.edl, ctx.fps)
    words = words_in(ctx)
    lo, hi = -1, 1e9
    if a.around is not None:
        c = vc.parse_time(a.around)
        lo, hi = c - a.window, c + a.window
    print(f"project {ctx.proj.name}  segments {len(lay)}  length {vc.fmt_time(lay[-1]['end'] if lay else 0)}  "
          f"fps {ctx.fps}  (ids are labels, not positions)")
    for it in lay:
        if it["end"] < lo or it["start"] > hi:
            continue
        s = it["seg"]
        txt = " ".join(w["w"] for w in words if w["seg"] == s["id"])
        extra = "".join(f" {k}={s[k]}" for k in ("zoom", "crop_x", "volume_db", "flip") if k in s and s[k] not in (1.0, None))
        print(f"{s['id']}  out {vc.fmt_time(it['start'])}-{vc.fmt_time(it['end'])}  "
              f"src {s['src']} {vc.fmt_time(s['in'])}-{vc.fmt_time(s['out'])}{extra}\n      {txt}")


def frame_sheet(items, out: Path, width: int):
    """items: list of (video_path, time). Builds one horizontal strip image."""
    tmp = out.parent / (out.stem + "_parts")
    tmp.mkdir(parents=True, exist_ok=True)
    for i, (path, t) in enumerate(items):
        vc.ff(["-ss", f"{max(0, t):.3f}", "-i", str(path), "-frames:v", "1", "-vf", f"scale={width}:-2",
               "-q:v", "4", str(tmp / f"f{i:03d}.jpg")])
    n = len(items)
    vc.ff(["-framerate", "1", "-i", str(tmp / "f%03d.jpg"), "-vf", f"tile={n}x1:padding=6:color=white",
           "-frames:v", "1", "-q:v", "4", str(out)])
    shutil.rmtree(tmp, ignore_errors=True)
    return out


def cmd_inspect(ctx, a):
    t = vc.parse_time(a.at)
    vs = vc.versions(ctx.proj)
    if a.version:
        n = int(str(a.version).lstrip("vV"))
    elif vs:
        n = vs[-1]["n"]
    else:
        n = None
    edl = vc.version_edl(ctx.proj, n) if n else ctx.edl
    loc = vc.locate(edl, ctx.fps, t)
    if not loc:
        vc.die("time outside the timeline")
    s = loc["seg"]
    lay = vc.layout(edl, ctx.fps)
    print(f"v{n} @ {vc.fmt_time(t)} -> segment {s['id']} (#{loc['index'] + 1}/{len(lay)}), "
          f"out {vc.fmt_time(loc['start'])}-{vc.fmt_time(loc['end'])}")
    print(f"  source {s['src']} = {edl['sources'][s['src']]}")
    print(f"  source time {vc.fmt_time(loc['src_time'])}  (segment src {vc.fmt_time(s['in'])}-{vc.fmt_time(s['out'])}, zoom {s.get('zoom', 1.0)})")
    print(f"  distance to cut: {t - loc['start']:.2f}s after previous cut, {loc['end'] - t:.2f}s before next cut")
    if loc["index"] > 0:
        p = lay[loc["index"] - 1]["seg"]
        print(f"  previous segment {p['id']} src {p['src']} {vc.fmt_time(p['in'])}-{vc.fmt_time(p['out'])}")
    if edl is not ctx.edl and ctx.edl != edl:
        print("  NOTE: edit.json has changed since this version; times for edit commands use edit.json.")

    words = words_in(ctx, edl)
    near = [w for w in words if t - 4 <= w["s"] <= t + 4]
    print("  words (output time):")
    print("   " + " ".join(f"{w['w']}@{w['s']:.2f}" + ("<<" if w["s"] <= t < w["e"] else "") for w in near))
    chunks = vc.caption_chunks(words, vc.effective_settings(ctx.ws, edl).get("captions", {}))
    for c in chunks:
        if c["s"] <= t < c["e"]:
            print(f"  caption on screen: \"{c['text']}\" ({vc.fmt_time(c['s'])}-{vc.fmt_time(c['e'])})")

    out_dir = ctx.proj / "inspect"
    out_dir.mkdir(exist_ok=True)
    tag = f"v{n}_{t:.2f}".replace(".", "_") if n else f"edit_{t:.2f}".replace(".", "_")
    w = 300 if edl and vc.effective_settings(ctx.ws, edl)["output"]["height"] > vc.effective_settings(ctx.ws, edl)["output"]["width"] else 420
    if n:
        meta = next(v for v in vs if v["n"] == n)
        vid = ctx.ws / meta["file"]
        dur = meta.get("duration", 1e9)
        pts = [min(max(0, t + d), dur - 0.05) for d in (-1.0, -0.5, -0.2, 0.0, 0.2, 0.5, 1.0)]
        sheet = frame_sheet([(vid, p) for p in pts], out_dir / f"{tag}_output.jpg", w)
        print(f"  OUTPUT frames {', '.join(f'{p:.2f}' for p in pts)}s -> {sheet}")
    src = vc.src_path(ctx.ws, edl, s["src"])
    spts = [s["in"] - 0.6, s["in"], loc["src_time"], s["out"] - 0.05, s["out"] + 0.6]
    sheet2 = frame_sheet([(src, p) for p in spts], out_dir / f"{tag}_source.jpg", w)
    print(f"  SOURCE frames (before-in, in, at, out, after-out) {', '.join(f'{p:.2f}' for p in spts)}s -> {sheet2}")
    print("  Read both images to see what is wrong before editing.")


# ----------------------------------------------------------------------------- edits

def cmd_cut(ctx, a):
    A, B = vc.parse_time(a.__dict__["from"]), vc.parse_time(a.to)
    if B <= A:
        vc.die("--to must be after --from")
    i0 = split_at(ctx, A)
    i1 = split_at(ctx, B)
    removed = ctx.edl["segments"][i0:i1]
    del ctx.edl["segments"][i0:i1]
    ctx.save(f"cut {vc.fmt_time(A)}-{vc.fmt_time(B)} ({B - A:.2f}s): removed " +
             ", ".join(f"{s['id']}[{s['src']} {s['in']:.2f}-{s['out']:.2f}]" for s in removed))


def cmd_split(ctx, a):
    t = vc.parse_time(a.at)
    i = split_at(ctx, t)
    ctx.save(f"split at {vc.fmt_time(t)} -> segment {ctx.edl['segments'][min(i, len(ctx.edl['segments']) - 1)]['id']} starts there")


def cmd_delete(ctx, a):
    i = ctx.seg_by(a)
    s = ctx.edl["segments"].pop(i)
    ctx.save(f"deleted {s['id']} [{s['src']} {s['in']:.2f}-{s['out']:.2f}]")


def cmd_nudge(ctx, a):
    i = ctx.seg_by(a)
    s = ctx.edl["segments"][i]
    old = (s["in"], s["out"])
    dur = vc.probe(vc.src_path(ctx.ws, ctx.edl, s["src"]))["duration"]
    if a.in_ is not None:
        s["in"] = round(min(max(0.0, s["in"] + a.in_), s["out"] - 0.1), 3)
    if a.out is not None:
        s["out"] = round(max(min(dur, s["out"] + a.out), s["in"] + 0.1), 3)
    ctx.save(f"nudged {s['id']}: in {old[0]:.2f}->{s['in']:.2f}, out {old[1]:.2f}->{s['out']:.2f}")


def cmd_zoom(ctx, a):
    A, B = vc.parse_time(a.__dict__["from"]), vc.parse_time(a.to)
    i0 = split_at(ctx, A)
    i1 = split_at(ctx, B)
    for s in ctx.edl["segments"][i0:i1]:
        s["zoom"] = a.level
        s["cx"], s["cy"] = a.cx, a.cy
    ctx.save(f"zoom {a.level} on {vc.fmt_time(A)}-{vc.fmt_time(B)} ({i1 - i0} segment(s))")


def parse_kv(pairs):
    out = {}
    for kv in pairs:
        k, v = kv.split("=", 1)
        v = v.strip()
        if v.lower() in ("true", "false"):
            out[k] = v.lower() == "true"
        elif v.lower() in ("null", "none"):
            out[k] = None
        else:
            try:
                out[k] = float(v) if "." in v or v.lstrip("-").isdigit() else v
                if isinstance(out[k], float) and out[k].is_integer() and "." not in v:
                    out[k] = int(out[k])
            except ValueError:
                out[k] = v
    return out


def cmd_set(ctx, a):
    i = ctx.seg_by(a)
    kv = parse_kv(a.pairs)
    for k in ("in", "out", "src", "id"):
        if k in kv:
            vc.die(f"use nudge/insert to change '{k}'")
    ctx.edl["segments"][i].update(kv)
    ctx.save(f"set {ctx.edl['segments'][i]['id']}: {kv}")


def cmd_insert(ctx, a):
    if a.src not in ctx.edl["sources"]:
        vc.die(f"unknown source {a.src}; sources: {list(ctx.edl['sources'])}")
    seg = {"id": vc.next_seg_id(ctx.edl), "src": a.src, "in": round(vc.parse_time(a.in_), 3),
           "out": round(vc.parse_time(a.out), 3), "zoom": 1.0, "note": "inserted"}
    segs = ctx.edl["segments"]
    pos = len(segs)
    ref = a.after or a.before
    if ref:
        idx = next((i for i, s in enumerate(segs) if s["id"] == ref), None)
        if idx is None:
            vc.die(f"no segment {ref}")
        pos = idx + 1 if a.after else idx
    segs.insert(pos, seg)
    ctx.save(f"inserted {seg['id']} [{a.src} {seg['in']:.2f}-{seg['out']:.2f}] at position {pos + 1}")


def out_range_to_src(ctx, A, B):
    res = []
    for it in vc.layout(ctx.edl, ctx.fps):
        lo, hi = max(A, it["start"]), min(B, it["end"])
        if hi - lo > EPS:
            s = it["seg"]
            res.append((s["src"], round(s["in"] + lo - it["start"], 3), round(s["in"] + hi - it["start"], 3)))
    return res


def cmd_caption(ctx, a):
    cap = ctx.edl.setdefault("captions", {})
    if a.replace:
        cap.setdefault("replace", {})[vc.norm_word(a.replace[0])] = a.replace[1]
        return ctx.save(f"caption replace '{a.replace[0]}' -> '{a.replace[1]}'")
    if a.set:
        kv = parse_kv(a.set)
        cap.update(kv)
        return ctx.save(f"caption style: {kv}")
    if a.__dict__.get("from") is None or a.to is None:
        vc.die("caption needs --from/--to with --hide/--show/--position-y, or --replace, or --set")
    A, B = vc.parse_time(a.__dict__["from"]), vc.parse_time(a.to)
    ov = cap.setdefault("overrides", [])
    for src, x, y in out_range_to_src(ctx, A, B):
        entry = {"src": src, "from": x, "to": y}
        if a.hide:
            entry["hide"] = True
        elif a.show:
            entry["hide"] = False
        elif a.position_y is not None:
            entry["position_y"] = a.position_y
        else:
            vc.die("give --hide, --show or --position-y")
        ov.insert(0, entry)  # newest override wins
    ctx.save(f"caption override {vc.fmt_time(A)}-{vc.fmt_time(B)}: "
             f"{'hide' if a.hide else 'show' if a.show else f'position_y={a.position_y}'}")


def cmd_word(ctx, a):
    t = vc.parse_time(a.at)
    words = words_in(ctx)
    if not words:
        vc.die("no transcript")
    w = min(words, key=lambda w: 0 if w["s"] <= t < w["e"] else min(abs(w["s"] - t), abs(w["e"] - t)))
    tp = vc.transcript_path(ctx.proj, vc.src_path(ctx.ws, ctx.edl, w["src"]))
    data = vc.load_json(tp)
    for x in data["words"]:
        if abs(x["s"] - w["st"]) < EPS:
            old = x["w"]
            x["w"] = a.text
            vc.save_json(tp, data)
            print(f"word at {vc.fmt_time(w['s'])}: '{old}' -> '{a.text}' (transcript updated)")
            return
    vc.die("word not found in transcript")


# ----------------------------------------------------------------------------- overlays, face, music

def anchor(ctx, t):
    """Output time -> source anchor {src, at} (so the item stays on the same word after re-cuts)."""
    loc = vc.locate(ctx.edl, ctx.fps, t)
    if not loc:
        vc.die("time outside the timeline")
    return {"src": loc["seg"]["src"], "at": round(loc["src_time"], 3)}


def find_overlay(ctx, oid):
    for i, o in enumerate(ctx.edl.get("overlays") or []):
        if o.get("id") == oid:
            return i, o
    vc.die(f"no overlay {oid}. Use: edl.py overlay list")


def cmd_overlay(ctx, a):
    import json
    import graphics as gx
    ovs = ctx.edl.setdefault("overlays", [])
    if a.op == "list":
        items, warns = gx.resolved(ctx.ws, ctx.edl, ctx.st, ctx.fps)
        shown = {it["ov"]["id"] for it in items}
        for it in items:
            o = it["ov"]
            label = o.get("text") or o.get("file") or o.get("label") or ("<html>" if o.get("html") else "")
            print(f"{o['id']:5s} {vc.fmt_time(it['t'])}-{vc.fmt_time(it['t'] + it['dur'])}  {o.get('type', 'text'):8s} "
                  f"{str(label)[:50]}  pos={o.get('pos', '')}{' x=%s' % o['x'] if 'x' in o else ''} anim={o.get('anim', '')}")
        for o in ovs:
            if o.get("id") not in shown:
                print(f"{o.get('id'):5s} (not shown{': disabled' if o.get('disabled') else ''})")
        for w in warns:
            print("WARNING:", w)
        return
    if a.op == "add":
        ov = json.loads(a.json) if a.json else {}
        ov.update(parse_kv(a.pairs or []))
        if a.at is not None:
            ov.update(anchor(ctx, vc.parse_time(a.at)) if not a.fixed else {"t": vc.parse_time(a.at)})
        elif "at" not in ov and "t" not in ov:
            vc.die("give --at T (output time)")
        if a.dur:
            ov["dur"] = a.dur
        ov.setdefault("type", "text")
        used = {o.get("id") for o in ovs}
        n = len(ovs) + 1
        while f"o{n}" in used:
            n += 1
        ov.setdefault("id", f"o{n}")
        ovs.append(ov)
        return ctx.save(f"overlay {ov['id']} added at {a.at}: {ov.get('type')} {ov.get('text') or ov.get('file') or ''}")
    i, ov = find_overlay(ctx, a.id)
    if a.op == "rm":
        ovs.pop(i)
        return ctx.save(f"overlay {a.id} removed")
    if a.op == "set":
        if a.json:
            ov.update(json.loads(a.json))
        kv = parse_kv(a.pairs or [])
        for k in [k for k, v in kv.items() if v is None]:
            ov.pop(k, None)
            kv.pop(k)
        ov.update(kv)
        if a.at is not None:
            for k in ("src", "at", "t"):
                ov.pop(k, None)
            ov.update(anchor(ctx, vc.parse_time(a.at)) if not a.fixed else {"t": vc.parse_time(a.at)})
        if a.dur:
            ov["dur"] = a.dur
        return ctx.save(f"overlay {a.id} updated: {kv}{' moved to ' + a.at if a.at else ''}")


def cmd_face(ctx, a):
    if a.clear:
        ctx.edl["face_box"] = None
        return ctx.save("face box cleared")
    box = {"x": a.x, "y": a.y, "w": a.w, "h": a.h}
    if None in box.values():
        vc.die("give --x --y --w --h (fractions of the output frame; use `edl.py grid --at T` to measure)")
    ctx.edl["face_box"] = box
    ctx.save(f"face box set: {box}")


def cmd_grid(ctx, a):
    """A frame of the latest render (or source) with a labelled 10% grid, to measure positions/face box."""
    t = vc.parse_time(a.at)
    vs = vc.versions(ctx.proj)
    if vs and not a.source:
        path, tt = ctx.ws / vs[-1]["file"], t
    else:
        loc = vc.locate(ctx.edl, ctx.fps, t)
        if not loc:
            vc.die("time outside the timeline")
        path, tt = vc.src_path(ctx.ws, ctx.edl, loc["seg"]["src"]), loc["src_time"]
    out = ctx.proj / "inspect" / f"grid_{t:.2f}.jpg"
    out.parent.mkdir(exist_ok=True)
    labels = []
    for k in range(1, 10):
        labels.append(f"drawtext=text='{k / 10:.1f}':x=w*{k / 10}+4:y=4:fontcolor=yellow:fontsize=h/40:box=1:boxcolor=black@0.6")
        labels.append(f"drawtext=text='{k / 10:.1f}':x=4:y=h*{k / 10}+4:fontcolor=yellow:fontsize=h/40:box=1:boxcolor=black@0.6")
    vf = "drawgrid=w=iw/10:h=ih/10:t=2:c=yellow@0.7," + ",".join(labels) + ",scale=720:-2"
    face = ctx.edl.get("face_box")
    if face and not a.source:
        vf = (f"drawbox=x=iw*{face['x']}:y=ih*{face['y']}:w=iw*{face['w']}:h=ih*{face['h']}:color=red@0.9:t=6,") + vf
    vc.ff(["-ss", f"{tt:.3f}", "-i", str(path), "-frames:v", "1", "-vf", vf, "-q:v", "3", str(out)])
    print(f"grid image: {out}\n(x and y are fractions of the frame: 0 = left/top, 1 = right/bottom"
          + ("; red box = current face_box)" if face and not a.source else ")"))


def cmd_music(ctx, a):
    m = ctx.edl.get("music") or {}
    if isinstance(m, str):
        m = {"file": m}
    if a.op == "set":
        if a.file:
            p = vc.find_asset(ctx.ws, a.file, "music")
            if not p:
                vc.die(f"'{a.file}' not found in Assets/Music (or anywhere in Assets/Raw)")
            m["file"] = p.relative_to(ctx.ws).as_posix() if p.is_relative_to(ctx.ws) else str(p)
        for k in ("db", "start"):
            if getattr(a, k) is not None:
                m[k] = getattr(a, k)
        if a.hook_db is not None:
            m["hook_boost"] = {"db": a.hook_db, "seconds": a.hook_seconds}
        ctx.edl["music"] = m
        return ctx.save(f"music: {m}")
    if a.op == "off":
        ctx.edl["music"] = None
        return ctx.save("music removed")
    if a.op == "cue":
        if not m.get("file"):
            vc.die("no music set; first: edl.py music set --file NAME")
        c = anchor(ctx, vc.parse_time(a.at))
        c.update({"dur": a.dur or 2.0, "db": a.db if a.db is not None else -10})
        m.setdefault("cues", []).append(c)
        ctx.edl["music"] = m
        return ctx.save(f"music cue at {a.at}: {c['db']:+g} dB for {c['dur']}s")


def cmd_reset(ctx, a):
    edl = vc.version_edl(ctx.proj, a.version)
    ctx.edl = edl
    ctx.save(f"reset edit.json to v{str(a.version).lstrip('vV')}")


def cmd_undo(ctx, a):
    bak = ctx.proj / "edit.json.bak"
    if not bak.exists():
        vc.die("nothing to undo")
    cur = ctx.proj / "edit.json"
    tmp = ctx.proj / "edit.json.tmpswap"
    shutil.copy(cur, tmp)
    shutil.copy(bak, cur)
    shutil.move(tmp, bak)
    print("restored previous edit.json (run undo again to redo)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root")
    ap.add_argument("--project")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("show"); p.add_argument("--around"); p.add_argument("--window", type=float, default=6)
    p = sub.add_parser("inspect"); p.add_argument("--at", required=True); p.add_argument("--version")
    p = sub.add_parser("cut"); p.add_argument("--from", required=True); p.add_argument("--to", required=True)
    p = sub.add_parser("split"); p.add_argument("--at", required=True)
    for name in ("delete",):
        p = sub.add_parser(name); p.add_argument("--seg"); p.add_argument("--at")
    p = sub.add_parser("nudge"); p.add_argument("--seg"); p.add_argument("--at")
    p.add_argument("--in", dest="in_", type=float); p.add_argument("--out", type=float)
    p = sub.add_parser("zoom"); p.add_argument("--from", required=True); p.add_argument("--to", required=True)
    p.add_argument("--level", type=float, required=True); p.add_argument("--cx", type=float, default=0.5)
    p.add_argument("--cy", type=float, default=0.45)
    p = sub.add_parser("set"); p.add_argument("--seg"); p.add_argument("--at"); p.add_argument("pairs", nargs="+")
    p = sub.add_parser("insert"); p.add_argument("--src", required=True); p.add_argument("--in", dest="in_", required=True)
    p.add_argument("--out", required=True); p.add_argument("--after"); p.add_argument("--before")
    p = sub.add_parser("caption"); p.add_argument("--from"); p.add_argument("--to")
    p.add_argument("--hide", action="store_true"); p.add_argument("--show", action="store_true")
    p.add_argument("--position-y", type=float); p.add_argument("--replace", nargs=2)
    p.add_argument("--set", nargs="+")
    p = sub.add_parser("word"); p.add_argument("--at", required=True); p.add_argument("--text", required=True)
    p = sub.add_parser("overlay"); p.add_argument("op", choices=["list", "add", "set", "rm"])
    p.add_argument("--id"); p.add_argument("--at"); p.add_argument("--dur", type=float)
    p.add_argument("--json", help="overlay fields as JSON (for html, style, etc.)")
    p.add_argument("--fixed", action="store_true", help="pin to output time instead of the spoken word")
    p.add_argument("pairs", nargs="*")
    p = sub.add_parser("face"); p.add_argument("--clear", action="store_true")
    for k in ("x", "y", "w", "h"):
        p.add_argument(f"--{k}", type=float)
    p = sub.add_parser("grid"); p.add_argument("--at", required=True); p.add_argument("--source", action="store_true")
    p = sub.add_parser("music"); p.add_argument("op", choices=["set", "cue", "off"])
    p.add_argument("--file"); p.add_argument("--db", type=float); p.add_argument("--start", type=float)
    p.add_argument("--hook-db", type=float); p.add_argument("--hook-seconds", type=float, default=5)
    p.add_argument("--at"); p.add_argument("--dur", type=float)
    p = sub.add_parser("reset"); p.add_argument("--version", required=True)
    sub.add_parser("undo")
    a = ap.parse_args()
    if a.cmd in ("delete", "nudge", "set") and not (a.seg or a.at):
        vc.die("give --seg ID or --at TIME")
    if a.cmd == "overlay" and a.op in ("set", "rm") and not a.id:
        vc.die("give --id (see: edl.py overlay list)")
    if a.cmd == "music" and a.op == "cue" and not a.at:
        vc.die("give --at T")
    ctx = Ctx(a)
    globals()["cmd_" + a.cmd](ctx, a)


if __name__ == "__main__":
    main()
