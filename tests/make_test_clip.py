"""Make synthetic test clips at test time, so no media is ever committed.

The "eyes" are drawn with NumPy + OpenCV: no real person, no downloads.

Outputs (all in tests/media/, which git ignores):
  clip_h264.mp4      1280x720, 30 fps, 4 s, H.264  (what phones make)
  clip_mp4v.mp4      same frames, MPEG-4 Part 2 via OpenCV (browsers can't play it)
  clip_vp9.webm      same frames, VP9
  still.png          one frame at 1.5 s (with the black bars)
  long_1080p_60s.mp4 1920x1080, 60 s loop, H.264 (memory test)

Each clip has 110 px black bars top and bottom (165 px at 1080p), a 0.5 s fade-in
from black, a blink around 2.2 s and an iris that moves.

Run:  python tests/make_test_clip.py
Needs ffmpeg on PATH (or set FFMPEG=/path/to/ffmpeg).
"""
import os
import shutil
import subprocess
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MEDIA = os.path.join(HERE, "media")
FPS = 30
DUR = 4.0
FADE = 0.5
BLINK_T = 2.2


def find_ffmpeg():
    exe = os.environ.get("FFMPEG") or shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg  # optional fallback
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        sys.exit("ffmpeg not found. Install it, or set FFMPEG=/path/to/ffmpeg.")


def make_scene(W, Hc):
    s = W / 1280.0
    yy, xx = np.mgrid[0:Hc, 0:W].astype(np.float32)
    rng = np.random.default_rng(7)
    noise = cv2.GaussianBlur(rng.normal(0, 1, (Hc, W)).astype(np.float32), (0, 0), 2.0 * s)
    noise /= noise.std() + 1e-6
    vx, vy = xx / W, yy / Hc
    light = 0.80 + 0.20 * (1 - ((vx - 0.5) ** 2 * 1.6 + (vy - 0.5) ** 2 * 1.4))
    skin = np.stack([138 * light, 166 * light, 212 * light], -1) + noise[..., None] * 4.0
    eyes = [(0.30 * W, 0.56 * Hc), (0.70 * W, 0.56 * Hc)]
    return {"s": s, "W": W, "Hc": Hc, "xx": xx, "yy": yy, "skin": skin.astype(np.float32), "eyes": eyes}


def blink(t):
    x = abs(t - BLINK_T) / 0.13
    if x >= 1:
        return 0.0
    return float(min(1.0, 1.25 * (1 - x * x) ** 2))


def render_content(sc, t):
    s, W, Hc = sc["s"], sc["W"], sc["Hc"]
    img = sc["skin"].copy()
    k = blink(t)
    ph = 2 * np.pi * t / DUR
    lines = []
    for side, (cx, cy) in enumerate(sc["eyes"]):
        a, bu, bl, R = 170 * s, 80 * s, 58 * s, 64 * s
        x0, x1 = int(max(0, cx - a - 8 * s)), int(min(W, cx + a + 8 * s))
        y0, y1 = int(max(0, cy - bu - 8 * s)), int(min(Hc, cy + bl + 8 * s))
        xx = sc["xx"][y0:y1, x0:x1]
        yy = sc["yy"][y0:y1, x0:x1]
        u = (xx - cx) / a
        w = np.clip(1 - u * u, 0, None)
        ytop = cy - bu * w
        ybot = cy + bl * w
        ytop2 = ytop + k * (ybot - ytop) * 0.985
        aa = 1.5 * s
        m = np.clip((yy - ytop2) / aa, 0, 1) * np.clip((ybot - yy) / aa, 0, 1) * np.clip((1 - np.abs(u)) * a / aa, 0, 1)
        shadow = np.clip((yy - ytop2) / (16 * s), 0, 1)
        corner = 0.78 + 0.22 * w
        sclera = np.stack([226 * corner, 232 * corner, 242 * corner], -1)
        # iris
        icx = cx + 46 * s * np.sin(ph)
        icy = cy + 10 * s * np.sin(2 * ph) - 6 * s
        d = np.hypot(xx - icx, yy - icy)
        th = np.arctan2(yy - icy, xx - icx)
        f = np.clip(d / R, 0, 1)[..., None]
        inner = np.array([60, 150, 205], np.float32)   # golden (BGR)
        outer = np.array([70, 115, 60], np.float32)    # green-brown (BGR)
        col = inner * (1 - f) + outer * f
        stri = 0.70 + 0.30 * np.sin(th * 28 + 4 * np.sin(th * 5) + d * 0.08 / s)
        lim = np.clip((d / R - 0.80) / 0.20, 0, 1)
        col = col * (stri * (1 - 0.70 * lim))[..., None]
        ia = np.clip((R - d) / (1.2 * s), 0, 1)[..., None]
        eye = sclera * (1 - ia) + col * ia
        rp = R * (0.40 + 0.04 * np.sin(ph))
        pa = np.clip((rp - d) / (1.2 * s), 0, 1)[..., None]
        eye = eye * (1 - pa) + np.array([14, 10, 10], np.float32) * pa
        hd = np.hypot(xx - (icx - 0.32 * R), yy - (icy - 0.34 * R))
        ha = np.clip((0.17 * R - hd) / (1.2 * s), 0, 1)[..., None]
        eye = eye * (1 - ha) + 250 * ha
        eye = eye * (0.62 + 0.38 * shadow)[..., None]
        mm = m[..., None]
        img[y0:y1, x0:x1] = img[y0:y1, x0:x1] * (1 - mm) + eye * mm
        # lid, crease, lashes, brow (drawn later on uint8)
        us = np.linspace(-1, 1, 64)
        ws = 1 - us * us
        top = cy - bu * ws
        top2 = top + k * ((cy + bl * ws) - top) * 0.985
        lines.append(("poly", np.stack([cx + us * a, top2], 1), (38, 42, 58), 5 * s))
        lines.append(("poly", np.stack([cx + us * a, cy + bl * ws], 1), (92, 112, 152), 2.2 * s))
        lines.append(("poly", np.stack([cx + us * a * 0.92, top - 24 * s * ws], 1), (98, 120, 168), 2.2 * s))
        for uu in np.linspace(-0.86, 0.96, 20):
            uu = uu if side == 1 else -uu
            ww = 1 - uu * uu
            bx = cx + uu * a
            by = (cy - bu * ww) + k * (bl * ww + bu * ww) * 0.985
            ang = np.radians(-90 + 38 * uu + 150 * k)
            ln = 26 * s * (0.55 + 0.45 * ww)
            lines.append(("seg", np.array([[bx, by], [bx + np.cos(ang) * ln, by + np.sin(ang) * ln]]), (30, 34, 46), 2.6 * s))
        lines.append(("brow", (cx, cy - 92 * s), (45, 55, 78), 20 * s))
    out = np.clip(img, 0, 255).astype(np.uint8)
    for kind, pts, color, th in lines:
        t_px = max(1, int(round(th)))
        if kind == "brow":
            c = (int(pts[0] * 16), int(pts[1] * 16))
            cv2.ellipse(out, c, (int(190 * s * 16), int(58 * s * 16)), 0, 200, 340, color, t_px, cv2.LINE_AA, 4)
        else:
            p = np.round(pts * 16).astype(np.int32).reshape(-1, 1, 2)
            cv2.polylines(out, [p], False, color, t_px, cv2.LINE_AA, 4)
    return out


def frames(W, H, bar):
    Hc = H - 2 * bar
    sc = make_scene(W, Hc)
    n = int(round(DUR * FPS))
    for i in range(n):
        t = i / FPS
        frame = np.zeros((H, W, 3), np.uint8)
        content = render_content(sc, t)
        fade = min(1.0, t / FADE)
        if fade < 1:
            content = (content.astype(np.float32) * fade).astype(np.uint8)
        frame[bar:bar + Hc] = content
        yield t, frame


def ffmpeg_pipe(ff, W, H, args, out):
    cmd = [ff, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}",
           "-r", str(FPS), "-i", "-"] + args + [out]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE)


def main():
    os.makedirs(MEDIA, exist_ok=True)
    ff = find_ffmpeg()
    t0 = time.time()
    W, H, bar = 1280, 720, 110
    h264 = ffmpeg_pipe(ff, W, H, ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "20",
                                  "-g", "30", "-movflags", "+faststart"], os.path.join(MEDIA, "clip_h264.mp4"))
    vp9 = ffmpeg_pipe(ff, W, H, ["-c:v", "libvpx-vp9", "-pix_fmt", "yuv420p", "-b:v", "0", "-crf", "34",
                                 "-deadline", "good", "-cpu-used", "4", "-row-mt", "1", "-g", "30"],
                      os.path.join(MEDIA, "clip_vp9.webm"))
    mp4v = cv2.VideoWriter(os.path.join(MEDIA, "clip_mp4v.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    if not mp4v.isOpened():
        sys.exit("OpenCV could not open an mp4v writer.")
    for t, frame in frames(W, H, bar):
        h264.stdin.write(frame.tobytes())
        vp9.stdin.write(frame.tobytes())
        mp4v.write(frame)
        if abs(t - 1.5) < 1e-6:
            cv2.imwrite(os.path.join(MEDIA, "still.png"), frame)
    mp4v.release()
    for p in (h264, vp9):
        p.stdin.close()
        if p.wait() != 0:
            sys.exit("ffmpeg failed")

    # 1080p: render one 4 s loop, then repeat it to 60 s without re-encoding.
    W, H, bar = 1920, 1080, 165
    loop = os.path.join(MEDIA, "_loop_1080p_4s.mp4")
    p = ffmpeg_pipe(ff, W, H, ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "22",
                               "-g", "30", "-movflags", "+faststart"], loop)
    for _, frame in frames(W, H, bar):
        p.stdin.write(frame.tobytes())
    p.stdin.close()
    if p.wait() != 0:
        sys.exit("ffmpeg failed (1080p)")
    longp = os.path.join(MEDIA, "long_1080p_60s.mp4")
    subprocess.run([ff, "-y", "-loglevel", "error", "-stream_loop", "14", "-i", loop, "-c", "copy",
                    "-movflags", "+faststart", longp], check=True)
    os.remove(loop)

    print(f"made fixtures in {time.time() - t0:.1f} s:")
    for name in sorted(os.listdir(MEDIA)):
        path = os.path.join(MEDIA, name)
        if name.endswith(".png"):
            h, w = cv2.imread(path).shape[:2]
            print(f"  {name:22s} {os.path.getsize(path) / 1024:9.1f} KB  {w}x{h}  photo")
            continue
        cap = cv2.VideoCapture(path)
        n = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        fps = cap.get(cv2.CAP_PROP_FPS) or 0
        w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        cap.release()
        dur = f"{n / fps:.2f} s" if fps and n > 0 else "-"
        print(f"  {name:22s} {os.path.getsize(path) / 1024:9.1f} KB  {w}x{h}  {dur}")


if __name__ == "__main__":
    main()
