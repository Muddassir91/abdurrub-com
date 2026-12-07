#!/usr/bin/env python3
"""First-pass rough cut from the transcript: removes pauses, filler words and repeated takes
(keeps the LAST clean take), snaps cut points to real silence, applies the style's zoom pattern.

  python auto_cut.py --project NAME [--dry-run] [--max-gap 0.3] [--no-retakes] [--no-fillers]

Writes edit.json segments (old one backed up to edit.json.bak) and projects/NAME/cut_report.md.
Always read cut_report.md afterwards: it lists every removed take so you can restore a wrong one.
"""
import argparse
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vecommon as vc  # noqa: E402
from transcribe import transcribe_file  # noqa: E402

SIL_RE_S = re.compile(r"silence_start:\s*([\d.]+)")
SIL_RE_E = re.compile(r"silence_end:\s*([\d.]+)")


def silences(src: Path, db: float, cache: Path) -> list:
    data = vc.load_json(cache)
    if data and data.get("db") == db:
        return data["intervals"]
    res = vc.run([vc.ffmpeg_bin(), "-hide_banner", "-nostdin", "-i", str(src), "-vn",
                  "-af", f"silencedetect=noise={db}dB:d=0.12", "-f", "null", "-"], capture=True)
    ivs, cur = [], None
    for line in res.stderr.splitlines():
        m = SIL_RE_S.search(line)
        if m:
            cur = float(m.group(1))
        m = SIL_RE_E.search(line)
        if m and cur is not None:
            ivs.append([cur, float(m.group(1))])
            cur = None
    vc.save_json(cache, {"db": db, "intervals": ivs})
    return ivs


def phrases(words, idxs, gap):
    out, cur = [], []
    for i in idxs:
        if cur and (words[i]["s"] - words[cur[-1]]["e"] > gap or re.search(r"[.!?]$", words[cur[-1]]["w"])):
            out.append(cur)
            cur = []
        cur.append(i)
    if cur:
        out.append(cur)
    return out


def find_retakes(words, kept, cut, report):
    """Return set of word indexes to drop because the line is said again right after."""
    drop = set()
    thr = float(cut.get("retake_similarity", 0.6))
    ph = phrases(words, kept, float(cut.get("phrase_gap", 0.45)))
    norm = [[vc.norm_word(words[i]["w"]) for i in p] for p in ph]
    for i in range(len(ph)):
        a = [x for x in norm[i] if x]
        if not a:
            continue
        for j in range(i + 1, min(i + 3, len(ph))):
            b = [x for x in norm[j] if x]
            if not b:
                continue
            gap = words[ph[j][0]]["s"] - words[ph[i][-1]]["e"]
            if gap > 6.0:
                break
            # Veto: if the earlier phrase says anything the later one doesn't (other than a stumbled
            # half-word), it is a different sentence ("step one..." / "step two..."), not a retake.
            bset = set(b)
            novel = [w for w in a if w not in bset and not any(x.startswith(w) for x in b)]
            # treat a stumbled half-word as the word it was going to be ("sho" -> "show")
            a = [w if w in bset else next((x for x in b if x.startswith(w)), w) for w in a]
            is_retake = False
            if novel:
                is_retake = False
            elif len(a) >= 3:
                r_full = vc.similar(a, b[:len(a) + 2])
                r_pref = vc.similar(a, b[:len(a)])
                is_retake = (r_full >= thr and gap <= 4.0) or r_pref >= 0.8
            elif gap < 2.5 and b[:len(a)] == a and len(b) > len(a):
                is_retake = True  # false start: "So... So today we..."
            if is_retake:
                drop.update(ph[i])
                report.append(("retake", words[ph[i][0]]["s"], words[ph[i][-1]]["e"],
                               " ".join(words[k]["w"] for k in ph[i]),
                               " ".join(words[k]["w"] for k in ph[j])))
                break
    return drop


def build_segments(words, src_dur, sil, cut, report):
    n = len(words)
    drop = set()
    if cut.get("remove_fillers", True):
        for i, w in enumerate(words):
            if vc.norm_word(w["w"]) in vc.FILLERS:
                drop.add(i)
                report.append(("filler", w["s"], w["e"], w["w"], ""))
    kept = [i for i in range(n) if i not in drop]
    if cut.get("remove_retakes", True):
        drop |= find_retakes(words, kept, cut, report)
        kept = [i for i in range(n) if i not in drop]
    if not kept:
        return []

    max_gap, lead, tail = float(cut["max_gap"]), float(cut["lead"]), float(cut["tail"])
    runs, cur = [], [kept[0]]
    for prev, i in zip(kept, kept[1:]):
        if i != prev + 1 or words[i]["s"] - words[prev]["e"] > max_gap:
            runs.append(cur)
            cur = []
        cur.append(i)
    runs.append(cur)

    segs = []
    for r in runs:
        first, last = words[r[0]], words[r[-1]]
        a, b = first["s"] - lead, last["e"] + tail
        for ss, se in sil:  # snap the out point to where the voice really stops
            if last["e"] - 0.25 <= ss <= last["e"] + 0.6:
                b = min(max(ss + tail, last["s"] + 0.1), last["e"] + 0.6)
                break
        for ss, se in sil:  # snap the in point to where the voice really starts
            if first["s"] - 0.6 <= se <= first["s"] + 0.25:
                a = max(min(se - lead, first["e"] - 0.1), first["s"] - 0.6)
        # never bleed into neighbouring (possibly removed) words
        if r[0] > 0:
            a = max(a, words[r[0] - 1]["e"] - 0.02)
        if r[-1] + 1 < n:
            b = min(b, words[r[-1] + 1]["s"] + 0.02)
        a, b = max(0.0, a), min(src_dur, b)
        if segs and a < segs[-1]["out"]:
            a = segs[-1]["out"]
        if b - a < 0.08:
            continue
        segs.append({"in": round(a, 3), "out": round(b, 3), "text": " ".join(words[k]["w"] for k in r)})

    merged = []
    for s in segs:
        if merged and s["in"] - merged[-1]["out"] < 0.04:
            merged[-1]["out"] = s["out"]
            merged[-1]["text"] += " " + s["text"]
        else:
            merged.append(s)
    if not cut.get("trim_ends", True) and merged:
        merged[0]["in"] = 0.0
        merged[-1]["out"] = round(src_dur, 3)
    return merged


def apply_zoom(segments, zoom):
    pat = zoom.get("pattern", "none")
    levels = zoom.get("levels", [1.0, 1.1])
    every = max(1, int(zoom.get("every", 1)))
    for i, s in enumerate(segments):
        z = 1.0
        if pat == "alternate":
            z = levels[(i // every) % len(levels)]
        elif pat == "hook" and i == 0:
            z = levels[-1]
        s["zoom"] = z
        if z != 1.0:
            s["cx"], s["cy"] = zoom.get("cx", 0.5), zoom.get("cy", 0.45)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root")
    ap.add_argument("--project")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--max-gap", type=float)
    ap.add_argument("--no-retakes", action="store_true")
    ap.add_argument("--no-fillers", action="store_true")
    ap.add_argument("--lang", default="auto")
    a = ap.parse_args()

    ws = vc.find_workspace(a.root)
    proj = vc.resolve_project(ws, a.project)
    edl = vc.load_json(proj / "edit.json")
    st = vc.effective_settings(ws, edl)
    cut = dict(st["cut"])
    if a.max_gap is not None:
        cut["max_gap"] = a.max_gap
    if a.no_retakes:
        cut["remove_retakes"] = False
    if a.no_fillers:
        cut["remove_fillers"] = False

    all_segs, report, orig_total = [], [], 0.0
    for key in edl["sources"]:
        sp = vc.src_path(ws, edl, key)
        info = vc.probe(sp)
        orig_total += info["duration"]
        data = transcribe_file(sp, vc.transcript_path(proj, sp), a.lang)
        words = data.get("words", [])
        if not words:
            all_segs.append({"src": key, "in": 0.0, "out": round(info["duration"], 3), "text": "(no speech)"})
            continue
        sil = silences(sp, float(cut.get("silence_db", -35)), proj / "transcripts" / f"{vc.src_key_name(sp)}.silence.json")
        rep = []
        for s in build_segments(words, info["duration"], sil, cut, rep):
            s["src"] = key
            all_segs.append(s)
        report += [(key, *r) for r in rep]

    apply_zoom(all_segs, st.get("zoom", {}))
    segments = []
    for i, s in enumerate(all_segs):
        seg = {"id": f"s{i + 1:03d}", "src": s["src"], "in": s["in"], "out": s["out"], "zoom": s.get("zoom", 1.0)}
        if "cx" in s:
            seg["cx"], seg["cy"] = s["cx"], s["cy"]
        seg["note"] = s["text"][:80]
        segments.append(seg)
    new_total = sum(s["out"] - s["in"] for s in segments)

    lines = [f"# Cut report: {proj.name}", "",
             f"- original: {vc.fmt_time(orig_total)}  ->  cut: {vc.fmt_time(new_total)}  "
             f"({100 * (1 - new_total / max(orig_total, 0.01)):.0f}% removed)",
             f"- segments: {len(segments)}   max_gap={cut['max_gap']}s lead={cut['lead']}s tail={cut['tail']}s", ""]
    retakes = [r for r in report if r[1] == "retake"]
    fillers = [r for r in report if r[1] == "filler"]
    if retakes:
        lines += ["## Removed takes (source times) — check these", ""]
        for key, _, s, e, text, kept in retakes:
            lines.append(f"- [{key} {vc.fmt_time(s)}-{vc.fmt_time(e)}] \"{text}\"\n  kept instead: \"{kept}\"")
        lines.append("")
    if fillers:
        lines += [f"## Fillers removed: {len(fillers)}", ""]
        lines.append(", ".join(f"{text}@{key}{vc.fmt_time(s, 1)}" for key, _, s, e, text, _k in fillers))
        lines.append("")
    lines += ["## Segments (output order)", ""]
    for s in segments:
        lines.append(f"- {s['id']} [{s['src']} {vc.fmt_time(s['in'])}-{vc.fmt_time(s['out'])}] z{s['zoom']}: {s['note']}")
    report_md = "\n".join(lines) + "\n"

    if a.dry_run:
        print(report_md)
        return
    shutil.copy(proj / "edit.json", proj / "edit.json.bak")
    edl["segments"] = segments
    vc.save_json(proj / "edit.json", edl)
    (proj / "cut_report.md").write_text(report_md, encoding="utf-8")
    print(report_md[:4000])
    print(f"edit.json updated ({len(segments)} segments). Report: {proj / 'cut_report.md'}")


if __name__ == "__main__":
    main()
