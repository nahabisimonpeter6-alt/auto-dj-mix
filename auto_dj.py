#!/usr/bin/env python3
"""Auto DJ: offline automatic mixer for Ubuntu."""
import math, os, queue, random, subprocess, sys, tempfile, threading
import numpy as np

SR, FPS = 44100, 30
AUDIO = (".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac")
VIDEO = (".mp4", ".mkv", ".mov", ".webm", ".avi")
FX = ["horn", "scratch", "riser", "echo", "none"]

def run(cmd, data=None):
    p = subprocess.run(cmd, input=data, capture_output=True)
    if p.returncode:
        raise RuntimeError(p.stderr.decode(errors="replace")[-800:])
    return p.stdout

def decode(path, extra=()):
    raw = run(["ffmpeg", "-v", "error", "-i", path, "-vn", *extra,
               "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"])
    return np.frombuffer(raw, np.float32).reshape(-1, 2).copy()

def beats(a):
    """Return (bpm, first beat in seconds)."""
    hop = 512
    m = a[:SR * 120].mean(1)
    n = len(m) // hop
    if n < 400:
        return 120.0, 0.0
    e = np.sqrt((m[:n * hop].reshape(n, hop) ** 2).mean(1))
    on = np.maximum(np.diff(e, prepend=e[0]), 0)
    rate = SR / hop
    bpms = np.arange(80, 160.1, 0.5)
    t = np.arange(n) / rate
    score = [abs(np.sum(on * np.exp(-2j * np.pi * b / 60 * t))) for b in bpms]
    bpm = float(bpms[int(np.argmax(score))])
    phase = np.angle(np.sum(on * np.exp(-2j * np.pi * bpm / 60 * t)))
    return bpm, float((-phase / (2 * np.pi)) % 1 * 60 / bpm)

def tone(freqs, sec):
    t = np.arange(int(SR * sec)) / SR
    w = sum(2 * ((f * t) % 1) - 1 for f in freqs) / len(freqs)
    w *= np.minimum(1, t * 50) * np.minimum(1, (sec - t) * 10)
    return np.repeat(w[:, None], 2, 1).astype(np.float32)

def add(dst, src, at, gain):
    at = max(0, at)
    n = min(len(src), len(dst) - at)
    if n > 0:
        dst[at:at + n] += src[:n] * gain

def effect(seg, name, beat, x):
    """Apply an effect just after the transition."""
    b = int(beat * SR)
    if name == "horn":
        h = tone((440, 554, 659), 0.28)
        for k in range(3):
            add(seg, h, x + k * int(0.33 * SR), 0.35)
    elif name == "scratch" and x + 4 * b < len(seg):
        src = seg[x:x + b].copy()
        u = np.linspace(0, 1, 2 * b)
        pos = ((b - 1) * np.abs(np.sin(u * np.pi * 4))).astype(int)
        seg[x:x + 2 * b] = src[pos]
    elif name == "riser":
        n = 8 * b
        noise = np.random.uniform(-1, 1, (n, 2)).astype(np.float32)
        add(seg, noise * (np.linspace(0, 1, n) ** 3)[:, None], x - n, 0.2)
    elif name == "echo":
        src = seg[max(0, x - b):x].copy()
        for k in range(1, 5):
            add(seg, src, x + (k - 1) * b, 0.5 ** k)

def lowcut(a):
    f = np.fft.rfft(a, axis=0)
    f[:int(200 * len(a) / SR)] = 0
    return np.fft.irfft(f, len(a), axis=0).astype(np.float32)

def scan(folder):
    files = sorted(os.path.join(folder, f) for f in os.listdir(folder)
                   if f.lower().endswith(AUDIO + VIDEO))
    if not files:
        raise RuntimeError("No audio or video files in that folder.")
    random.shuffle(files)
    return [[f, FX[i % 4]] for i, f in enumerate(files)]

def has_video(path):
    return path.lower().endswith(VIDEO) and bool(run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=index", "-of", "csv=p=0", path]).strip())

def render(plan, out, minutes, clip=90, template="", tag="", report=print):
    if not plan or minutes <= 0 or clip < 30:
        raise RuntimeError("Need songs, minutes above 0 and clips of 30s or more.")
    target = int(minutes * 60 * SR)
    drop = decode(tag) if tag else None
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(out))) as tmp:
        mix = os.path.join(tmp, "mix.raw")
        parts, tail, done, i, bpm0, cache = [], None, 0, 0, None, {}
        with open(mix, "wb") as f:
            while done < target:
                path, fx = plan[i % len(plan)]
                report(("track", i % len(plan), done / target, os.path.basename(path), fx))
                if path not in cache:
                    a = decode(path)
                    cache[path] = (*beats(a), len(a) / SR)
                bpm, first, dur = cache[path]
                bpm0 = bpm0 or bpm
                rate = bpm0 / bpm
                if not 0.85 <= rate <= 1.18:
                    rate = 1.0  # too far apart: keep natural speed
                beat = 60 / (bpm * rate)
                skip = max(0, min(dur * 0.15, dur - clip * rate))
                start = first + math.ceil(max(0, skip - first) * bpm / 60) * 60 / bpm
                if dur - start < 20:
                    start = 0.0
                seg = decode(path, ["-ss", str(start), "-t", str(clip * rate),
                                    "-af", "atempo=%.4f" % rate])
                if len(seg) < SR * 10:
                    raise RuntimeError("Song is too short: " + path)
                seg *= 0.16 / max(float(np.sqrt((seg ** 2).mean())), 0.02)
                x = min(int(16 * beat * SR), len(seg) // 3)
                if tail is not None:
                    x = min(x, len(tail))
                    r = np.linspace(0, 1, x, dtype=np.float32)[:, None]
                    old = tail[-x:] * (1 - r) + lowcut(tail[-x:]) * r
                    f.write(np.clip(tail[:-x], -1, 1).tobytes())
                    done += len(tail) - x
                    seg[:x] = seg[:x] * np.sin(r * np.pi / 2) + old * np.cos(r * np.pi / 2)
                    effect(seg, fx, beat, x)
                if drop is not None and i % 3 == 0:
                    add(seg, drop, x, 0.9)
                last = done + len(seg) - x >= target
                length = len(seg) if last else len(seg) - x
                parts.append((path, start, rate, done, done + length))
                if last:
                    f.write(np.clip(seg, -1, 1).tobytes())
                    done += len(seg)
                    break
                tail = seg
                i += 1

        names = []
        for k, (path, start, rate, a, b) in enumerate(parts):
            report(("video", k % len(plan), k / len(parts), os.path.basename(path), ""))
            frames = round(b * FPS / SR) - round(a * FPS / SR)
            if template:
                src = ["-stream_loop", "-1", "-i", template]
                rate = 1.0
            elif has_video(path):
                src = ["-ss", str(start), "-i", path]
            else:
                src = ["-f", "lavfi", "-i", "color=c=0x14002b:s=1920x1080"]
                rate = 1.0
            vf = ("setpts=(PTS-STARTPTS)/%.4f,scale=1920:1080:force_original_aspect_ratio=decrease,"
                  "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=%d,"
                  "tpad=stop_mode=clone:stop=-1,fade=in:d=0.5,format=yuv420p" % (rate, FPS))
            name = "v%04d.mp4" % k
            run(["ffmpeg", "-v", "error", *src, "-an", "-vf", vf, "-frames:v", str(frames),
                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", os.path.join(tmp, name)])
            names.append("file '%s'\n" % name)
        listing = os.path.join(tmp, "list.txt")
        with open(listing, "w") as f:
            f.writelines(names)
        report(("finish", 0, 0.99, "Joining audio and video", ""))
        run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", listing,
             "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", mix, "-map", "0:v", "-map", "1:a",
             "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-shortest",
             "-movflags", "+faststart", out])

def gui():
    import tkinter as tk
    from tkinter import filedialog as fd
    root = tk.Tk()
    root.title("Auto DJ")
    q, plan = queue.Queue(), []
    state = {"busy": False, "angle": 0.0, "fade": 0.0, "side": 0, "names": ["", ""]}
    v = {k: tk.StringVar() for k in ("Music folder", "Template video", "DJ tag sound", "Save as")}
    v["Mix minutes"] = tk.StringVar(value="60")
    v["Seconds per song"] = tk.StringVar(value="90")
    cv = tk.Canvas(root, width=600, height=230, bg="#111")
    cv.grid(row=0, column=0, columnspan=3)
    for r, (label, var) in enumerate(v.items(), 1):
        tk.Label(root, text=label).grid(row=r, column=0, sticky="w")
        tk.Entry(root, textvariable=var, width=50).grid(row=r, column=1, sticky="we")
        if r <= 4:
            pick = (fd.askdirectory if r == 1 else
                    (lambda: fd.asksaveasfilename(defaultextension=".mp4")) if r == 4
                    else fd.askopenfilename)
            tk.Button(root, text="Browse",
                      command=lambda p=pick, s=var: s.set(p() or s.get())).grid(row=r, column=2)
    box = tk.Listbox(root, height=8)
    box.grid(row=7, column=0, columnspan=3, sticky="we")
    status = tk.Label(root, text="1. Load songs  2. Arrange  3. Render")
    status.grid(row=9, column=0, columnspan=3)

    def show(sel=None):
        box.delete(0, "end")
        for p, fx in plan:
            box.insert("end", "%s   [%s]" % (os.path.basename(p), fx))
        if sel is not None:
            box.selection_set(sel)

    def load():
        try:
            plan[:] = scan(v["Music folder"].get())
            show()
        except Exception as e:
            status.config(text=str(e))

    def move(step):
        s = box.curselection()
        if s and 0 <= s[0] + step < len(plan):
            a, b = s[0], s[0] + step
            plan[a], plan[b] = plan[b], plan[a]
            show(b)

    def cycle():
        s = box.curselection()
        if s:
            plan[s[0]][1] = FX[(FX.index(plan[s[0]][1]) + 1) % len(FX)]
            show(s[0])

    def work(args):
        try:
            render(*args, report=q.put)
            q.put(("done", 0, 1, "Done! Your video is saved.", ""))
        except Exception as e:
            q.put(("error", 0, 0, "Error: " + str(e), ""))

    def start():
        try:
            if not plan or not v["Save as"].get():
                raise ValueError("Load songs and choose where to save.")
            args = ([p[:] for p in plan], v["Save as"].get(), float(v["Mix minutes"].get()),
                    float(v["Seconds per song"].get()), v["Template video"].get(),
                    v["DJ tag sound"].get())
        except ValueError as e:
            status.config(text=str(e))
            return
        state["busy"] = True
        go.config(state="disabled")
        threading.Thread(target=work, args=(args,), daemon=True).start()

    bar = tk.Frame(root)
    bar.grid(row=8, column=0, columnspan=3)
    for text, cmd in (("Load songs", load), ("Up", lambda: move(-1)),
                      ("Down", lambda: move(1)), ("Change effect", cycle)):
        tk.Button(bar, text=text, command=cmd).pack(side="left")
    go = tk.Button(bar, text="RENDER", command=start)
    go.pack(side="left")

    def tick():
        while not q.empty():
            kind, idx, frac, name, fx = q.get()
            status.config(text="%s %d%%: %s %s" % (kind, frac * 100, name, fx))
            if kind in ("track", "video"):
                state["side"] = 1 - state["side"]
                state["names"][state["side"]] = name[:28]
                box.selection_clear(0, "end")
                box.selection_set(idx)
                box.see(idx)
            else:
                state["busy"] = False
                go.config(state="normal")
        if state["busy"]:
            state["angle"] += 0.25
            state["fade"] += (state["side"] - state["fade"]) * 0.1
        cv.delete("all")
        for d, x in enumerate((140, 460)):
            cv.create_oval(x - 80, 15, x + 80, 175, fill="#222", outline="#0ff" if d == state["side"] else "#555", width=3)
            cv.create_oval(x - 25, 70, x + 25, 120, fill="#e0007a")
            a = state["angle"] + d
            cv.create_line(x, 95, x + 75 * math.cos(a), 95 + 75 * math.sin(a), fill="white", width=3)
            cv.create_text(x, 188, text=state["names"][d], fill="white")
        for k in range(12):
            h = random.randint(5, 90) if state["busy"] else 5
            cv.create_rectangle(245 + k * 9, 150 - h, 251 + k * 9, 150, fill="#0f8")
        cv.create_line(200, 213, 400, 213, fill="#777", width=4)
        cx = 200 + 200 * state["fade"]
        cv.create_rectangle(cx - 8, 202, cx + 8, 224, fill="#ddd")
        root.after(50, tick)

    tick()
    root.mainloop()

if __name__ == "__main__":
    if len(sys.argv) >= 5 and sys.argv[1] == "--cli":
        render(scan(sys.argv[2]), sys.argv[3], float(sys.argv[4]), 40)
    else:
        gui()
