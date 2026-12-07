#!/usr/bin/env python3
"""Storyboard: the edit as a list of beats (one card per 2-4 s idea), for review before/after a draft.

Beats live in edit.json "beats", anchored to SOURCE time like overlays, so they survive re-cuts:
  {"id": "b3", "title": "the problem", "plan": "zoom in + 'free' sticker, whoosh",
   "a": {"src": "A", "at": 12.40}, "b": {"src": "A", "at": 15.10}}

  python storyboard.py auto  --project P [--min 2 --max 4] [--force]   # split the talk into beats
  python storyboard.py show  --project P [--version N]                  # cards as text (what you say, what's on screen)
  python storyboard.py build --project P [--version N]                  # + thumbnails -> versions/vN_beats/, storyboard.json
  python storyboard.py set   --project P --id b3 title="..." plan="..."
  python storyboard.py merge --project P --ids b3 b4    |   split --id b3 --at T (output time)

Review (dashboard Storyboard tab or notes.json): each card gets Approve / Reject / Feedback. Those land in
notes.json as {"beat": "b3", "kind": "approve"|"reject"|"feedback", "text": ...}.
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vecommon as vc  # noqa: E402
import graphics as gx  # noqa: E402

SENT_END = re.compile(r"[.!?]$")


def out_time(edl, anc, fps, end=False):
    if not anc:
        return None
    if "t" in anc:
        return float(anc["t"])
    t = gx.resolve(edl, {"src": anc["src"], "at": anc["at"] - (0.002 if end else 0)}, fps)
    return None if t is None else (t + (0.002 if end else 0))


def beat_range(edl, beat, fps):
    a = out_time(edl, beat.get("a"), fps)
    b = out_time(edl, beat.get("b"), fps, end=True)
    total = vc.total_duration(edl, fps)
    if a is None and b is None:
        return None
    if a is None:  # start was cut: begin at the previous visible content
        a = max(0.0, b - 0.5)
    if b is None:
        b = min(total, a + 2.0)
    return max(0.0, a), min(total, max(b, a + 0.1))


def auto_beats(edl, words, fps, lo=2.0, hi=4.0):
    """Group spoken words into beats of about lo..hi seconds, breaking at sentence ends and pauses."""
    if not words:
        total = vc.total_duration(edl, fps)
        n = max(1, round(total / ((lo + hi) / 2)))
        return [{"id": f"b{i + 1}", "title": "", "plan": "",
                 "a": {"t": round(total * i / n, 3)}, "b": {"t": round(total * (i + 1) / n, 3)}} for i in range(n)]
    beats, cur = [], []

    def flush():
        if cur:
            beats.append(list(cur))
            cur.clear()

    for i, w in enumerate(words):
        cur.append(w)
        dur = cur[-1]["e"] - cur[0]["s"]
        nxt = words[i + 1] if i + 1 < len(words) else None
        gap = (nxt["s"] - w["e"]) if nxt else 9
        natural = SENT_END.search(w["w"]) or gap > 0.35
        if dur >= hi or (dur >= lo and natural):
            flush()
    flush()
    if len(beats) > 1 and beats[-1][-1]["e"] - beats[-1][0]["s"] < lo * 0.6:
        beats[-2].extend(beats.pop())
    out = []
    for i, ws_ in enumerate(beats):
        out.append({"id": f"b{i + 1}", "title": " ".join(w["w"] for w in ws_[:5]), "plan": "",
                    "a": {"src": ws_[0]["src"], "at": round(ws_[0]["st"], 3)},
                    "b": {"src": ws_[-1]["src"], "at": round(ws_[-1]["st"] + (ws_[-1]["e"] - ws_[-1]["s"]), 3)}})
    return out


def note_status(notes, beat_id):
    st, fb = "pending", []
    for n in notes:
        if n.get("beat") != beat_id:
            continue
        k = n.get("kind", "feedback")
        if k in ("approve", "reject"):
            st = "approved" if k == "approve" else "rejected"
        if n.get("text") and n.get("status", "open") in ("open", "sent"):
            fb.append(n["text"])
    return st, fb


def cards(ws, proj, version=None, thumbs=False):
    """Build the storyboard cards for a version (default: latest; falls back to edit.json if nothing rendered)."""
    vs = vc.versions(proj)
    meta = None
    if vs:
        n = int(str(version).lstrip("vV")) if version else vs[-1]["n"]
        meta = next((v for v in vs if v["n"] == n), vs[-1])
        edl = vc.version_edl(proj, meta["n"])
    else:
        edl = vc.load_json(proj / "edit.json")
    cur = vc.load_json(proj / "edit.json")
    beats = cur.get("beats") or edl.get("beats") or []
    st = vc.effective_settings(ws, edl)
    fps = vc.out_fps(ws, edl, st)
    words = vc.output_words(edl, vc.load_words(proj, ws, edl), fps)
    chunks = vc.caption_chunks(words, st.get("captions", {}))
    items, _ = gx.resolved(ws, edl, st, fps)
    sfx = (meta or {}).get("sfx", [])
    notes = vc.load_json(proj / "notes.json", [])
    out = []
    tdir = proj / "versions" / f"v{meta['n']}_beats" if meta else None
    for b in beats:
        r = beat_range(edl, b, fps)
        if not r:
            out.append({"id": b["id"], "title": b.get("title", ""), "plan": b.get("plan", ""), "cut": True,
                        "status": note_status(notes, b["id"])[0]})
            continue
        t0, t1 = r
        say = " ".join(w["w"] for w in words if t0 - 0.01 <= w["s"] < t1)
        caps = [c["text"] for c in chunks if c["s"] < t1 and c["e"] > t0]
        ons, brolls = [], []
        for it in items:
            if it["t"] < t1 and it["t"] + it["dur"] > t0:
                o = it["ov"]
                label = o.get("text") or o.get("file") or o.get("label") or o.get("type")
                (brolls if it["kind"] == "broll" else ons).append(f"{o['id']}: {o.get('type', 'text')} '{label}'")
        zooms = sorted({it["seg"].get("zoom", 1.0) for it in vc.layout(edl, fps)
                        if it["start"] < t1 and it["end"] > t0 and it["seg"].get("zoom", 1.0) != 1.0})
        status, fb = note_status(notes, b["id"])
        card = {"id": b["id"], "title": b.get("title", ""), "plan": b.get("plan", ""), "t0": round(t0, 3),
                "t1": round(t1, 3), "say": say, "captions": caps, "on_screen": ons, "broll": brolls,
                "zoom": zooms, "sfx": [s["name"] for s in sfx if t0 - 0.05 <= s["t"] < t1],
                "status": status, "feedback": fb}
        if thumbs and tdir is not None:
            tdir.mkdir(parents=True, exist_ok=True)
            th = tdir / f"{b['id']}_{t0:.2f}.jpg"
            if not th.exists():
                vc.ff(["-ss", f"{(t0 + t1) / 2:.3f}", "-i", str(ws / meta["file"]), "-frames:v", "1",
                       "-vf", "scale=-2:360", "-q:v", "4", str(th)])
            card["thumb"] = th.relative_to(ws).as_posix()
        out.append(card)
    return {"version": meta["n"] if meta else None, "beats": out}


def print_cards(sb):
    print(f"storyboard (v{sb['version'] or '-'}): {len(sb['beats'])} beats")
    for c in sb["beats"]:
        if c.get("cut"):
            print(f"\n[{c['id']}] {c['title']}  (CUT from this version)  status={c['status']}")
            continue
        print(f"\n[{c['id']}] {vc.fmt_time(c['t0'])}-{vc.fmt_time(c['t1'])}  {c['title']}   status={c['status']}")
        print(f"   says:      {c['say']}")
        if c["plan"]:
            print(f"   plan:      {c['plan']}")
        for k, lbl in (("on_screen", "on screen"), ("broll", "b-roll"), ("sfx", "sfx"), ("zoom", "zoom")):
            if c[k]:
                print(f"   {lbl + ':':10s} {', '.join(map(str, c[k]))}")
        for f in c["feedback"]:
            print(f"   FEEDBACK:  {f}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root")
    ap.add_argument("--project")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("auto"); p.add_argument("--min", type=float, default=2.0)
    p.add_argument("--max", type=float, default=4.0); p.add_argument("--force", action="store_true")
    for name in ("show", "build"):
        p = sub.add_parser(name); p.add_argument("--version")
    p = sub.add_parser("set"); p.add_argument("--id", required=True); p.add_argument("pairs", nargs="+")
    p = sub.add_parser("merge"); p.add_argument("--ids", nargs="+", required=True)
    p = sub.add_parser("split"); p.add_argument("--id", required=True); p.add_argument("--at", required=True)
    a = ap.parse_args()
    ws = vc.find_workspace(a.root)
    proj = vc.resolve_project(ws, a.project)
    edl = vc.load_json(proj / "edit.json")
    st = vc.effective_settings(ws, edl)
    fps = vc.out_fps(ws, edl, st)

    if a.cmd == "auto":
        if edl.get("beats") and not a.force:
            vc.die(f"{len(edl['beats'])} beats exist already (use --force to rebuild them)")
        words = vc.output_words(edl, vc.load_words(proj, ws, edl), fps)
        edl["beats"] = auto_beats(edl, words, fps, a.min, a.max)
        vc.save_json(proj / "edit.json", edl)
        print(f"{len(edl['beats'])} beats written. Now give each a title + plan (storyboard.py set) and run show.")
        return print_cards(cards(ws, proj))
    if a.cmd in ("show", "build"):
        sb = cards(ws, proj, a.version, thumbs=a.cmd == "build")
        if a.cmd == "build":
            out = proj / "storyboard.json"
            vc.save_json(out, sb)
            print(f"saved {out}")
        return print_cards(sb)
    beats = edl.get("beats") or []
    idx = {b["id"]: i for i, b in enumerate(beats)}
    if a.cmd == "set":
        if a.id not in idx:
            vc.die(f"no beat {a.id}")
        for kv in a.pairs:
            k, v = kv.split("=", 1)
            beats[idx[a.id]][k] = v
    elif a.cmd == "merge":
        ids = [i for i in a.ids if i in idx]
        if len(ids) < 2:
            vc.die("give at least two existing beat ids")
        first, last = beats[idx[ids[0]]], beats[idx[ids[-1]]]
        first["b"] = last["b"]
        first["plan"] = " / ".join(x for x in (beats[idx[i]].get("plan") for i in ids) if x)
        edl["beats"] = [b for b in beats if b["id"] not in ids[1:]]
    elif a.cmd == "split":
        if a.id not in idx:
            vc.die(f"no beat {a.id}")
        loc = vc.locate(edl, fps, vc.parse_time(a.at))
        if not loc:
            vc.die("time outside the timeline")
        b = beats[idx[a.id]]
        anc = {"src": loc["seg"]["src"], "at": round(loc["src_time"], 3)}
        used = set(idx)
        k = len(beats) + 1
        while f"b{k}" in used:
            k += 1
        nb = {"id": f"b{k}", "title": "", "plan": "", "a": anc, "b": b["b"]}
        b["b"] = anc
        beats.insert(idx[a.id] + 1, nb)
    vc.save_json(proj / "edit.json", edl)
    print_cards(cards(ws, proj))


if __name__ == "__main__":
    main()
