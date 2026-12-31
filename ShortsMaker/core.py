"""Pipeline: download -> transcribe -> pick highlights -> render."""
import json, os, re, subprocess, sys, shutil, random, urllib.request
from pathlib import Path

APP = Path(sys.executable if getattr(sys, "frozen", False) else __file__).parent
os.environ["PATH"] = str(APP) + os.pathsep + os.environ["PATH"]
for d in Path(getattr(sys, "_MEIPASS", APP)).glob("nvidia/*/bin"):
    os.environ["PATH"] = str(d) + os.pathsep + os.environ["PATH"]
    if hasattr(os, "add_dll_directory"): os.add_dll_directory(str(d))
HOME = Path.home() / "ShortsMaker"
for n in ("projects", "music"): (HOME / n).mkdir(parents=True, exist_ok=True)
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)

def run(args, cwd=None):
    p = subprocess.run(args, cwd=cwd, capture_output=True, creationflags=NOWIN)
    if p.returncode: raise RuntimeError(p.stderr.decode(errors="ignore")[-1500:])
    return p.stdout

def llm(prompt):
    """Optional local LLM through Ollama. Returns parsed JSON or None."""
    try:
        body = json.dumps({"model": os.getenv("SHORTS_LLM", "llama3.1:8b"), "prompt": prompt,
                           "stream": False, "format": "json", "options": {"num_ctx": 8192}}).encode()
        req = urllib.request.Request("http://127.0.0.1:11434/api/generate", body,
                                     {"Content-Type": "application/json"})
        return json.loads(json.load(urllib.request.urlopen(req, timeout=300))["response"])
    except Exception:
        return None

def download(url, height, log):
    import yt_dlp
    opts = {"quiet": True, "noprogress": True, "noplaylist": True, "merge_output_format": "mp4",
            "format": f"bv*[height<={height}]+ba/b[height<={height}]"}
    with yt_dlp.YoutubeDL(opts) as y:
        info = y.extract_info(url, download=False)
        folder = HOME / "projects" / info["id"]
        folder.mkdir(exist_ok=True)
        y.params["outtmpl"] = {"default": str(folder / "source.%(ext)s")}
        log("Downloading " + info["title"])
        y.download([url])
    return folder, info["title"]

def transcribe(src, log):
    from faster_whisper import WhisperModel
    def go(device, kind, model):
        segs, info = WhisperModel(model, device=device, compute_type=kind).transcribe(
            str(src), word_timestamps=True, vad_filter=True)
        out = []
        for s in segs:
            out.append({"start": s.start, "end": s.end, "text": s.text.strip(),
                        "words": [[w.start, w.end, w.word.strip()] for w in s.words or []]})
            log(f"Transcribed to {int(s.end)}s")
        return out, info.language
    try: return go("cuda", "int8_float16", "large-v3-turbo")
    except Exception as e:
        log(f"GPU unavailable ({e}); using CPU")
        return go("cpu", "int8", "small")

def highlights(src, segs, count, log):
    import numpy as np
    pcm = np.frombuffer(run(["ffmpeg", "-v", "error", "-i", str(src), "-ac", "1", "-ar", "8000",
                             "-f", "s16le", "-"]), np.int16).astype(np.float32)
    loud = float(np.sqrt(np.mean(pcm ** 2))) + 1
    cands = []
    for i, s in enumerate(segs):
        j = i
        while j + 1 < len(segs) and segs[j]["end"] - s["start"] < 35: j += 1
        a, b = s["start"], min(segs[j]["end"], s["start"] + 60)
        if b - a < 30: continue
        text = " ".join(x["text"] for x in segs[i:j + 1])
        part = pcm[int(a * 8000):int(b * 8000)]
        score = (float(np.sqrt(np.mean(part ** 2))) / loud * 3 + len(text.split()) / (b - a)
                 + 0.4 * len(re.findall(r"[!?]", text))
                 + len(re.findall(r"(?i)\b(wow|insane|crazy|secret|never|best|worst|omg|win)\b", text)))
        cands.append({"start": a, "end": b, "score": score, "text": text})
    picked = []
    for c in sorted(cands, key=lambda c: -c["score"]):
        if all(c["end"] <= p["start"] or c["start"] >= p["end"] for p in picked):
            picked.append(c)
        if count and len(picked) >= count: break
    for n, c in enumerate(picked):
        log(f"Writing title {n + 1}/{len(picked)}")
        meta = llm("Return JSON with keys hook (max 8 words), title, hashtags (string) for this "
                   "short video, in the transcript's language:\n" + c["text"][:3000]) or {}
        first = " ".join(c["text"].split()[:8])
        c.update(hook=str(meta.get("hook") or first), title=str(meta.get("title") or first),
                 hashtags=str(meta.get("hashtags") or "#shorts #reels #viral"))
    return picked

def find_face(src, a, b):
    import cv2
    cap = cv2.VideoCapture(str(src))
    det = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    found, W, H = [], cap.get(3), cap.get(4)
    for k in range(12):
        cap.set(cv2.CAP_PROP_POS_MSEC, (a + (b - a) * k / 12) * 1000)
        ok, fr = cap.read()
        if not ok: continue
        faces = det.detectMultiScale(cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY), 1.1, 6, minSize=(40, 40))
        if len(faces): found.append(max(faces, key=lambda f: f[2]))
    cap.release()
    if len(found) < 3: return None
    x, y, w, h = sorted(found, key=lambda f: f[0])[len(found) // 2]
    cx, cy = (x + w / 2) / W, (y + h / 2) / H
    cam = w / W < 0.18 and (cx < 0.3 or cx > 0.7)
    return {"cx": float(cx), "cy": float(cy), "w": float(w / W), "cam": bool(cam)}

def stamp(t):
    t = max(t, 0)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02}:{t % 60:05.2f}"

def captions(path, spec, segs):
    a, b, lines, lang = spec["start"], spec["end"], [], spec["lang"]
    inside = [s for s in segs if s["end"] > a and s["start"] < b]
    if lang != "original":
        res = llm(f"Translate each string into {lang}. Return JSON {{\"t\": [...]}} with the same "
                  "number of items:\n" + json.dumps([s["text"] for s in inside], ensure_ascii=False))
        if not res or len(res.get("t", [])) != len(inside):
            raise RuntimeError("Translation failed. Start Ollama, or try again.")
        inside = [{"words": [[s["start"] + i * (s["end"] - s["start"]) / len(t.split()),
                              s["start"] + (i + 1) * (s["end"] - s["start"]) / len(t.split()), w]
                             for i, w in enumerate(t.split())]} for s, t in zip(inside, res["t"]) if t.strip()]
    words = [w for s in inside for w in s["words"] if a <= w[0] < b]
    for i in range(0, len(words), 3):
        group = words[i:i + 3]
        for k, w in enumerate(group):
            end = group[k + 1][0] if k + 1 < len(group) else w[1]
            text = " ".join(f"{{\\c{spec['color']}}}{g[2]}{{\\c&HFFFFFF&}}" if g is w else g[2] for g in group)
            pop = "{\\fscx85\\fscy85\\t(0,120,\\fscx100\\fscy100)}" if k == 0 else ""
            lines.append(f"Dialogue: 0,{stamp(w[0] - a)},{stamp(end - a)},C,{pop}{text}")
    hook = spec["hook"].replace("{", "").replace("}", "").replace("\n", " ")
    lines.append(f"Dialogue: 1,0:00:00.00,0:00:03.00,H,{{\\fad(100,300)}}{hook}")
    path.write_text(f"""[Script Info]
PlayResX: 1080
PlayResY: 1920
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,OutlineColour,Bold,Outline,Alignment,MarginL,MarginR,MarginV
Style: C,Arial,{spec['size']},&H00FFFFFF,&H00000000,1,6,2,60,60,420
Style: H,Arial,76,&H0000FFFF,&H00000000,1,7,8,60,60,160
[Events]
Format: Layer,Start,End,Style,Text
""" + "\n".join(lines), encoding="utf-8-sig")

def new_spec(c):
    return dict(c, zoom=0.06, cinematic=False, game=0.65, size=90, color="&H00FFFF&", lang="original",
                captions=True, music=0.12, sfx=True)

def render(folder, spec, segs, name, uhd, log):
    src = next(folder.glob("source.*"))
    W, H, d = (2160, 3840) if uhd else (1080, 1920), None, spec["end"] - spec["start"]
    W, H = W
    face = find_face(src, spec["start"], spec["end"])
    fill = lambda w, h: f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
    if face and face["cam"]:
        gh = int(H * spec["game"]) // 2 * 2
        cw = min(face["w"] * 2.6, 1)
        x, y = [max(0, min(face[k] - cw / 2, 1 - cw)) for k in ("cx", "cy")]
        v = (f"[0:v]split[a][b];[a]crop=iw*{cw}:ih*{cw}:iw*{x}:ih*{y},{fill(W, H - gh)}[t];"
             f"[b]{fill(W, gh)}[g];[t][g]vstack")
    else:
        cx = face["cx"] if face else 0.5
        v = f"[0:v]scale=-2:{H},crop={W}:{H}:max(0\\,min(iw*{cx}-{W//2}\\,iw-{W})):0"
    v += (f",setsar=1,fps=30,zoompan=z='1+{spec['zoom']}*lt(mod(on/30,7),2.5)':d=1:"
          f"x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':s={W}x{H}:fps=30")
    if spec["cinematic"]:
        v += f",eq=contrast=1.12:saturation=0.9,vignette,drawbox=h={H//14}:t=fill,drawbox=y={H - H//14}:h={H//14}:t=fill"
    v += f",fade=in:d=0.3:color=white,fade=out:st={d - 0.4}:d=0.4"
    if spec["captions"]:
        captions(folder / f"{name}.ass", spec, segs)
        v += f",ass={name}.ass"
    args = ["ffmpeg", "-y", "-ss", str(spec["start"]), "-t", str(d), "-i", src.name]
    audio, mix, n = "[0:a]anull[a0];", "[a0]", 1
    tracks = [p for p in (HOME / "music").iterdir() if p.suffix.lower() in (".mp3", ".wav", ".m4a")]
    if tracks and spec["music"]:
        args += ["-stream_loop", "-1", "-i", str(random.Random(name).choice(tracks))]
        audio += f"[{n}:a]volume={spec['music']}[m];"; mix += "[m]"; n += 1
    if spec["sfx"]:
        args += ["-f", "lavfi", "-i", "anoisesrc=d=0.5:a=0.25"]
        audio += f"[{n}:a]bandpass=f=1200,afade=in:d=0.3,afade=out:st=0.3:d=0.2[s];"; mix += "[s]"; n += 1
    audio += f"{mix}amix=inputs={n}:duration=first:normalize=0,loudnorm,aresample=48000[aout]"
    base = args + ["-filter_complex", v + "[vout];" + audio, "-map", "[vout]", "-map", "[aout]",
                   "-t", str(d), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"]
    log(f"Rendering {name}")
    try: run(base + ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "20", "-b:v", "0", name + ".mp4"], folder)
    except RuntimeError: run(base + ["-c:v", "libx264", "-crf", "19", name + ".mp4"], folder)
    return folder / f"{name}.mp4"
