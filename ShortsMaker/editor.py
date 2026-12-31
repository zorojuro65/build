"""Text prompt -> changes to a clip spec. Add new commands to RULES."""
import re, json
from core import llm

COLORS = {"yellow": "&H00FFFF&", "green": "&H00FF00&", "red": "&H0000FF&", "blue": "&HFF8800&", "pink": "&HCC66FF&"}
LIMITS = {"zoom": (0, .4), "game": (.5, .8), "size": (50, 140), "music": (0, 1)}
RULES = [
    (r"(remove|no|stop).*zoom", lambda s: {"zoom": 0}),
    (r"zoom", lambda s: {"zoom": s["zoom"] + .08}),
    (r"cinematic", lambda s: {"cinematic": True}),
    (r"gameplay.*(big|larg|more)", lambda s: {"game": s["game"] + .05}),
    (r"(gameplay.*small|face.*(big|larg))", lambda s: {"game": s["game"] - .05}),
    (r"(remove|no|hide).*caption", lambda s: {"captions": False}),
    (r"(big|larg).*caption|caption.*(big|larg)", lambda s: {"size": s["size"] + 15, "captions": True}),
    (r"change.*caption", lambda s: {"captions": True, "color": list(COLORS.values())[
        (list(COLORS.values()).index(s["color"]) + 1) % len(COLORS)]}),
    (r"(remove|no).*music", lambda s: {"music": 0}),
    (r"(louder|more).*music", lambda s: {"music": s["music"] + .08}),
    (r"(remove|no).*(sound effect|sfx)", lambda s: {"sfx": False}),
]

def apply(spec, prompt):
    p, new = prompt.lower(), dict(spec)
    for part in re.split(r",| and |;", p):
        for pattern, change in RULES:
            if re.search(pattern, part):
                new.update(change(new)); break
        for name, code in COLORS.items():
            if name in part: new["color"] = code
        m = re.search(r"translate.*?(?:to|into) (\w+)", part)
        if m: new["lang"] = m.group(1).title()
    if new == spec:
        keys = {k: spec[k] for k in ("zoom", "cinematic", "game", "size", "captions", "music", "sfx", "lang", "hook")}
        res = llm(f"Video settings: {json.dumps(keys)}\nRequest: {prompt}\nReturn JSON with only the changed keys.") or {}
        new.update({k: v for k, v in res.items() if k in keys and isinstance(v, type(keys[k]))})
    for k, (lo, hi) in LIMITS.items(): new[k] = max(lo, min(new[k], hi))
    if new == spec: raise ValueError("I couldn't apply that edit. Try 'add zoom' or start Ollama.")
    return new
