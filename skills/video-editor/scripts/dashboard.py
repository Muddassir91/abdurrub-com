#!/usr/bin/env python3
"""Local CapCut-style dashboard: player, timeline (filmstrip, cuts, captions, waveform, notes) and a
chat panel that drives Claude Code headlessly (uses the user's own `claude` login).

  python dashboard.py [--root WORKSPACE] [--port 8765] [--no-browser]

Binds to 127.0.0.1 only. Stdlib only.
"""
import argparse
import json
import mimetypes
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vecommon as vc  # noqa: E402

WS: Path = Path(".")
UI = vc.SKILL_DIR / "dashboard" / "index.html"
PROCS: dict = {}
LOCK = threading.Lock()

ALLOWED_TOOLS = ",".join([
    "Bash(python:*)", "Bash(python3:*)", "Bash(py:*)", "Bash(ffmpeg:*)", "Bash(ffprobe:*)", "Bash(yt-dlp:*)",
    "Bash(whisper-cli:*)", "Bash(ls:*)", "Bash(mkdir:*)", "Bash(cp:*)", "Bash(mv:*)", "Bash(cat:*)",
    "Read", "Write", "Edit", "Glob", "Grep", "Skill", "TodoWrite"])


# ----------------------------------------------------------------------------- data

def list_files(d: Path, exts=None):
    if not d.exists():
        return []
    out = []
    for p in sorted(d.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if p.is_file() and (exts is None or p.suffix.lower() in exts):
            out.append({"name": p.name, "path": p.relative_to(WS).as_posix(), "size": p.stat().st_size})
    return out


def workspace_data():
    projects = []
    for p in sorted((WS / "projects").glob("*"), key=lambda p: (p / "edit.json").stat().st_mtime
                    if (p / "edit.json").exists() else 0, reverse=True):
        edl = vc.load_json(p / "edit.json")
        if edl:
            vs = vc.versions(p)
            projects.append({"name": p.name, "format": edl.get("format"), "versions": len(vs),
                             "latest": vs[-1]["n"] if vs else None})
    styles = sorted({p.stem for p in (WS / "styles").glob("*.json")} | {p.stem for p in (WS / "styles").glob("*.md")})
    return {"root": str(WS), "projects": projects,
            "raw": list_files(WS / "raw footage", vc.VIDEO_EXT),
            "references": list_files(WS / "references", vc.VIDEO_EXT),
            "exports": list_files(WS / "export", {".mp4", ".mov"}),
            "styles": styles, "claude": bool(shutil.which("claude") or vc.load_config().get("claude"))}


def project_data(name: str, v: str | None):
    proj = WS / "projects" / name
    edl_cur = vc.load_json(proj / "edit.json")
    if not edl_cur:
        return {"error": "no such project"}
    vs = vc.versions(proj)
    sel = None
    if vs:
        n = int(v) if v and v.isdigit() else vs[-1]["n"]
        sel = next((x for x in vs if x["n"] == n), vs[-1])
    edl = vc.version_edl(proj, sel["n"]) if sel else edl_cur
    st = vc.effective_settings(WS, edl)
    fps = vc.out_fps(WS, edl, st)
    words = vc.output_words(edl, vc.load_words(proj, WS, edl), fps)
    lay = []
    for it in vc.layout(edl, fps):
        s = it["seg"]
        lay.append({"id": s["id"], "src": s["src"], "in": s["in"], "out": s["out"], "start": it["start"],
                    "end": it["end"], "zoom": s.get("zoom", 1.0),
                    "text": " ".join(w["w"] for w in words if w["seg"] == s["id"])})
    chunks = vc.caption_chunks(words, st.get("captions", {}))
    report = proj / "cut_report.md"
    return {
        "name": name, "format": edl_cur.get("format"), "style": edl_cur.get("style"),
        "sources": edl_cur.get("sources"), "versions": vs, "version": sel,
        "fps": fps, "width": st["output"]["width"], "height": st["output"]["height"],
        "layout": lay, "duration": lay[-1]["end"] if lay else 0,
        "captions": [{"s": c["s"], "e": c["e"], "text": c["text"]} for c in chunks],
        "captions_burned": bool(sel and sel.get("captions_burned")),
        "notes": vc.load_json(proj / "notes.json", []),
        "dirty": bool(sel) and edl_cur != vc.version_edl(proj, vs[-1]["n"]),
        "cut_report": report.read_text(encoding="utf-8") if report.exists() else "",
        "chat": vc.load_json(proj / "dashboard_chat.json", []),
        "busy": name in PROCS,
    }


def stamp(name: str | None):
    parts = []
    for p in [WS / "raw footage", WS / "export", WS / "references", WS / "projects"]:
        if p.exists():
            parts.append(p.stat().st_mtime_ns)
    if name:
        proj = WS / "projects" / name
        for f in ["edit.json", "notes.json", "cut_report.md", "versions"]:
            if (proj / f).exists():
                parts.append((proj / f).stat().st_mtime_ns)
    return str(hash(tuple(parts)))


def save_chat(name, entry):
    if not name:
        return
    p = WS / "projects" / name / "dashboard_chat.json"
    if not p.parent.exists():
        return
    hist = vc.load_json(p, [])
    hist.append(entry)
    vc.save_json(p, hist[-200:])


# ----------------------------------------------------------------------------- claude bridge

def build_prompt(body: dict) -> str:
    name = body.get("project")
    lines = ["[Sent from the video-editor dashboard. The user is watching the dashboard; keep replies short "
             "and concrete, they see your tool calls live.]",
             f"Use the video-editor skill. Its scripts are in: {vc.SKILL_DIR / 'scripts'}",
             f"Workspace root (current directory): {WS}"]
    if name and (WS / "projects" / name / "edit.json").exists():
        proj = WS / "projects" / name
        vs = vc.versions(proj)
        edl = vc.load_json(proj / "edit.json")
        lines.append(f"Active project: {name} (format {edl.get('format')}, style {edl.get('style')}, "
                     f"latest version v{vs[-1]['n'] if vs else '-'}).")
        if body.get("version"):
            lines.append(f"The user is viewing v{body['version']} with the playhead at "
                         f"{vc.fmt_time(float(body.get('t') or 0))}. Timestamps they give refer to v{body['version']}.")
    else:
        lines.append("No project selected yet. Raw footage: " +
                     ", ".join(f["name"] for f in list_files(WS / "raw footage", vc.VIDEO_EXT)[:10]))
    notes = body.get("notes") or []
    if notes:
        lines.append("Timestamped notes to apply (each refers to the version shown):")
        for n in sorted(notes, key=lambda n: -float(n["t"])):
            lines.append(f"- v{n.get('version')} {vc.fmt_time(float(n['t']))}: {n['text']}")
    lines.append("When you change the edit, finish by rendering a new version with render.py --note \"...\".")
    lines.append("")
    lines.append("User: " + body.get("message", ""))
    return "\n".join(lines)


def summarize_tool(name, inp):
    if not isinstance(inp, dict):
        return ""
    for k in ("command", "file_path", "pattern", "skill", "description"):
        if inp.get(k):
            return str(inp[k])[:300]
    return json.dumps(inp)[:200]


def stream_claude(handler, body):
    name = body.get("project") or ""
    claude = vc.load_config().get("claude") or shutil.which("claude")
    if not claude:
        handler.sse({"kind": "error", "text": "claude CLI not found. Install Claude Code and run setup_check.py."})
        return
    if name in PROCS:
        handler.sse({"kind": "error", "text": "Claude is already working on this project. Press Stop first."})
        return
    state_p = WS / "projects" / name / "dashboard.json" if name else WS / ".dashboard.json"
    state = vc.load_json(state_p, {}) or {}
    cmd = [claude, "-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
           "--permission-mode", "acceptEdits", "--add-dir", str(vc.SKILL_DIR), "--allowedTools", ALLOWED_TOOLS]
    if state.get("session_id") and not body.get("new_session"):
        cmd += ["--resume", state["session_id"]]
    prompt = build_prompt(body)
    save_chat(name, {"role": "user", "text": body.get("message", ""), "notes": body.get("notes") or [],
                     "time": time.strftime("%H:%M")})
    try:
        proc = subprocess.Popen(cmd, cwd=str(WS), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        handler.sse({"kind": "error", "text": f"could not start claude: {e}"})
        return
    PROCS[name] = proc
    proc.stdin.write(prompt)
    proc.stdin.close()
    full_text, tools, got_delta = [], [], False
    try:
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            t = ev.get("type")
            if t == "system" and ev.get("subtype") == "init" and ev.get("session_id"):
                state["session_id"] = ev["session_id"]
                vc.save_json(state_p, state)
            elif t == "stream_event":
                e = ev.get("event", {})
                if e.get("type") == "message_start":
                    got_delta = False
                elif e.get("type") == "content_block_delta" and e.get("delta", {}).get("type") == "text_delta":
                    got_delta = True
                    full_text.append(e["delta"]["text"])
                    handler.sse({"kind": "delta", "text": e["delta"]["text"]})
            elif t == "assistant":
                for blk in ev.get("message", {}).get("content", []):
                    if blk.get("type") == "tool_use":
                        s = summarize_tool(blk.get("name"), blk.get("input"))
                        tools.append({"name": blk.get("name"), "summary": s})
                        handler.sse({"kind": "tool", "name": blk.get("name"), "summary": s})
                    elif blk.get("type") == "text" and not got_delta:
                        full_text.append(blk["text"])
                        handler.sse({"kind": "delta", "text": blk["text"]})
                full_text.append("\n\n")
                handler.sse({"kind": "delta", "text": "\n\n"})
            elif t == "user":
                for blk in ev.get("message", {}).get("content", []) or []:
                    if isinstance(blk, dict) and blk.get("type") == "tool_result":
                        c = blk.get("content")
                        if isinstance(c, list):
                            c = " ".join(x.get("text", "") for x in c if isinstance(x, dict))
                        handler.sse({"kind": "tool_result", "text": str(c or "")[-600:],
                                     "error": bool(blk.get("is_error"))})
            elif t == "result":
                if ev.get("session_id"):
                    state["session_id"] = ev["session_id"]
                    vc.save_json(state_p, state)
                handler.sse({"kind": "done", "error": bool(ev.get("is_error")),
                             "cost": ev.get("total_cost_usd"), "seconds": round((ev.get("duration_ms") or 0) / 1000)})
        proc.wait()
        err = proc.stderr.read()
        if proc.returncode not in (0, None) and err:
            if "No conversation found" in err:
                state.pop("session_id", None)
                vc.save_json(state_p, state)
            handler.sse({"kind": "error", "text": err[-1500:]})
    except (BrokenPipeError, ConnectionResetError):
        pass
    finally:
        PROCS.pop(name, None)
        if proc.poll() is None:
            proc.terminate()
        save_chat(name, {"role": "assistant", "text": "".join(full_text).strip(), "tools": tools,
                         "time": time.strftime("%H:%M")})


def stream_render(handler, body):
    name = body.get("project")
    if not name:
        handler.sse({"kind": "error", "text": "no project"})
        return
    cmd = [sys.executable, str(vc.SKILL_DIR / "scripts" / "render.py"), "--root", str(WS), "--project", name]
    if body.get("draft"):
        cmd.append("--draft")
    if body.get("note"):
        cmd += ["--note", body["note"]]
    proc = subprocess.Popen(cmd, cwd=str(WS), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace")
    PROCS[name] = proc
    try:
        for line in proc.stdout:
            handler.sse({"kind": "log", "text": line.rstrip()})
        proc.wait()
        handler.sse({"kind": "done", "error": proc.returncode != 0})
    except (BrokenPipeError, ConnectionResetError):
        pass
    finally:
        PROCS.pop(name, None)


# ----------------------------------------------------------------------------- http

class Handler(BaseHTTPRequestHandler):
    server_version = "VideoEditor/1.0"

    def log_message(self, fmt, *args):
        pass

    def send_json(self, data, code=200):
        raw = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def sse_start(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

    def sse(self, obj):
        self.wfile.write(("data: " + json.dumps(obj) + "\n\n").encode("utf-8"))
        self.wfile.flush()

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path in ("/", "/index.html"):
                return self.serve_file(UI, allow_any=True)
            if u.path == "/api/workspace":
                return self.send_json(workspace_data())
            if u.path == "/api/project":
                return self.send_json(project_data(q.get("name", ""), q.get("v")))
            if u.path == "/api/poll":
                return self.send_json({"stamp": stamp(q.get("name")), "busy": q.get("name") in PROCS})
            if u.path.startswith("/media/"):
                return self.serve_file(WS / unquote(u.path[len("/media/"):]))
            self.send_error(404)
        except SystemExit as e:
            self.send_json({"error": f"failed ({e})"}, 500)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        u = urlparse(self.path)
        try:
            b = self.body()
            if u.path == "/api/chat":
                self.sse_start()
                return stream_claude(self, b)
            if u.path == "/api/render":
                self.sse_start()
                return stream_render(self, b)
            if u.path == "/api/stop":
                p = PROCS.get(b.get("project") or "")
                if p:
                    p.terminate()
                return self.send_json({"ok": True})
            if u.path == "/api/notes":
                return self.send_json(self.notes(b))
            self.send_error(404)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def notes(self, b):
        proj = WS / "projects" / b.get("project", "")
        if not proj.exists():
            return {"error": "no project"}
        with LOCK:
            notes = vc.load_json(proj / "notes.json", [])
            op = b.get("op", "add")
            if op == "add":
                notes.append({"id": uuid.uuid4().hex[:8], "version": b.get("version"), "t": float(b["t"]),
                              "text": b["text"].strip(), "status": "open", "created": time.strftime("%Y-%m-%d %H:%M")})
            elif op == "update":
                for n in notes:
                    if n["id"] in (b.get("ids") or [b.get("id")]):
                        n.update({k: v for k, v in b.items() if k in ("status", "text")})
            elif op == "delete":
                notes = [n for n in notes if n["id"] != b.get("id")]
            vc.save_json(proj / "notes.json", notes)
        return {"notes": notes}

    def serve_file(self, path: Path, allow_any=False):
        path = Path(path).resolve()
        if not allow_any and WS.resolve() not in path.parents:
            return self.send_error(403)
        if not path.is_file():
            return self.send_error(404)
        size = path.stat().st_size
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if path.suffix.lower() == ".srt":
            ctype = "text/plain; charset=utf-8"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        if rng and rng.startswith("bytes="):
            a, _, b = rng[6:].split(",")[0].partition("-")
            if a:
                start = int(a)
                end = int(b) if b else size - 1
            else:
                start = max(0, size - int(b))
            end = min(end, size - 1)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(256 * 1024, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)


def main():
    global WS
    ap = argparse.ArgumentParser()
    ap.add_argument("--root")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    WS = vc.find_workspace(a.root)
    if not (WS / vc.WORKSPACE_MARKER).exists():
        vc.init_workspace(WS)
    port = a.port
    for p in range(port, port + 20):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", p), Handler)
            port = p
            break
        except OSError:
            continue
    else:
        vc.die("no free port")
    srv.daemon_threads = True
    url = f"http://127.0.0.1:{port}/"
    print(f"Video Editor dashboard: {url}\nworkspace: {WS}\n(Ctrl+C to stop)", flush=True)
    if not a.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for p in list(PROCS.values()):
            p.terminate()


if __name__ == "__main__":
    main()
