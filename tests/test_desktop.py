"""Desktop + repo checks D1-D8, R1, R2 for ascii_eyes.py.

Run after making the fixtures:
    python tests/make_test_clip.py
    python tests/test_desktop.py            # all checks
    python tests/test_desktop.py D2 D5      # some checks

Writes screenshots and tests/out/desktop_report.json. Needs ffprobe (comes with ffmpeg) and psutil.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEDIA = os.path.join(ROOT, "tests", "media")
OUT = os.path.join(ROOT, "tests", "out")
APP = os.path.join(ROOT, "ascii_eyes.py")
PY = sys.executable
CLIP = os.path.join(MEDIA, "clip_h264.mp4")
STILL = os.path.join(MEDIA, "still.png")
LONG = os.path.join(MEDIA, "long_1080p_60s.mp4")
BG = (16, 8, 6)  # BGR
results = []


def check(cid, name, ok, evidence):
    results.append({"id": cid, "check": name, "pass": bool(ok), "evidence": evidence})
    print(f"[{'PASS' if ok else 'FAIL'}] {cid} {name}\n       {evidence}", flush=True)


def run(args, **kw):
    t = time.time()
    p = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    return p, time.time() - t


def probe(path):
    """Codec, size and real duration (decodes every frame, so it is the true length)."""
    p, _ = run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                "stream=codec_name,codec_tag_string,width,height,nb_read_frames,avg_frame_rate:format=duration",
                "-of", "json", path])
    j = json.loads(p.stdout)
    s = j["streams"][0]
    num, den = (int(x) for x in s["avg_frame_rate"].split("/"))
    fps = num / den if den else 0
    frames = int(s["nb_read_frames"])
    return {"codec": s["codec_name"], "tag": s.get("codec_tag_string"), "w": s["width"], "h": s["height"],
            "frames": frames, "fps": round(fps, 3), "seconds": round(frames / fps, 3) if fps else None,
            "container_seconds": float(j["format"]["duration"])}


def frame_at(path, t, png):
    run(["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-i", path, "-frames:v", "1", png])
    return png


def ink_box(png):
    """Fraction of width/height covered by non-background pixels."""
    import cv2
    import numpy as np
    img = cv2.imread(png)
    diff = np.abs(img.astype(int) - np.array(BG)).max(axis=2) > 30
    ys, xs = np.nonzero(diff)
    h, w = diff.shape
    return (xs.max() - xs.min() + 1) / w, (ys.max() - ys.min() + 1) / h


def clip_secs():
    import cv2
    cap = cv2.VideoCapture(CLIP)
    n, fps = cap.get(cv2.CAP_PROP_FRAME_COUNT), cap.get(cv2.CAP_PROP_FPS)
    cap.release()
    return n / fps


# ------------------------------------------------------------------ checks
def d1():
    p, _ = run([PY, "-m", "pyflakes", APP])
    out = (p.stdout + p.stderr).strip()
    check("D1", "pyflakes ascii_eyes.py is clean", p.returncode == 0 and not out,
          f"exit {p.returncode}, output: {out or '(none)'}")


def export(args, name):
    out = os.path.join(OUT, name)
    if os.path.exists(out):
        os.remove(out)
    p, secs = run([PY, APP] + args + ["--export", out])
    return out, p, secs


def d2():
    out, p, secs = export([CLIP, "--size", "1280x720", "--loops", "2"], "d2_video_1280x720.mp4")
    if p.returncode != 0:
        return check("D2", "export video", False, p.stderr[-500:])
    info = probe(out)
    want = 3.5 + 2 * clip_secs()
    ok = abs(info["seconds"] - want) <= 0.6 and info["w"] == 1280 and info["h"] == 720
    for t in (1.0, 2.5, 6.0):
        frame_at(out, t, os.path.join(OUT, f"d2_frame_{t:.1f}s.png"))
    check("D2", "export --size 1280x720 --loops 2", ok,
          f"{info['seconds']} s (want ~{want:.1f} = 3.5 draw-in + 2 x {clip_secs():.1f} s; the first loop starts after the "
          f"0.5 s fade-in), {info['frames']} frames, {info['w']}x{info['h']}, codec {info['codec']}/{info['tag']}, "
          f"made in {secs:.1f} s. App said: {p.stdout.strip().splitlines()[-1]}")


def d3():
    out, p, secs = export([STILL, "--size", "1080x1080"], "d3_photo_1080x1080.mp4")
    if p.returncode != 0:
        return check("D3", "export photo", False, p.stderr[-500:])
    info = probe(out)
    ok = abs(info["seconds"] - 6.5) <= 0.15 and info["w"] == 1080 and info["h"] == 1080
    frame_at(out, 5.0, os.path.join(OUT, "d3_frame_5.0s.png"))
    check("D3", "export photo --size 1080x1080", ok,
          f"{info['seconds']} s (want ~6.5 = 3.5 + 3), {info['w']}x{info['h']}, codec {info['codec']}, made in {secs:.1f} s")


def d4():
    out, p, secs = export([CLIP, "--size", "1080x1920", "--fill"], "d4_reel_1080x1920_fill.mp4")
    if p.returncode != 0:
        return check("D4", "reel export", False, p.stderr[-500:])
    info = probe(out)
    png = frame_at(out, 5.0, os.path.join(OUT, "d4_reel_frame_5.0s.png"))
    fw, fh = ink_box(png)
    ok = info["w"] == 1080 and info["h"] == 1920 and fw >= 0.9 and fh >= 0.9
    check("D4", "reel export --size 1080x1920 --fill fills the frame", ok,
          f"{info['w']}x{info['h']}, art covers {fw:.0%} of the width and {fh:.0%} of the height "
          f"(screenshot {os.path.basename(png)}), {info['seconds']} s, codec {info['codec']}")


def measure_export(args, out):
    """Run one export and watch the memory of every process in its tree (on Windows a venv's python.exe
    is a small launcher that runs the real interpreter as a CHILD process)."""
    import psutil
    if os.path.exists(out):
        os.remove(out)
    t0 = time.time()
    proc = subprocess.Popen([PY, APP] + args + ["--export", out], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace")
    ps = psutil.Process(proc.pid)
    ram, commit, seen = {}, {}, {}
    while proc.poll() is None:
        try:
            tree = [ps] + ps.children(recursive=True)
        except psutil.Error:
            tree = []
        for q in tree:
            try:
                mi = q.memory_info()
                seen[q.pid] = q.name()
                # RAM in use = working set (Windows also keeps its own peak), commit = private bytes
                ram[q.pid] = max(ram.get(q.pid, 0), mi.rss, getattr(mi, "peak_wset", 0) or 0)
                commit[q.pid] = max(commit.get(q.pid, 0), getattr(mi, "private", 0) or getattr(mi, "vms", 0))
            except psutil.Error:
                pass
        time.sleep(0.05)
    stdout, stderr = proc.communicate()
    secs = time.time() - t0
    worker = max(seen, key=lambda pid: ram[pid]) if seen else None
    info = probe(out) if proc.returncode == 0 else {}
    last = stdout.strip().splitlines()[-1] if stdout.strip() else stderr[-300:]
    return {"rc": proc.returncode, "ram": ram.get(worker, 0) / 2 ** 20, "commit": commit.get(worker, 0) / 2 ** 20,
            "tree": ", ".join(f"pid {pid} {seen[pid]} {ram[pid] / 2 ** 20:.0f} MB" for pid in seen),
            "secs": secs, "info": info, "last": last}


def d5():
    ev, ok = [], True
    for label, args, out in (("landscape 1920x1080", [LONG, "--size", "1920x1080"], "d5_long_1080p.mp4"),
                             ("reel 1080x1920 --fill", [LONG, "--size", "1080x1920", "--fill"], "d5_long_reel.mp4")):
        m = measure_export(args, os.path.join(OUT, out))
        good = m["rc"] == 0 and 20 < m["ram"] < 300
        ok &= good
        ev.append(f"{label}: peak RAM in use {m['ram']:.0f} MB (committed {m['commit']:.0f} MB); "
                  f"{m['info'].get('seconds')} s of video in {m['secs']:.0f} s; process tree: {m['tree']}. {m['last']}")
    check("D5", "60 s 1080p export: peak memory < 300 MB", ok, " ;; ".join(ev))


def drive(scenario):
    """Runs inside a child process: drives the real app under the dummy video driver."""
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["SDL_AUDIODRIVER"] = "dummy"
    sys.path.insert(0, ROOT)
    import ascii_eyes
    import pygame
    t0 = time.time()
    shots = {}
    real_flip = pygame.display.flip

    def flip():
        real_flip()
        el = time.time() - t0
        for name, t in list(shots.items()):
            if el >= t:
                surf = pygame.display.get_surface()
                pygame.image.save(surf, os.path.join(OUT, name))
                print(f"SHOT {name} {surf.get_size()} at {el:.1f}s", flush=True)
                del shots[name]
    pygame.display.flip = flip

    def post_at(t, ev):
        threading.Timer(t, lambda: pygame.event.post(ev)).start()

    if scenario == "windowed":
        args = [CLIP, "--windowed"]
        shots.update({"d6_windowed_drawin.png": 2.2, "d6_windowed_playing.png": 5.5})
        post_at(6.5, pygame.event.Event(pygame.QUIT))
    elif scenario == "fullscreen":
        args = [CLIP]
        shots.update({"d6_fullscreen_playing.png": 5.5})
        post_at(6.5, pygame.event.Event(pygame.QUIT))
    elif scenario == "drop":
        args = []
        shots.update({"d7_drop_window.png": 0.6, "d7_after_photo.png": 5.6, "d7_after_video.png": 11.5})
        post_at(1.0, pygame.event.Event(pygame.DROPFILE, file=STILL))
        post_at(6.0, pygame.event.Event(pygame.DROPFILE, file=CLIP))
        post_at(12.0, pygame.event.Event(pygame.QUIT))
    elif scenario == "keys":
        args = [CLIP, "--windowed"]
        for t, key in ((5.0, pygame.K_c), (5.6, pygame.K_SPACE), (6.2, pygame.K_SPACE), (6.8, pygame.K_r)):
            post_at(t, pygame.event.Event(pygame.KEYDOWN, key=key, mod=0, unicode="", scancode=0))
        shots.update({"d6_keys_mono.png": 5.4, "d6_keys_replay_drawin.png": 8.0})
        post_at(9.0, pygame.event.Event(pygame.KEYDOWN, key=pygame.K_q, mod=0, unicode="q", scancode=0))
    elif scenario == "music":
        args = [STILL, "--windowed", "--music", make_tone()]
        shots.update({"x2_music_photo.png": 4.5})
        post_at(5.0, pygame.event.Event(pygame.QUIT))
        real_play = pygame.mixer.music.play

        def play(*a, **k):
            r = real_play(*a, **k)
            print(f"MUSIC play{a} ok, busy={pygame.mixer.music.get_busy()}, mixer={pygame.mixer.get_init()}", flush=True)
            return r
        pygame.mixer.music.play = play
    rc = ascii_eyes.main(args)
    print(f"RC {rc} after {time.time() - t0:.1f}s", flush=True)
    sys.exit(rc)


def make_tone():
    """A 2-second sine tone made at test time (no song is ever stored)."""
    import wave
    import numpy as np
    path = os.path.join(OUT, "tone.wav")
    t = np.arange(int(2 * 22050)) / 22050
    data = (np.sin(2 * np.pi * 440 * t) * 8000).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(data.tobytes())
    return path


def x2():
    ev, ok = [], True
    bad = os.path.join(OUT, "broken.mp4")
    with open(bad, "wb") as fh:
        fh.write(b"this is not a video" * 100)
    for label, args, want_rc, want_text in (
            ("corrupt video", [bad], 1, "Can't open that video"),
            ("camera that doesn't exist", ["--webcam", "--camera", "9"], 1, "Can't open camera 9"),
            ("export from webcam", ["--webcam", "--camera", "9", "--export", os.path.join(OUT, "x.mp4")], 1, "Can't open camera"),
            ("export without a file", ["--export", os.path.join(OUT, "x.mp4")], 2, "Export needs a video or photo"),
            ("bad --size", [CLIP, "--size", "big"], 2, "WIDTHxHEIGHT"),
            ("missing music file", [STILL, "--export", os.path.join(OUT, "x2_music.mp4"), "--size", "640x360",
                                    "--music", "nope.mp3"], 0, "Can't find the music file")):
        p, _ = run([PY, APP] + args, timeout=120)
        msg = (p.stdout + p.stderr).strip().replace("\n", " ")
        good = p.returncode == want_rc and want_text in msg and "Traceback" not in msg
        ok &= good
        ev.append(f"{label}: exit {p.returncode} (want {want_rc}), \"{msg[-160:]}\"")
    p, _ = drive_child("music")
    lines = [ln for ln in p.stdout.splitlines() if ln.startswith(("SHOT", "RC", "Playing", "MUSIC"))]
    good = p.returncode == 0 and "Traceback" not in p.stderr and "couldn't play" not in p.stderr and "MUSIC play" in p.stdout
    ok &= good
    ev.append(f"--music with a generated tone (dummy audio): exit {p.returncode}, {' | '.join(lines)}, stderr: {p.stderr.strip()[-200:] or 'none'}")
    p, _ = run([PY, "-c", "import tkinter; print('tkinter', tkinter.TkVersion)"])
    good = p.returncode == 0
    ok &= good
    ev.append(f"tkinter for the O file dialog: {p.stdout.strip() or p.stderr.strip()[-120:]} (the dialog itself needs a human click)")
    check("X2", "extra: bad files, bad camera, bad options, --music, tkinter", ok, "; ".join(ev))


def drive_child(scenario):
    p, secs = run([PY, os.path.abspath(__file__), "--drive", scenario], timeout=120)
    return p, secs


def d6():
    ev = []
    ok_all = True
    for sc in ("windowed", "fullscreen", "keys"):
        p, secs = drive_child(sc)
        ok = p.returncode == 0 and "Traceback" not in p.stderr and "SHOT" in p.stdout
        ok_all &= ok
        lines = [ln for ln in p.stdout.splitlines() if ln.startswith(("SHOT", "RC", "Playing"))]
        ev.append(f"{sc}: exit {p.returncode}, {' | '.join(lines)}" + (f" STDERR: {p.stderr[-400:]}" if not ok else ""))
    check("D6", "windowed, fullscreen and keys run under SDL_VIDEODRIVER=dummy", ok_all, " ;; ".join(ev))


def d7():
    p, secs = drive_child("drop")
    out = p.stdout
    ok = (p.returncode == 0 and "Traceback" not in p.stderr and "Playing: still.png" in out
          and "Playing: clip_h264.mp4" in out and out.index("Playing: still.png") < out.index("Playing: clip_h264.mp4"))
    lines = [ln for ln in out.splitlines() if ln.startswith(("SHOT", "RC", "Playing"))]
    check("D7", "simulated DROPFILE: photo, then video, then quit", ok,
          " | ".join(lines) + (f" STDERR: {p.stderr[-400:]}" if not ok else ""))


def d8():
    p, _ = run([PY, APP, "no_such_clip.mp4"])
    msg = (p.stdout + p.stderr).strip()
    check("D8", "missing file -> clear message, exit code 1", p.returncode == 1 and "Can't find that file" in msg,
          f"exit {p.returncode}, message: {msg}")


def r1():
    """No media can be staged. Uses a fresh copy: git init && git add . (as the prompt says)."""
    tmp = tempfile.mkdtemp(prefix="ascii_eyes_r1_")
    try:
        for name in os.listdir(ROOT):
            if name in (".git", ".venv", "tests", "__pycache__"):
                continue
            src = os.path.join(ROOT, name)
            (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, os.path.join(tmp, name))
        os.makedirs(os.path.join(tmp, "tests", "media"))
        os.makedirs(os.path.join(tmp, "tests", "out"))
        for f in ("make_test_clip.py", "test_web.py", "test_desktop.py", "requirements-test.txt"):
            if os.path.exists(os.path.join(ROOT, "tests", f)):
                shutil.copy2(os.path.join(ROOT, "tests", f), os.path.join(tmp, "tests", f))
        shutil.copy2(CLIP, os.path.join(tmp, "her_eyes.mp4"))  # the reel's file name
        bait = ["IMG_0001.MOV", "IMG_0002.HEIC", "photo.JPG", "pic.png", "clip.webm", "song.mp3", "Dilruba.m4a",
                "tests/media/x.mp4", "tests/out/shot.png", "anim.gif", ".env", "out.zip"]
        for b in bait:
            with open(os.path.join(tmp, b), "wb") as fh:
                fh.write(b"not really media")
        os.makedirs(os.path.join(tmp, ".venv"))
        with open(os.path.join(tmp, ".venv", "pyvenv.cfg"), "w") as fh:
            fh.write("home = x\n")
        os.makedirs(os.path.join(tmp, "__pycache__"))
        with open(os.path.join(tmp, "__pycache__", "a.pyc"), "wb") as fh:
            fh.write(b"x")
        g = ["git", "-C", tmp, "-c", "core.autocrlf=false"]
        run(g + ["init", "-q"])
        p, _ = run(g + ["add", "."])
        staged = run(g + ["diff", "--cached", "--name-only"])[0].stdout.split()
        bad = [s for s in staged if re.search(r"\.(mp4|mov|m4v|webm|mkv|avi|jpe?g|png|heic|webp|gif|mp3|m4a|wav|zip)$", s, re.I)
               or s.startswith((".venv", "__pycache__", "tests/media", "tests/out")) or s == ".env"]
        ok = p.returncode == 0 and not bad and "her_eyes.mp4" not in staged
        check("R1", "media in the folder is not staged by git add .", ok,
              f"git init && git add . in a fresh copy with her_eyes.mp4 + {len(bait)} bait files. "
              f"Staged ({len(staged)}): {', '.join(staged)}. Media/venv staged: {bad or 'none'}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def r2():
    sys.path.insert(0, ROOT)
    import ascii_eyes
    readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
    parser = ascii_eyes.build_parser()
    code_flags = {s for a in parser._actions for s in a.option_strings if s.startswith("--")} - {"--help"}
    readme_flags = set(re.findall(r"(?<![\w-])--[a-z][a-z-]*", readme))
    tool_flags = {"--upgrade", "--version", "--dry-run", "--porcelain", "--global", "--cached", "--name-only"}
    missing_in_code = sorted(readme_flags - code_flags - tool_flags)
    missing_in_readme = sorted(code_flags - readme_flags)
    src = open(APP, encoding="utf-8").read()
    html = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    desk_keys = {"Esc": "K_ESCAPE", "Q": "K_q", "Space": "K_SPACE", "C": "K_c", "R": "K_r", "O": "K_o"}
    web_keys = {"Space": '" "', "R": '"r"', "C": '"c"', "F": '"f"', "O": '"o"', "H": '"h"'}
    bad_keys = [k for k, s in desk_keys.items() if s not in src] + [k for k, s in web_keys.items() if s not in html]
    files = re.findall(r"(?<![\w/.-])((?:tests/)?[\w-]+\.(?:py|txt|html|md))(?![\w.])", readme)
    files += [f for f in (".nojekyll", ".gitignore", "LICENSE") if f in readme]
    missing_files = sorted({f for f in files if not os.path.exists(os.path.join(ROOT, f))})
    web_words = ["Choose video or photo", "Use camera", "Detail", "Gamma", "Saturation", "Contrast", "Draw-in speed",
                 "Fit screen", "Reel 9:16", "Fill frame", "Save picture", "Reset settings", "Record", "Replay"]
    missing_ui = [w for w in web_words if w in readme and w not in html]
    ok = not (missing_in_code or missing_in_readme or bad_keys or missing_files or missing_ui)
    check("R2", "every flag, key, file and button in the README exists", ok,
          f"code flags {sorted(code_flags)}; README flags not in code: {missing_in_code or 'none'}; "
          f"code flags not in README: {missing_in_readme or 'none'}; keys missing: {bad_keys or 'none'}; "
          f"files named in README that don't exist: {missing_files or 'none'} (checked {len(set(files))}); "
          f"UI words missing from page: {missing_ui or 'none'}")


CHECKS = {"D1": d1, "D2": d2, "D3": d3, "D4": d4, "D5": d5, "D6": d6, "D7": d7, "D8": d8, "R1": r1, "R2": r2, "X2": x2}


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--drive":
        return drive(sys.argv[2])
    os.makedirs(OUT, exist_ok=True)
    for f in (CLIP, STILL, LONG):
        if not os.path.exists(f):
            sys.exit("Fixtures missing. Run: python tests/make_test_clip.py")
    want = [a.upper() for a in sys.argv[1:]] or list(CHECKS)
    for cid in want:
        try:
            CHECKS[cid]()
        except Exception as e:  # a crash is a failed check, never a silent pass
            check(cid, "crashed", False, repr(e))
    path = os.path.join(OUT, "desktop_report.json")
    old = []
    if os.path.exists(path) and sys.argv[1:]:
        old = [r for r in json.load(open(path)) if r["id"] not in want]
    json.dump(sorted(old + results, key=lambda r: r["id"]), open(path, "w"), indent=2)
    failed = [r["id"] for r in results if not r["pass"]]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed" + (f"; FAILED: {failed}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
