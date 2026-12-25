"""Romantic mode checks (L1-L10) for index.html, using Playwright + headless Edge/Chrome.

Run after making the fixtures:
    python tests/make_test_clip.py
    python tests/test_love.py

Makes its own slideshow photos from the synthetic clip (still no real person anywhere).
Writes screenshots and tests/out/love_report.json.
"""
import functools
import http.server
import json
import os
import sys
import threading
import time

import cv2
import numpy as np
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEDIA = os.path.join(ROOT, "tests", "media")
OUT = os.path.join(ROOT, "tests", "out")
H264 = os.path.join(MEDIA, "clip_h264.mp4")
BG = np.array((6, 8, 16))
results, server_log = [], []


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
    for ch in ("msedge", "chrome"):
        try:
            b = p.chromium.launch(channel=ch, headless=True)
            return b, f"{ch} {b.version}"
        except Exception:
            continue
    b = p.chromium.launch(headless=True)
    return b, f"playwright-chromium {b.version} (no H.264!)"


def make_slides():
    """Three photos from different moments of the synthetic clip, one of them portrait and tinted."""
    cap = cv2.VideoCapture(H264)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    paths = []
    for k, t in enumerate((1.0, 2.0, 3.3)):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * fps))
        ok, f = cap.read()
        if not ok:
            raise SystemExit("Run tests/make_test_clip.py first.")
        if k == 2:
            f = f[50:670, 280:1000]                        # portrait crop
            hsv = cv2.cvtColor(f, cv2.COLOR_BGR2HSV)
            hsv[..., 0] = (hsv[..., 0].astype(int) + 170) % 180  # a pinker tint
            f = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
        p = os.path.join(MEDIA, f"slide_{k + 1}.png")
        cv2.imwrite(p, f)
        paths.append(p)
    cap.release()
    return paths


class Page:
    def __init__(self, browser, url, width=1280, height=720, scale=1, mobile=False):
        self.ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=scale,
                                       is_mobile=mobile, has_touch=mobile, accept_downloads=True)
        self.page = self.ctx.new_page()
        self.errors, self.requests = [], []
        self.page.on("console", lambda m: m.type == "error" and self.errors.append(m.text))
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.on("request", lambda r: self.requests.append(r.url))
        self.page.goto(url)
        self.page.wait_for_function("() => !!window.__ascii")

    def info(self):
        return self.page.evaluate("() => window.__ascii.info()")

    def tap(self, sel):
        """The controls hide after 3 s, like for a real user: move the mouse first."""
        self.page.mouse.move(200, 200)
        self.page.mouse.move(210, 205)
        self.page.click(sel)

    def slider(self, key, value):
        self.page.evaluate("([k, v]) => { const e = document.getElementById('i-' + k); e.value = v; "
                           "e.dispatchEvent(new Event('input', {bubbles: true})); }", [key, value])

    def wait_phase(self, phases, timeout=30):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.info()["phase"] in phases:
                return time.time() - t0
            time.sleep(0.05)
        raise AssertionError(f"phase {phases} not reached; now {self.info()['phase']}")

    def canvas(self):
        """The output canvas as an RGB numpy array."""
        import base64
        url = self.page.evaluate("() => document.getElementById('view').toDataURL('image/png')")
        buf = np.frombuffer(base64.b64decode(url.split(",", 1)[1]), np.uint8)
        return cv2.cvtColor(cv2.imdecode(buf, cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)

    def shot(self, name):
        path = os.path.join(OUT, name)
        self.page.screenshot(path=path)
        return name


def lit(img, box=None):
    """Fraction of pixels clearly brighter than the background (inside box = x0, y0, x1, y1)."""
    if box:
        x0, y0, x1, y1 = box
        img = img[y0:y1, x0:x1]
    return float((np.abs(img.astype(int) - BG).max(axis=2) > 40).mean())


def pinkish(img):
    """Fraction of pixels that are strongly pink/red (the outline and hearts)."""
    r, g, b = (img[..., i].astype(int) for i in range(3))
    return float(((r > 130) & (r - g > 60) & (r - b > 20)).mean())


def main():
    os.makedirs(OUT, exist_ok=True)
    slides = make_slides()
    srv, url = serve()
    with sync_playwright() as p:
        browser, bname = launch(p)
        print("browser:", bname)

        # L1 romantic mode switch on the start screen
        pg = Page(browser, url)
        pg.page.click("#s-love")
        s = pg.info()["settings"]
        heart_art = pg.page.is_visible("#art-love") and not pg.page.is_visible("#art-eye")
        lead = pg.page.inner_text("#lead")
        check("L1", "Romantic mode switch on the start screen", s["theme"] == "love" and s["drawin"] == 9 and s["speed"] == 0.5
              and s["hold"] == 7 and heart_art and "love" in lead,
              f"theme={s['theme']}, draw-in {s['drawin']} s, video speed {s['speed']}x, photo time {s['hold']} s; heart art shown={heart_art}; "
              f"lead='{lead}'; {pg.shot('l1_start_romantic.png')}")

        q = Page(browser, url + "?love")
        q_ok = q.info()["settings"]["theme"] == "love" and q.page.is_visible("#art-love")
        q.ctx.close()
        check("L1b", "A link ending in ?love opens in romantic mode", q_ok, f"{url}?love -> theme love and heart art shown: {q_ok}")

        # L2 heart: outline traces first, picture blooms inside, nothing outside
        pg.page.set_input_files("#file", slides[0])
        pg.wait_phase(["drawin"])
        t_draw = time.time()
        time.sleep(1.6)
        early = pg.canvas()
        e_shot = pg.shot("l2_heart_tracing.png")
        i = pg.info()
        time.sleep(3.2)
        mid_shot = pg.shot("l2_heart_blooming.png")
        pg.wait_phase(["play"], 20)
        dur = time.time() - t_draw
        time.sleep(0.4)
        full = pg.canvas()
        H, W = full.shape[:2]
        corner = lit(full, (int(W * 0.05), int(H * 0.66), int(W * 0.15), int(H * 0.76)))  # lower left, outside the heart
        centre = lit(full, (int(W * 0.45), int(H * 0.35), int(W * 0.55), int(H * 0.5)))
        check("L2", "Heart: outline first, picture inside, slow 9 s draw-in",
              i["outline"] > 150 and pinkish(early) > 0.0005 and lit(early) < 0.05 and 8.0 < dur < 10.5 and centre > 0.2 and corner < 0.02,
              f"{i['outline']} outline cells, {i['inside']} of {i['grid'][0] * i['grid'][1]} cells inside the heart; at 1.6 s only "
              f"{lit(early):.1%} of the canvas is lit ({pinkish(early):.2%} pink outline); draw-in took {dur:.1f} s; finished: "
              f"centre {centre:.0%} lit, a corner outside the heart {corner:.1%}; {e_shot}, {mid_shot}")

        # L3 message types out under the heart
        band = i["band"]
        time.sleep(0.2)
        a = pg.canvas()
        time.sleep(2.6)
        b = pg.canvas()
        my = int(pg.info()["msgY"])
        box = (0, my - band // 2, W, min(H, my + band // 2))
        typed0, typed1 = lit(a, box), lit(b, box)
        check("L3", "Message types itself out, right under the heart", band > 0 and typed1 > typed0 and typed1 > 0.01,
              f"message band {band} px, centred at y={my} of {H}; lit pixels there {typed0:.2%} -> {typed1:.2%} after 2.6 s; "
              f"{pg.shot('l3_heart_message.png')}")

        # L4 heartbeat: the outline's brightness pulses
        vals = []
        for _ in range(16):
            vals.append(pinkish(pg.canvas()))
            time.sleep(0.07)
        check("L4", "Heartbeat pulse on the outline", max(vals) - min(vals) > 0.15 * max(vals),
              f"pink share over 1.1 s ranges {min(vals):.2%} - {max(vals):.2%}")

        # L5 rose and circle
        shots, ok5, ev = [], True, []
        for shape in ("rose", "circle"):
            pg.tap("#b-set")
            pg.page.select_option("#i-shape", shape)
            pg.tap("#p-close")
            pg.wait_phase(["play"], 20)
            time.sleep(1.5)
            inf = pg.info()
            ok5 = ok5 and inf["outline"] > 100 and inf["settings"]["shape"] == shape
            ev.append(f"{shape}: {inf['outline']} outline cells, {inf['inside']} inside")
            shots.append(pg.shot(f"l5_{shape}.png"))
        check("L5", "Rose and circle shapes", ok5, "; ".join(ev) + "; " + ", ".join(shots))

        # L6 video plays at half speed
        pg.page.set_input_files("#file", H264)
        pg.wait_phase(["play"], 25)
        t0, v0 = time.time(), pg.info()["time"]
        time.sleep(2.0)
        inf = pg.info()
        rate = (inf["time"] - v0) / (time.time() - t0)
        check("L6", "Video plays slowly (0.5x)", abs(inf["rate"] - 0.5) < 1e-6 and 0.4 < rate < 0.6,
              f"playbackRate {inf['rate']}; measured {rate:.2f} s of video per second; {pg.shot('l6_video_heart.png')}")

        # L7 slideshow of three photos, recorded in one go
        pg.slider("drawin", 2)
        pg.slider("hold", 2)
        pg.page.set_input_files("#file", slides)
        pg.wait_phase(["drawin"], 15)
        seen, t0 = [], time.time()
        while time.time() - t0 < 30 and len(seen) < 4:
            it = pg.info()["item"]
            if not seen or seen[-1] != it:
                seen.append(it)
            if len(seen) == 2 and not os.path.exists(os.path.join(OUT, "l7_slideshow_item2.png")):
                time.sleep(2.5)
                pg.shot("l7_slideshow_item2.png")
            time.sleep(0.1)
        order_ok = seen[:4] == [0, 1, 2, 0]
        with pg.page.expect_download(timeout=60000) as dl:
            pg.tap("#b-rec")
        d = dl.value
        rec_path = os.path.join(OUT, "love_" + d.suggested_filename)
        d.save_as(rec_path)
        last = pg.page.evaluate("() => window.__ascii.lastRecording")
        expect = 3 * (2 + 2 + 2.8)
        check("L7", "Slideshow: each photo in turn, recorded once",
              order_ok and pg.info()["queue"] == 3 and abs(last["seconds"] - expect) < 3.5 and last["bytes"] > 50000,
              f"items shown in order {seen[:4]}; recording {last['seconds']} s (expected about {expect:.1f} s = 3 x (2 s draw-in + 2 s hold + 2.8 s dissolve)), "
              f"{last['bytes'] / 1e6:.2f} MB {last['mime']}; saved {os.path.basename(rec_path)}")

        # L8 classic mode is unchanged
        pg.tap("#b-set")
        pg.tap("#i-classic")
        pg.tap("#p-close")
        pg.page.set_input_files("#file", slides[0])
        pg.wait_phase(["play"], 15)
        inf = pg.info()
        s = inf["settings"]
        check("L8", "Classic mode unchanged", s["theme"] == "classic" and inf["outline"] == 0 and inf["band"] == 0 and s["drawin"] == 3.5 and s["speed"] == 1,
              f"theme {s['theme']}, outline {inf['outline']}, message band {inf['band']}, draw-in {s['drawin']} s, speed {s['speed']}; {pg.shot('l8_classic.png')}")

        # L9 speed in romantic mode
        pg.tap("#b-set")
        pg.tap("#i-love")
        pg.tap("#p-close")
        pg.page.set_input_files("#file", H264)
        pg.wait_phase(["play"], 25)
        pg.page.evaluate("() => window.__ascii.resetStats()")
        time.sleep(3)
        st = pg.page.evaluate("() => window.__ascii.stats()")
        rec = sorted(st["recent"])
        p95 = rec[int(len(rec) * 0.95) - 1] if rec else 99
        check("L9", "Romantic mode stays fast", st["n"] > 60 and p95 < 33,
              f"{st['n']} frames in 3 s, per-frame work mean {st['ema']:.1f} ms, p95 {p95:.1f} ms (limit 33 ms)")
        errs, reqs = pg.errors, [r for r in pg.requests if not r.startswith(url) and not r.startswith("blob:") and not r.startswith("data:")]
        pg.ctx.close()

        # L10 phone, reel frame
        m = Page(browser, url, 390, 844, 3, True)
        m.page.click("#s-love")
        m.page.set_input_files("#file", slides[2])
        m.wait_phase(["play"], 20)
        time.sleep(3)
        mshot = m.shot("l10_phone_heart.png")
        inf = m.info()
        errs += m.errors
        reqs += [r for r in m.requests if not r.startswith(url) and not r.startswith("blob:") and not r.startswith("data:")]
        m.ctx.close()
        check("L10", "Phone: no errors, no outside requests", not errs and not reqs and inf["outline"] > 80,
              f"390x844 @3x grid {inf['grid']}, {inf['outline']} outline cells; console/page errors: {errs or 'none'}; "
              f"requests outside the page: {reqs or 'none'}; {mshot}")
        browser.close()
    srv.shutdown()
    with open(os.path.join(OUT, "love_report.json"), "w") as f:
        json.dump({"browser": bname, "results": results}, f, indent=1)
    bad = [r["id"] for r in results if not r["pass"]]
    print(f"\n{len(results) - len(bad)}/{len(results)} romantic-mode checks passed" + (f"; failed: {bad}" if bad else ""))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
