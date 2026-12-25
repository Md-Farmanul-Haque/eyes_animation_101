# ASCII Eyes

Turn a close-up video or photo into living, coloured text art.
First the letters sketch themselves in. Then the eyes blink and look around, all made of text.

**Try it:** https://md-farmanul-haque.github.io/eyes_animation_101/

- Works on phones and laptops, in the browser.
- Your video never leaves your device. Nothing is uploaded. Nothing is saved.
- There are no videos or photos in this repo. You bring your own.
- Free and open source (MIT).

There are two versions:

| | Web (`index.html`) | Desktop (`ascii_eyes.py`) |
|---|---|---|
| Where | any browser, GitHub Pages | your laptop, full screen |
| Input | video, photos (one or a slideshow), camera | video, photo, webcam |
| Romantic mode | heart, rose or circle outline, typed message, floating hearts | no |
| Save | Record (video), Save picture (PNG) | `--export` to an MP4 |

---

## 1. Use it in the browser

1. Open the link above (or open `index.html` on your computer).
2. Tap **Choose video or photos**, or drop files anywhere on the page, or tap **Use camera**.
   Pick several photos (or videos) at once and they play as a slideshow: each one sketches in, stays, then dissolves into the next.
3. Watch it sketch in. That's it.

The controls sit at the bottom. They hide after 3 seconds, so your screen stays clean. Move the mouse or tap to bring them back.

| Button | What it does |
|---|---|
| Open | pick another video or photo |
| Camera | use the front camera (mirrored) |
| Pause / Play | stop and start |
| Replay | sketch it in again from the start |
| Record | saves a video: the sketch-in plus one full play, then it stops and downloads by itself. A photo records the sketch-in plus 3 seconds (Romantic mode: plus the photo time). Several files record the whole slideshow once. With the camera, tap Stop when you're done. |
| Settings | the sliders below |
| Full screen | fill the whole screen |

**Settings**

| Setting | What it does | Default |
|---|---|---|
| Detail | how many letters across (50 to 280) | 160 (110 on phones) |
| Gamma | lower is brighter | 0.78 |
| Saturation | how strong the colours are | 1.45 |
| Contrast | how punchy it looks | 1.0 |
| Mood | Classic, or ♥ Romantic (see below) | Classic |
| Draw-in time | seconds for the sketch-in, up to 20. Longer is slower (0 = off) | 3.5 (Romantic: 9) |
| Video speed | slow motion for videos, 0.25× to normal | normal (Romantic: 0.5×) |
| Photo time | how long each photo stays in a slideshow | 4 s (Romantic: 7 s) |
| Frame | Fit screen, Reel 9:16 (1080×1920), Landscape 16:9 (1920×1080), Square (1080×1080) | Fit screen |
| Colour / Mono | real colours, or one warm colour | Colour |
| Fill frame | crops the picture so it fills the frame (use this for reels) | off |
| Save picture | saves a PNG of what you see | |
| Reset settings | back to the defaults | |

Your settings are remembered on your device (only the settings and your message, never your photos or videos).

**Keys:** Space pause · R replay · C colour/mono · F full screen · O open · H hide controls

### ♥ Romantic mode

Made to surprise someone you love. Turn it on with the **♥ Romantic mode** button on the start screen,
in Settings → Mood, or open the link with `?love` at the end:
https://md-farmanul-haque.github.io/eyes_animation_101/?love

- **Slow and graceful:** the sketch takes 9 seconds, videos play at half speed, and a still photo gently breathes and shimmers.
- **A shape that draws itself:** a **heart** (traced from the top in both halves at once, then it beats), a **rose**
  (petals, stem and leaves), or a **circle**. The picture blooms out from the middle inside the shape. A sparkle runs along the outline.
- **Your message** types itself out underneath. Write one line per photo, and each photo in a slideshow gets the next line.
- **Floating hearts** drift up slowly in the background (you can turn them off).
- **Record** saves the whole thing: one photo, one video, or the whole slideshow, then downloads it by itself.

Tips: close-up photos where the face fills the frame work best inside a heart. For a reel, set Frame to Reel 9:16
and turn on Fill frame, then tap Record. Add the song in Instagram.

---

## 2. Put it on GitHub and GitHub Pages (free)

You need a free GitHub account and a **public** repo. Free Pages only works on public repos.

**Push the code** (in a terminal, inside this folder):

```bash
git init                      # skip if the folder is already a git repo
git add .
git status                    # check: only code files, no videos or photos
git commit -m "ASCII Eyes: web + desktop"
git branch -M main
git remote add origin https://github.com/<your-username>/<repo-name>.git   # skip if already set
git push -u origin main
```

The first push asks you to sign in. Pick one:
- **Browser sign-in:** Git for Windows and Git on macOS usually open a GitHub sign-in window by themselves. Just log in.
- **Token:** on GitHub go to Settings → Developer settings → Personal access tokens, make one with the `repo` box ticked, and paste it when Git asks for a password.
- **GitHub CLI:** install `gh`, run `gh auth login`, then push again.
- **GitHub Desktop:** File → Add local repository → pick this folder → Publish.

**Turn on Pages**

1. On GitHub, open the repo, then **Settings → Pages**.
2. Under **Build and deployment**, set **Source** to **Deploy from a branch**.
3. Pick branch **main** and folder **/ (root)**, then **Save**.
4. Wait a minute or two (it can take up to 10). Your link is
   `https://<your-username>.github.io/<repo-name>/`, for this repo
   https://md-farmanul-haque.github.io/eyes_animation_101/

Pages uses https, which the camera needs. The empty `.nojekyll` file tells Pages to serve the files as they are.

---

## 3. Desktop version (fullscreen, like the reel)

You need Python 3.11 or newer.

**Windows (PowerShell or Command Prompt):**

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python ascii_eyes.py
```

(This calls the venv's Python directly, so you don't need `activate`, which PowerShell often blocks.
On Windows, use `.venv\Scripts\python` wherever this page says `python`.)

**macOS / Linux (Terminal):**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python ascii_eyes.py
```

With no file, a window opens: **drop a video or photo on it**, or press **O** to browse.
Drop another file any time to switch.

```bash
python ascii_eyes.py her_eyes.mp4                 # play full screen
python ascii_eyes.py her_eyes.mp4 --windowed      # play in a window
python ascii_eyes.py photo.jpg                    # photos work too
python ascii_eyes.py --webcam                     # live camera (--camera 1 for a second camera)
python ascii_eyes.py her_eyes.mp4 --music song.mp3   # play a song with it (your own file)
```

**Keys:** Esc or Q quit · Space pause · C colour/mono · R replay · O open a file

**All options**

| Option | What it does |
|---|---|
| `--windowed` | play in a window instead of full screen |
| `--fill` | crop the picture so it fills the whole frame |
| `--cols N` | letters across (default 160) |
| `--mono` | one warm colour instead of the video's colours |
| `--music FILE` | play a song while it plays on screen (not added to exports) |
| `--webcam` | use your camera |
| `--camera N` | which camera (default 0); also turns on `--webcam` |
| `--export OUT` | save a video instead of playing it |
| `--size WxH` | output size, like 1080x1920 (export default 1920x1080) |
| `--loops N` | how many plays of the clip to export (default 1) |

**Export a reel video**

```bash
python ascii_eyes.py her_eyes.mp4 --export reel.mp4 --size 1080x1920 --fill
python ascii_eyes.py her_eyes.mp4 --export wide.mp4 --size 1920x1080 --loops 2
python ascii_eyes.py photo.jpg --export photo.mp4 --size 1080x1080
```

The export has the 3.5 s sketch-in, then the clip (a photo stays for 3 s).
It reads the clip one frame at a time, so long clips don't fill your memory.
It tries the H.264 (`avc1`) codec first. If your computer can't do that, it uses `mp4v` and prints an ffmpeg
command that turns the file into H.264 for Instagram:

```bash
ffmpeg -i reel.mp4 -c:v libx264 -pix_fmt yuv420p -crf 18 -movflags +faststart reel_h264.mp4
```

On Windows the export uses Windows' own H.264 encoder. It runs at about playback speed (that keeps memory low)
and makes big files (about 60 Mbit/s at 1080p, so roughly 450 MB a minute). The same ffmpeg command shrinks it
to a fraction of that with no visible loss.

---

## 4. Make the reel

**Film it**
- Fill the frame with the eyes. Closer is better.
- Use soft, even light from the front, like a window. No harsh shadows.
- A plain, darker background looks best.
- Hold still (lean on something), or use a stand. Film 5 to 15 seconds.
- Blink and look around slowly. Slow moves read best as text.
- On iPhone, if the video won't open in Chrome on Windows, set **Settings → Camera → Formats → Most Compatible**, or use Safari.

**Make it**
1. Open the web page on your laptop (Chrome, Edge or Safari).
2. Open your clip.
3. **Settings → Frame → Reel 9:16**, and turn on **Fill frame**. Try **Mono** too.
4. Tap **Record**. It replays the sketch-in, records one full play, and downloads `ascii-eyes.mp4` by itself.
   (Or use the desktop export above.)
5. Send the file to your phone. In Instagram, make a Reel with it and **add the song inside Instagram**
   (for example "Dilruba"). Never put songs in this repo.

**Ask the person in the video before you post their face.**

---

## 5. How it works

1. **Look first.** It looks at frames spread through the clip (10 in the browser, about 48 on desktop)
   and keeps only tiny grey copies.
2. **Cut black bars.** Rows and columns that stay dark in every sample are cut off.
3. **One brightness range for the whole clip,** so the picture never flickers. Fade-to-black frames are skipped.
4. **Grid.** The picture is shrunk in two steps to one pixel per letter (160 across by default),
   keeping its shape.
5. **Letters.** Each cell picks a letter by brightness from a list of 70, from empty to dense.
   The list is sorted by how much ink each letter really has in your font.
6. **Colour.** Each letter takes its cell's colour, a bit more saturated, on a dark blue-black background.
7. **Sketch-in.** Edges arrive first, then bright parts, with a little randomness. Letters at the front
   flicker like they're being decoded. It waits until a fade-in from black has finished, then sketches that frame.
   Then the clip plays and loops.

The browser draws each row of letters in one go and tints them all at once, so it stays fast on phones.
The desktop version pre-draws every letter once and blends them with fast 8-bit OpenCV operations.

---

## 6. Tweaking

- In the browser, use **Settings**. **Reset settings** goes back to the defaults.
- On desktop, use the options above. The look numbers (gamma 0.78, saturation 1.45, 3.5 s sketch-in,
  background `#060810`, the 70-letter list) sit at the top of `ascii_eyes.py` and in the script part of
  `index.html`. Keep both the same if you change one.

---

## 7. Troubleshooting

| Problem | Fix |
|---|---|
| "This browser can't play that video" | Use an MP4 (H.264). iPhone HEVC `.mov` may not play in Chrome on Windows: set Camera → Formats → Most Compatible, or use Safari. Videos made by OpenCV's `mp4v` codec don't play in browsers: re-encode with the ffmpeg command above. |
| "That photo won't open here" | Use JPG or PNG. HEIC photos only open in Safari. |
| Camera doesn't work | It needs https (the GitHub Pages link) or a file opened on your computer. Allow camera access in the browser settings. |
| Record isn't available | Use your phone's screen recorder. The controls hide by themselves. |
| Firefox saves a `.webm` file | Firefox can't record MP4. Use Chrome, Edge or Safari for an MP4, or convert it: `ffmpeg -i ascii-eyes.webm -c:v libx264 -pix_fmt yuv420p ascii-eyes.mp4` |
| No full screen on iPhone | iPhone Safari has no full screen for pages. The controls hide by themselves, so the picture stays clean. Tip: Share → Add to Home Screen, then open it from there; that may hide Safari's bars. |
| `pip install pygame` fails | pygame has no ready-made install for Python 3.14+ yet. `requirements.txt` already picks `pygame-ce` there (same library, `import pygame` still works). If it still fails, run `pip install pygame-ce`. |
| macOS prints "Class SDL_... is implemented in both ..." | Harmless. OpenCV and pygame both include SDL. You can ignore it. |
| The O key's file browser doesn't open | It uses tkinter. Install Python from python.org (it includes tkinter), or just drop the file on the window. |
| Export says `mp4v` | Your OpenCV can't write H.264 here. Run the ffmpeg command it prints. (On Windows, OpenCV uses Windows' own H.264 encoder.) |

---

## 8. Run the tests

The tests make their own synthetic clip (drawn eyes, no real person), so no media is ever committed.
They need ffmpeg and Microsoft Edge or Google Chrome installed.

```bash
pip install -r tests/requirements-test.txt
python tests/make_test_clip.py     # makes test clips in tests/media (git ignores it)
python tests/test_desktop.py       # desktop + repo checks
python tests/test_web.py           # browser checks (headless Edge or Chrome)
python tests/test_love.py          # romantic mode checks (heart/rose/circle, message, slideshow, slow speed)
```

Screenshots and reports go to `tests/out` (also ignored by git).

---

## Files

```
index.html            web version (GitHub Pages serves this)
ascii_eyes.py         desktop version
requirements.txt      opencv-python, numpy, pygame
tests/                synthetic test clip maker + checks
.gitignore            blocks all videos, photos, songs, venv and caches
.nojekyll             tells GitHub Pages to serve files as they are
LICENSE               MIT
```

MIT License © 2026 Md Farmanul Haque. Written from scratch.
