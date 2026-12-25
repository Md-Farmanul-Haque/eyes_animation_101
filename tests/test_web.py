"""Web checks W1-W8 (+ extra error paths) for index.html, using Playwright + headless Edge/Chrome.

Run after making the fixtures:
    python tests/make_test_clip.py
    python tests/test_web.py

Uses the Edge or Chrome already installed (their builds can play H.264; Playwright's own Chromium can't).
Writes screenshots and tests/out/web_report.json.
"""
import base64
import functools
import http.server
import json
import os
import subprocess
import sys
import threading
import time

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEDIA = os.path.join(ROOT, "tests", "media")
OUT = os.path.join(ROOT, "tests", "out")
H264 = os.path.join(MEDIA, "clip_h264.mp4")
MP4V = os.path.join(MEDIA, "clip_mp4v.mp4")
WEBM = os.path.join(MEDIA, "clip_vp9.webm")
PNG = os.path.join(MEDIA, "still.png")
BG = (6, 8, 16)
results = []
server_log = []


def check(cid, name, ok, evidence):
    results.append({"id": cid, "check": name, "pass": bool(ok), "evidence": evidence})
    print(f"[{'PASS' if ok else 'FAIL'}] {cid} {name}\n       {evidence}", flush=True)


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        server_log.append(self.path)


def serve():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=ROOT))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/"


def launch(p):
    args = ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"]
    for ch in ("msedge", "chrome"):
        try:
            b = p.chromium.launch(channel=ch, headless=True, args=args)
            return b, f"{ch} {b.version}"
        except Exception:
            continue
    b = p.chromium.launch(headless=True, args=args)
    return b, f"playwright-chromium {b.version} (no H.264!)"


class Page:
    """A page with console-error, page-error and request logging."""

    def __init__(self, browser, url, width=1280, height=720, scale=1, mobile=False, init=None):
        self.ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=scale,
                                       is_mobile=mobile, has_touch=mobile, accept_downloads=True)
        if init:
            self.ctx.add_init_script(init)
        self.page = self.ctx.new_page()
        self.errors, self.requests = [], []
        self.page.on("console", lambda m: m.type == "error" and self.errors.append(m.text))
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.on("request", lambda r: self.requests.append(r.url))
        self.page.goto(url)
        self.page.wait_for_function("() => !!window.__ascii")

    def info(self):
        return self.page.evaluate("() => window.__ascii.info()")

    def upload(self, path):
        self.page.set_input_files("#file", path)

    def bar(self, sel):
        """Click a control-bar button like a person: move the mouse first, so the bar comes back
        (it hides itself after 3 s without movement)."""
        self.page.mouse.move(400, 300)
        self.page.mouse.move(420, 320)
        self.page.wait_for_timeout(80)
        self.page.click(sel)

    def wait_phase(self, phases, timeout=25000):
        self.page.wait_for_function("(ph) => ph.includes(window.__ascii.info().phase)", arg=list(phases), timeout=timeout)

    def fingerprint(self):
        return self.page.evaluate("""() => { const c = document.getElementById('view'), s = document.createElement('canvas');
            s.width = 96; s.height = 54; const x = s.getContext('2d'); x.drawImage(c, 0, 0, 96, 54);
            const d = x.getImageData(0, 0, 96, 54).data, o = []; for (let i = 0; i < d.length; i++) if (i % 4 !== 3) o.push(d[i]); return o; }""")

    def save_canvas(self, path):
        data = self.page.evaluate("() => document.getElementById('view').toDataURL('image/png')")
        with open(path, "wb") as fh:
            fh.write(base64.b64decode(data.split(",", 1)[1]))
        return path

    def set_slider(self, key, value):
        self.page.evaluate("([k, v]) => { const e = document.getElementById('i-' + k); e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})); }",
                           [key, value])

    def toast(self):
        return self.page.evaluate("() => { const t = document.getElementById('toast'); return t.classList.contains('show') ? t.textContent : ''; }")

    def close(self):
        self.ctx.close()


def diff(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / max(1, len(a))


def ink_cover(png):
    import cv2
    import numpy as np
    img = cv2.imread(png)[:, :, ::-1]
    mask = np.abs(img.astype(int) - np.array(BG)).max(axis=2) > 30
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return 0.0, 0.0, 0.0
    h, w = mask.shape
    return (xs.max() - xs.min() + 1) / w, (ys.max() - ys.min() + 1) / h, mask.mean()


def media_info(path):
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,width,height",
                        "-show_entries", "frame=best_effort_timestamp_time", "-of", "json", path],
                       capture_output=True, text=True)
    j = json.loads(p.stdout or "{}")
    ts = sorted(float(f["best_effort_timestamp_time"]) for f in j.get("frames", []) if f.get("best_effort_timestamp_time") not in (None, "N/A"))
    s = (j.get("streams") or [{}])[0]
    dur = (ts[-1] - ts[0] + 1 / 30) if len(ts) > 1 else 0
    return {"codec": s.get("codec_name"), "w": s.get("width"), "h": s.get("height"), "frames": len(ts),
            "seconds": round(dur, 2), "decode_errors": p.stderr.strip()[:300]}


def shot(pg, name):
    path = os.path.join(OUT, name)
    pg.page.screenshot(path=path)
    return name


# ------------------------------------------------------------------ checks
def w1(browser, url):
    ev, ok = [], True
    for label, kw in (("desktop 1280x720", {}), ("phone 390x844 @3x", {"width": 390, "height": 844, "scale": 3, "mobile": True})):
        pg = Page(browser, url, **kw)
        pg.page.wait_for_timeout(600)
        start_visible = pg.page.is_visible("#start") and pg.page.is_visible("text=Choose video or photo") and pg.page.is_visible("text=Use camera")
        name = shot(pg, f"w1_start_{'desktop' if not kw else 'phone'}.png")
        good = start_visible and not pg.errors
        # with a clip open: every control-bar label must fit its button, and no two labels may touch
        pg.upload(H264)
        pg.wait_phase(["play"])
        pg.page.mouse.move(100, 100)
        pg.page.mouse.move(120, 140)
        pg.page.wait_for_timeout(500)
        bar = pg.page.evaluate("""() => [...document.querySelectorAll('#bar button')].map(b => {
            const s = b.querySelector('span'), r = s.getBoundingClientRect(), br = b.getBoundingClientRect();
            return {label: s.textContent, fits: s.scrollWidth <= s.clientWidth + 1 && r.left >= br.left - 0.5 && r.right <= br.right + 0.5,
                    left: r.left, right: r.right, lines: Math.round(r.height / parseFloat(getComputedStyle(s).lineHeight || 11))}; })""")
        apart = all(a["right"] <= b["left"] + 0.5 for a, b in zip(bar, bar[1:]))
        fits = all(b["fits"] for b in bar)
        bar_shot = shot(pg, f"w1_bar_{'desktop' if not kw else 'phone'}.png")
        good = good and fits and apart and not pg.errors
        ok &= good
        ev.append(f"{label}: start screen visible={start_visible}, console errors={pg.errors or 0}, screenshot {name}; "
                  f"control bar labels fit={fits}, none touching={apart} "
                  f"({', '.join(b['label'] + ('*2 lines' if b['lines'] > 1 else '') for b in bar)}), screenshot {bar_shot}")
        pg.close()
    # also straight from the file system (file://)
    pg = Page(browser, "file:///" + os.path.join(ROOT, "index.html").replace("\\", "/"))
    pg.upload(PNG)
    pg.wait_phase(["play"], 15000)
    good = pg.page.is_hidden("#start") and not pg.errors
    ok &= good
    ev.append(f"file:// open + photo renders: {good}, errors={pg.errors or 0}")
    pg.close()
    check("W1", "page opens on desktop and phone with zero console errors", ok, "; ".join(ev))


def w2(browser, url):
    pg = Page(browser, url)
    t0 = time.time()
    pg.upload(H264)
    pg.wait_phase(["drawin"])
    ready = time.time() - t0
    info = pg.info()
    crop = info["crop"]
    crop_ok = crop["x"] == 0 and crop["w"] == 1280 and abs(crop["y"] - 110) <= 8 and abs(crop["h"] - 500) <= 16
    pg.page.wait_for_function("() => window.__ascii.info().progress >= 0.25")
    d1 = pg.page.evaluate("() => window.__ascii.drawin()")
    s1 = shot(pg, "w2_drawin_early.png")
    pg.page.wait_for_function("() => window.__ascii.info().progress >= 0.7")
    d2 = pg.page.evaluate("() => window.__ascii.drawin()")
    s2 = shot(pg, "w2_drawin_late.png")
    t_drawin = info["time"]
    pg.wait_phase(["play"])
    ta = pg.info()["time"]
    pg.page.wait_for_timeout(1200)
    tb = pg.info()["time"]
    s3 = shot(pg, "w2_playing.png")
    edges_first = d1["meanEdgeShown"] > 1.5 * d1["meanEdgeAll"]
    advancing = (tb - ta) > 0.6 or tb < ta  # (tb < ta means it looped)
    ok = crop_ok and edges_first and advancing and not pg.errors
    check("W2", "H.264 clip: bars cropped, edges sketch in first, then time advances", ok,
          f"ready in {ready:.2f} s; crop {crop} (bars are 110 px top/bottom of 1280x720); range {info['range']}; "
          f"grid {info['grid']}; draw-in frame at t={t_drawin:.3f} s; at progress {d1['progress']:.2f}: {d1['shownFrac']:.0%} of cells shown, "
          f"their mean edge {d1['meanEdgeShown']:.3f} vs all cells {d1['meanEdgeAll']:.3f} ({d1['meanEdgeShown'] / max(d1['meanEdgeAll'], 1e-9):.1f}x); "
          f"at progress {d2['progress']:.2f}: {d2['shownFrac']:.0%} shown; video time {ta:.2f} -> {tb:.2f} s over 1.2 s; "
          f"errors={pg.errors or 0}; screenshots {s1}, {s2}, {s3}")
    pg.close()


def w3(browser, url):
    pg = Page(browser, url)
    pg.upload(MP4V)
    pg.page.wait_for_function("() => document.getElementById('toast').classList.contains('show')", timeout=30000)
    msg = pg.toast()
    pg.page.wait_for_timeout(700)  # let the message finish fading in before the screenshot
    name = shot(pg, "w3_mp4v_message.png")
    start_back = pg.page.is_visible("#start")
    pg.upload(PNG)  # still usable?
    pg.wait_phase(["play"], 15000)
    usable = pg.info()["kind"] == "image"
    ok = "can't play" in msg and start_back and usable and not pg.errors
    check("W3", "mp4v clip -> friendly message, page still usable", ok,
          f"message: \"{msg}\"; start screen back: {start_back}; then a PNG opened fine: {usable}; errors={pg.errors or 0}; screenshot {name}")
    pg.close()


def w4(browser, url):
    ev, ok = [], True
    for label, path, fname in (("WebM VP9", WEBM, "w4_webm.png"), ("PNG", PNG, "w4_png.png")):
        pg = Page(browser, url)
        pg.upload(path)
        pg.wait_phase(["play"], 25000)
        pg.page.wait_for_timeout(500)
        pg.page.keyboard.press("h")
        pg.page.wait_for_timeout(400)
        shot(pg, fname)
        fw, fh, frac = ink_cover(os.path.join(OUT, fname))
        info = pg.info()
        good = frac > 0.1 and not pg.errors
        ok &= good
        ev.append(f"{label}: kind={info['kind']}, crop={info['crop']}, grid={info['grid']}, {frac:.0%} of the screen has ink, errors={pg.errors or 0}, screenshot {fname}")
        pg.close()
    check("W4", "WebM and PNG both render", ok, "; ".join(ev))


def w5(browser, url):
    pg = Page(browser, url)
    pg.upload(H264)
    pg.wait_phase(["play"])
    pg.page.keyboard.press(" ")
    pg.page.wait_for_timeout(400)
    ev, ok = [], pg.info()["paused"]
    for key, val in (("cols", 90), ("gamma", 1.35), ("sat", 0.2), ("contrast", 1.7)):
        a = pg.fingerprint()
        pg.set_slider(key, val)
        pg.page.wait_for_timeout(300)
        b = pg.fingerprint()
        d = diff(a, b)
        ok &= d > 1.0
        ev.append(f"{key}->{val}: picture changed by {d:.1f}/255 per pixel")
    # draw-in speed: 0 = off, 8 = slow
    pg.set_slider("drawin", 0)
    pg.bar("#b-replay")
    pg.page.wait_for_timeout(700)
    ph0 = pg.info()["phase"]
    pg.set_slider("drawin", 8)
    pg.bar("#b-replay")
    pg.wait_phase(["drawin"])
    pg.page.wait_for_timeout(1500)
    p8 = pg.info()["progress"]
    ok &= ph0 == "play" and p8 < 0.2
    ev.append(f"draw-in 0 -> straight to '{ph0}'; draw-in 8 s -> progress {p8:.2f} after 1.5 s (3.5 s would be ~0.42)")
    pg.bar("#b-set")
    with pg.page.expect_download(timeout=10000) as dl:  # Save picture
        pg.page.click("#p-png")
    png_path = os.path.join(OUT, "w5_save_picture_" + dl.value.suggested_filename)
    dl.value.save_as(png_path)
    import cv2
    im = cv2.imread(png_path)
    png_ok = im is not None and im.shape[:2] == (720, 1280)
    ok &= png_ok
    ev.append(f"Save picture -> downloaded '{dl.value.suggested_filename}', {os.path.getsize(png_path) / 1024:.0f} KB, "
              f"{None if im is None else (im.shape[1], im.shape[0])} px")
    pg.page.click("#p-reset")
    pg.page.wait_for_timeout(200)
    s = pg.info()["settings"]
    reset_ok = s["cols"] == 160 and abs(s["gamma"] - 0.78) < 1e-9 and abs(s["sat"] - 1.45) < 1e-9 and s["drawin"] == 3.5
    ok &= reset_ok
    ev.append(f"Reset settings -> {s}")
    pg.wait_phase(["play"], 15000)
    pg.page.select_option("#i-frame", "reel")
    pg.page.check("#i-fill")
    pg.page.click("#i-mono")
    pg.page.click("#p-close")
    pg.page.wait_for_timeout(600)
    info = pg.info()
    reel = pg.save_canvas(os.path.join(OUT, "w5_reel_fill_mono_canvas.png"))
    fw, fh, frac = ink_cover(reel)
    shot(pg, "w5_reel_fill_mono_page.png")
    reel_ok = info["out"] == [1080, 1920] and info["settings"]["mono"] and info["settings"]["fill"] and fw > 0.9 and fh > 0.9
    ok &= reel_ok
    ev.append(f"Reel 9:16 + Fill + Mono: canvas {info['out']}, grid {info['grid']}, art covers {fw:.0%} x {fh:.0%} (canvas saved as w5_reel_fill_mono_canvas.png)")
    stored = pg.page.evaluate("() => { try { return localStorage.getItem('ascii-eyes-settings-v1'); } catch (e) { return 'blocked'; } }")
    pg.page.keyboard.press("c")
    pg.page.wait_for_timeout(100)
    mono_after_c = pg.info()["settings"]["mono"]
    pg.page.keyboard.press("h")
    pg.page.wait_for_timeout(100)
    hidden = pg.page.evaluate("() => document.body.classList.contains('idle')")
    pg.page.mouse.move(10, 10)
    pg.page.wait_for_timeout(3600)
    auto_hidden = pg.page.evaluate("() => document.body.classList.contains('idle')")
    ok &= (not mono_after_c) and hidden and auto_hidden and '"frame":"reel"' in (stored or "") and not pg.errors
    ev.append(f"stored settings: {stored}; C key -> mono={mono_after_c}; H key hides controls: {hidden}; auto-hide after 3 s: {auto_hidden}; errors={pg.errors or 0}")
    check("W5", "settings change the picture live; Reel 9:16 + Fill + Mono", ok, "; ".join(ev))
    pg.close()


def record(pg, fname):
    with pg.page.expect_download(timeout=40000) as dl:
        pg.bar("#b-rec")
    t_click = time.time()
    d = dl.value
    path = os.path.join(OUT, fname + os.path.splitext(d.suggested_filename)[1])
    d.save_as(path)
    return path, d.suggested_filename, time.time() - t_click


def w6(browser, url):
    ev, ok = [], True
    pg = Page(browser, url)
    pg.upload(H264)
    pg.wait_phase(["play"])
    pg.page.wait_for_timeout(500)
    t_rec = time.time()
    with pg.page.expect_download(timeout=40000) as dl:
        pg.bar("#b-rec")
        pg.wait_phase(["drawin"])
        t_draw = pg.info()["time"]
    d = dl.value
    path = os.path.join(OUT, "w6_record_video" + os.path.splitext(d.suggested_filename)[1])
    d.save_as(path)
    wall = time.time() - t_rec
    mi = media_info(path)
    rec = pg.page.evaluate("() => window.__ascii.lastRecording")
    want = 3.5 + 4.0 - t_draw
    good = mi["frames"] > 30 and not mi["decode_errors"] and abs(mi["seconds"] - want) <= 0.8
    ok &= good
    ev.append(f"video: auto-downloaded '{d.suggested_filename}' {os.path.getsize(path) / 1024:.0f} KB after {wall:.1f} s; "
              f"recorder mime {rec['mime'] if rec else '?'}; ffprobe: codec {mi['codec']} {mi['w']}x{mi['h']}, {mi['frames']} frames, "
              f"{mi['seconds']} s (want ~{want:.1f} = 3.5 draw-in + one play from t={t_draw:.2f} s to 4.0 s); decode errors: {mi['decode_errors'] or 'none'}")
    pg.close()
    pg = Page(browser, url)
    pg.upload(PNG)
    pg.wait_phase(["play"])
    path, name, wait = record(pg, "w6_record_photo")
    mi = media_info(path)
    good = mi["frames"] > 30 and abs(mi["seconds"] - 6.5) <= 0.8 and not mi["decode_errors"]
    ok &= good and not pg.errors
    ev.append(f"photo: '{name}', ffprobe {mi['codec']}, {mi['frames']} frames, {mi['seconds']} s (want ~6.5 = 3.5 + 3)")
    pg.close()
    check("W6", "Record downloads by itself; file plays; length = draw-in + one play", ok, "; ".join(ev))


def w7(browser, url):
    ev, ok = [], True
    for label, kw in (("1280x720", {}), ("phone 390x844 @3x", {"width": 390, "height": 844, "scale": 3, "mobile": True}),
                      ("heavy case: Reel 9:16 + Fill", {})):
        pg = Page(browser, url, **kw)
        pg.upload(H264)
        pg.wait_phase(["play"])
        if label.startswith("heavy"):
            pg.bar("#b-set")
            pg.page.select_option("#i-frame", "reel")
            pg.page.check("#i-fill")
            pg.page.click("#p-close")
            pg.page.wait_for_timeout(500)
        pg.page.evaluate("() => window.__ascii.resetStats()")
        pg.page.wait_for_timeout(5000)
        st = pg.page.evaluate("() => window.__ascii.stats()")
        rec = sorted(st["recent"])
        mean = sum(rec) / len(rec)
        p95 = rec[int(0.95 * (len(rec) - 1))]
        info = pg.info()
        if label == "1280x720":
            ok &= p95 < 33
        ev.append(f"{label}: canvas {info['out']}, grid {info['grid']}, {st['n']} frames in 5 s ({st['n'] / 5:.1f} fps), "
                  f"per-frame work mean {mean:.1f} ms, p95 {p95:.1f} ms, max {st['max']:.1f} ms")
        pg.close()
    check("W7", "under 33 ms per frame at 1280x720", ok, "; ".join(ev))


def w8(browser, url):
    server_log.clear()
    pg = Page(browser, url)
    pg.upload(H264)
    pg.wait_phase(["play"])
    pg.bar("#b-set")
    pg.set_slider("cols", 120)
    pg.page.click("#p-close")
    with pg.page.expect_download(timeout=40000):
        pg.bar("#b-rec")
    pg.upload(PNG)
    pg.wait_phase(["play"])
    pg.bar("#b-cam")
    pg.page.wait_for_timeout(2500)
    net = [u for u in pg.requests if u.startswith(("http:", "https:", "ws:", "wss:"))]
    others = [u for u in net if u.rstrip("/") not in (url.rstrip("/"), url + "index.html")]
    ok = len(net) == 1 and not others and server_log in (["/"], ["/index.html"])
    blobs = sum(1 for u in pg.requests if u.startswith(("blob:", "data:")))
    check("W8", "no network requests other than the page itself", ok,
          f"browser saw {len(net)} http(s) request(s): {net}; other hosts/paths: {others or 'none'}; "
          f"local blob:/data: loads (never leave the device): {blobs}; server log: {server_log}; "
          f"flow: open video, change settings, record + download, open photo, camera")
    pg.close()


def extras(browser, url):
    ev, ok = [], True
    # drag and drop a photo onto the page
    pg = Page(browser, url)
    b64 = base64.b64encode(open(PNG, "rb").read()).decode()
    overlay = pg.page.evaluate("""(b64) => { const bin = atob(b64), u = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
        const dt = new DataTransfer(); dt.items.add(new File([u], 'still.png', {type: 'image/png'}));
        window.dispatchEvent(new DragEvent('dragenter', {dataTransfer: dt, bubbles: true}));
        const shown = !document.getElementById('drop').hidden;
        window.dispatchEvent(new DragEvent('drop', {dataTransfer: dt, bubbles: true, cancelable: true}));
        return shown; }""", b64)
    pg.wait_phase(["play"], 15000)
    good = overlay and pg.info()["kind"] == "image" and not pg.errors
    ok &= good
    ev.append(f"drop: 'Drop it here' overlay shown={overlay}, dropped photo opened={good}")
    pg.close()
    # fake camera (Chromium's built-in test pattern, not a real camera)
    pg = Page(browser, url)
    pg.page.click("#s-cam")
    try:
        pg.wait_phase(["play"], 15000)
        info = pg.info()
        pg.page.keyboard.press("h")
        pg.page.wait_for_timeout(300)
        shot(pg, "x_fake_camera.png")
        good = info["kind"] == "camera" and not pg.errors
        # camera recording: manual Stop
        with pg.page.expect_download(timeout=20000) as dl:
            pg.bar("#b-rec")
            pg.wait_phase(["play"], 10000)  # the 3.5 s draw-in has finished
            pg.page.wait_for_timeout(2000)  # then about 2 s live
            pg.bar("#b-rec")
        cam = os.path.join(OUT, "x_camera_record" + os.path.splitext(dl.value.suggested_filename)[1])
        dl.value.save_as(cam)
        mi = media_info(cam)
        cam_ok = mi["frames"] > 30 and 4.5 <= mi["seconds"] <= 8.0 and not mi["decode_errors"]
        good = good and cam_ok
        info["rec"] = f"manual Stop -> {dl.value.suggested_filename}, {mi['codec']}, {mi['seconds']} s, {mi['frames']} frames"
    except Exception as e:
        good, info = False, {"error": str(e)[:200]}
    ok &= good
    ev.append(f"camera (fake test device): ok={good}, {info.get('kind')}, grid {info.get('grid')}, range {info.get('range')}, "
              f"recording: {info.get('rec')}" + (f", error {info['error']}, state {pg.page.evaluate('() => window.__ascii.info()')}, toast '{pg.toast()}'" if 'error' in info else ''))
    pg.close()
    # camera blocked (simulated by rejecting getUserMedia like a browser does)
    init = "navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('denied', 'NotAllowedError'));"
    pg = Page(browser, url, init=init)
    pg.page.click("#s-cam")
    pg.page.wait_for_function("() => document.getElementById('toast').classList.contains('show')", timeout=8000)
    msg = pg.toast()
    good = "blocked" in msg and pg.page.is_visible("#start")
    ok &= good
    ev.append(f"camera blocked (simulated): \"{msg}\"")
    pg.close()
    # no MediaRecorder + no element full screen (like iPhone)
    init = "delete window.MediaRecorder; Element.prototype.requestFullscreen = undefined; Element.prototype.webkitRequestFullscreen = undefined;"
    pg = Page(browser, url, init=init)
    pg.upload(PNG)
    pg.wait_phase(["play"])
    pg.bar("#b-rec")
    pg.page.wait_for_timeout(200)
    m1 = pg.toast()
    pg.bar("#b-full")
    pg.page.wait_for_timeout(200)
    m2 = pg.toast()
    good = "screen recorder" in m1 and "hide by themselves" in m2 and not pg.errors
    ok &= good
    ev.append(f"no MediaRecorder: \"{m1}\"; no full screen: \"{m2}\"")
    pg.close()
    # not a media file
    pg = Page(browser, url)
    txt = os.path.join(OUT, "notes.txt")
    open(txt, "w").write("hello")
    pg.upload(txt)
    pg.page.wait_for_timeout(300)
    m3 = pg.toast()
    good = "isn't a video or photo" in m3
    ok &= good
    ev.append(f"text file: \"{m3}\"")
    pg.close()
    check("X1", "extra: drop, camera, blocked camera, no recorder, no full screen, wrong file", ok, "; ".join(ev))


def main():
    os.makedirs(OUT, exist_ok=True)
    for f in (H264, MP4V, WEBM, PNG):
        if not os.path.exists(f):
            sys.exit("Fixtures missing. Run: python tests/make_test_clip.py")
    srv, url = serve()
    want = [a.upper() for a in sys.argv[1:]]
    checks = {"W1": w1, "W2": w2, "W3": w3, "W4": w4, "W5": w5, "W6": w6, "W7": w7, "W8": w8, "X1": extras}
    with sync_playwright() as p:
        browser, name = launch(p)
        print(f"browser: {name}; page: {url}", flush=True)
        for cid, fn in checks.items():
            if want and cid not in want:
                continue
            try:
                fn(browser, url)
            except Exception as e:  # a crash is a failed check, never a silent pass
                check(cid, "crashed", False, repr(e)[:600])
        browser.close()
    srv.shutdown()
    path = os.path.join(OUT, "web_report.json")
    old = []
    if want and os.path.exists(path):
        old = [r for r in json.load(open(path)) if r["id"] not in want and r["id"] != "browser"]
    rows = sorted(old + results, key=lambda r: r["id"])
    json.dump([{"id": "browser", "check": name, "pass": True, "evidence": ""}] + rows, open(path, "w"), indent=2)
    failed = [r["id"] for r in results if not r["pass"]]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed" + (f"; FAILED: {failed}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
