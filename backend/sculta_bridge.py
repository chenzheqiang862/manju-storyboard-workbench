"""Optional external Sculta CLI; bounded data-to-geometry adapter, not an embedded engine."""
import base64
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time

from backend.production import _model, MAX_MODEL_BYTES

SHAPES = ("box", "wall", "table", "chair", "pillar", "sphere", "door", "window", "shelf", "counter", "lantern")
PRESETS = ("auto", "study", "office", "tavern", "street", "room", "prop")
COLORS = {"wood": (.47, .29, .16), "stone": (.62, .64, .66), "cream": (.82, .76, .64),
          "dark": (.24, .30, .35), "red": (.70, .24, .17), "glass": (.52, .72, .80),
          "gold": (.80, .65, .29), "green": (.40, .59, .36)}
MAX_PARTS = 20


def number(x, label, lo, hi):
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or not lo <= x <= hi:
        raise ValueError(f"{label} must be between {lo} and {hi}")
    return round(float(x), 4)


def label(x, limit=100):
    if not isinstance(x, str) or not x.strip() or len(x) > limit or any(ord(c) < 32 for c in x):
        raise ValueError("Invalid name")
    return x.strip()


def validate_plan(raw):
    """Only bounded, declarative parameters cross the engine boundary."""
    if not isinstance(raw, dict) or not isinstance(raw.get("room"), dict):
        raise ValueError("Expected room and components")
    room = raw["room"]
    w, d = number(room.get("width"), "room width", 2, 20), number(room.get("depth"), "room depth", 2, 20)
    parts = raw.get("components")
    if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PARTS:
        raise ValueError("Provide 1–20 components")
    clean = []
    for p in parts:
        if not isinstance(p, dict):
            raise ValueError("Invalid component")
        shape, color = p.get("shape"), p.get("color")
        if shape not in SHAPES or color not in COLORS:
            raise ValueError("Unknown component shape or color")
        clean.append({"name": label(p.get("name")), "shape": shape, "color": color,
                      "x": number(p.get("x"), "x", 0, w), "y": number(p.get("y"), "y", 0, d),
                      "elevation": number(p.get("elevation", 0), "elevation", 0, 12),
                      "width": number(p.get("width"), "width", .05, 20),
                      "depth": number(p.get("depth"), "depth", .05, 20),
                      "height": number(p.get("height"), "height", .05, 12),
                      "angle": number(p.get("angle", 90), "angle", -360, 360)})
    return {"name": label(raw.get("name", "Scene")), "room": {"width": w, "depth": d}, "components": clean}


def offline_plan(description, preset="auto", width=12, depth=8, height=3):
    """Repeatable offline layouts; AI plan is an explicit separate option."""
    if not isinstance(description, str) or len(description) > 3000 or preset not in PRESETS:
        raise ValueError("Invalid description or preset")
    w, d, h = number(width, "width", 2, 20), number(depth, "depth", 2, 20), number(height, "height", 2, 12)
    desc = description.lower()
    if preset == "auto":
        preset = next((key for key, words in (
            ("study", ("御书房", "宫殿", "书房", "palace", "study")),
            ("office", ("面试", "办公室", "会议", "office", "interview")),
            ("tavern", ("酒楼", "茶馆", "客栈", "tavern", "tea house")),
            ("street", ("街道", "巷", "street", "alley")),
            ("prop", ("道具", "prop", "家具")),
        ) if any(word in desc for word in words)), "room")
    names = {"study": "古代御书房", "office": "现代面试间", "tavern": "茶馆 / 酒楼", "street": "街道", "room": "通用室内", "prop": "独立道具"}
    parts = []
    def add(name, shape, color, x, y, a, b, z, angle=90, elevation=0):
        parts.append(dict(name=name, shape=shape, color=color, x=x, y=y, width=a, depth=b, height=z, angle=angle,elevation=elevation))
    if preset == "prop":
        chosen = next((s for s, words in (("chair", ("椅", "chair")), ("shelf", ("架", "柜", "shelf")),
                       ("lantern", ("灯", "lantern")), ("pillar", ("柱", "pillar")), ("table", ("桌", "案", "table"))) if any(k in desc for k in words)), "box")
        add("独立道具", chosen, "wood", w/2, d/2, min(w*.4, 1.6), min(d*.4, .8), min(h, 1.3))
    else:
        # Open front, so coverage cameras can see into the set.
        if preset != "street":
            # Back wall is composed around true door/window openings.
            dx,dw,dh=w*.18,min(1.2,w*.28),min(2.2,h-.08)
            wx,ww,wh=w*.74,min(2.2,w*.36),min(1.6,h-.8)
            sill=min(.8,(h-wh)*.6)
            for i,(left,right) in enumerate(((0,dx-dw/2),(dx+dw/2,wx-ww/2),(wx+ww/2,w))):
                if right-left>=.05:add("后墙分段 "+str(i+1),"wall","cream",(left+right)/2,.12,right-left,.22,h)
            add("门上过梁","wall","cream",dx,.12,dw,.22,h-dh,elevation=dh)
            add("窗下墙","wall","cream",wx,.12,ww,.22,sill)
            if h-wh-sill>=.05:add("窗上墙","wall","cream",wx,.12,ww,.22,h-wh-sill,elevation=sill+wh)
            add("左侧墙", "wall", "stone", .12, d/2, .22, d, h)
            add("右侧墙", "wall", "stone", w-.12, d/2, .22, d, h)
            add("门框", "door", "wood", dx, .12, dw, .22, dh)
            add("窗框", "window", "glass", wx, .12, ww, .22, wh,elevation=sill)
        if preset in ("study", "office", "room"):
            add("主桌 / 御案" if preset=="study" else "主桌", "table", "wood", w*.52, d*.34, min(2.2,w*.42), min(1.1,d*.3), .84)
            add("主人座椅", "chair", "dark", w*.52, d*.18, .58, .58, 1.15)
            add("客人座椅", "chair", "wood", w*.52, d*.52, .55, .55, 1.05, -90)
            add("靠墙书架", "shelf", "wood", w*.18, d*.28, min(1.4,w*.25), .42, min(2.0,h))
            if preset=="study":
                add("宫灯", "lantern", "red", w*.80, d*.36, .45, .45, 1.6)
                add("立柱", "pillar", "red", w*.17, d*.72, .38, .38, h)
        elif preset == "tavern":
            add("柜台", "counter", "wood", w*.45, d*.18, min(3,w*.55), .7, 1.05)
            for i in (.28,.72):
                add("客桌", "table", "wood", w*i, d*.52, min(1.6,w*.3), .85, .8)
                add("客椅", "chair", "wood", w*i, d*.72, .5,.5,1, -90)
            add("酒架", "shelf", "wood", w*.75, d*.12, min(1.6,w*.3), .5, min(2,h))
        elif preset == "street":
            for i in (.2,.5,.8):
                add("左侧建筑", "box", "stone", w*.13, d*i, w*.23, min(d*.26, 3), h)
                add("右侧建筑", "box", "cream", w*.87, d*i, w*.23, min(d*.26,3), h)
            add("街灯", "pillar", "dark", w*.25, d*.62, .18,.18,min(3,h))
    return validate_plan({"name": names[preset], "room": {"width": w, "depth": d}, "components": parts})


def ai_plan(llm, description, width, depth, height):
    """Model returns JSON parameters only; never execute model-authored DSL or shell."""
    if not isinstance(description, str) or not description.strip() or len(description)>3000:
        raise ValueError("Enter a scene description (max 3000 characters)")
    w, d, h = number(width,"width",2,20), number(depth,"depth",2,20), number(height,"height",2,12)
    prompt = ("Create a geometric film set blueprint. Return only JSON with keys name, room {width,depth}, "
              "components [{name,shape,color,x,y,width,depth,height,angle,elevation}]. Room and dimensions in metres; "
              "x/y on floor, all positive, angle 90 = unrotated, front of the room open for filming. "
              "Use 1 to 20 independently movable components; no actor models. "
              f"Allowed shapes: {', '.join(SHAPES)}. Allowed colors: {', '.join(COLORS)}. "
              "Component width/depth .05–20, height .05–12, elevation (base above floor) 0–12, x/y inside room. "
              "Do not return code, commands, URLs or paths.")
    result, _ = llm.chat_json(prompt, f"Requested room: {w} x {d} m, wall height {h} m. Description:\n{description}")
    return validate_plan(result)


def sculta_script(part):
    """Compile validated parameters to an original Sculta-Pipe script, no arbitrary identifiers."""
    shape, color = part["shape"], part["color"]
    w, d, h = (part[k] for k in ("width","depth","height"))
    w, d, h = [number(x,"dimension",.05,20) for x in (w,d,h)]
    def n(x): return format(x, ".6g")
    def box(a,b,c,x=0,y=0,z=None):
        return f"box({n(a)}, {n(b)}, {n(c)}, at=({n(x)}, {n(y)}, {n(c/2 if z is None else z)}))"
    def mat(rgb):
        return " | mat(\"finish\", color=(" + ", ".join(n(x) for x in rgb) + "), roughness=0.76)"
    rgb = COLORS[color]
    solids = []
    if shape in ("table","chair"):
        top = h*.88 if shape=="table" else h*.45
        thick = h*.12 if shape=="table" else h*.08
        solids.append(box(w,d,thick,z=top+thick/2))
        for x in (-w*.41,w*.41):
            for y in (-d*.41,d*.41): solids.append(box(w*.12,d*.12,top,x,y))
        if shape=="chair":
            solids.append(box(w,d*.15,h*.47,y=d*.425,z=h*.765))
    elif shape in ("door","window"):
        t = min(w,h)*.10
        solids += [box(t,d,h,x=-w/2+t/2),box(t,d,h,x=w/2-t/2),
                   box(w,d,t,z=h-t/2)]
        if shape=="window":
            solids += [box(w,d,t),box(t,d,h)]
    elif shape=="shelf":
        t=min(w,h)*.065
        solids += [box(t,d,h,x=-w/2+t/2),box(t,d,h,x=w/2-t/2)]
        for f in (.03,.34,.65,.97): solids.append(box(w,d,t,z=h*f if f>.03 else t/2))
    elif shape=="pillar":
        solids.append(f"cyl({n(min(w,d)/2)}, {n(h)}, z0=0, segs=24)")
    elif shape=="sphere":
        solids.append(f"sphere({n(min(w,d,h)/2)}, at=(0, 0, {n(min(w,d,h)/2)}))")
    elif shape=="lantern":
        solids += [box(w*.2,d*.2,h*.65),box(w,d,h*.29,z=h*.795),box(w*.9,d*.9,h*.06,z=h*.97)]
    else:
        solids.append(box(w,d,h))
    # Multiple named parts do not require fragile Boolean unions. The GLB
    # export contains all solids and its parent object is individually editable.
    return "units(\"m\")\n" + "\n".join(f"part_{i} = {solid}{mat(rgb)}" for i,solid in enumerate(solids)) + "\n"


class ScultaBridge:
    def __init__(self, cli=None):
        self.cli = Path(cli).expanduser().resolve() if cli else None
        self.node = shutil.which("node")
        self.lock = threading.Lock()
        self.version = None
        if self.cli and self.cli.is_file() and self.cli.name == "sculta.mjs" and self.node:
            try:
                meta = json.loads((self.cli.parent.parent/"package.json").read_text(encoding="utf-8"))
                if meta.get("name")=="sculta-3d":
                    self.version=label(meta.get("version"),40)
            except (OSError, ValueError, TypeError):
                pass

    def status(self):
        return {"available": bool(self.version), "version": self.version, "mode": "optional-external-cli",
                "hint": "Start with --sculta-cli <absolute path to sculta-3d/bin/sculta.mjs> (Node.js 18+)."}

    def build(self, raw):
        plan = validate_plan(raw)
        if not self.version:
            raise ValueError("Sculta is not configured; use geometry placeholders or restart with --sculta-cli.")
        if not self.lock.acquire(blocking=False):
            raise ValueError("Sculta is already building a scene; try again later.")
        try:
            return self._build(plan)
        finally:
            self.lock.release()

    def _build(self, plan):
        models, refs = [], []
        cache = {}
        deadline = time.monotonic() + 50
        # Do not pass API keys or application configuration to the external CLI.
        env = {k:v for k,v in os.environ.items() if k.upper() in
               ("PATH","SYSTEMROOT","WINDIR","TEMP","TMP","TMPDIR","HOME","USERPROFILE","LOCALAPPDATA")}
        with tempfile.TemporaryDirectory(prefix="manju-sculta-") as temp:
            folder = Path(temp)
            for p in plan["components"]:
                script = sculta_script(p)
                if script in cache:
                    refs.append(cache[script])
                    continue
                i = len(models)
                src, dst = folder/f"part_{i}.sculta", folder/f"part_{i}.glb"
                src.write_text(script, encoding="utf-8")
                remaining = min(10, deadline-time.monotonic())
                if remaining <= 0:
                    raise ValueError("Sculta scene generation timed out")
                try:
                    result = subprocess.run([self.node,str(self.cli),"eval","--scene","--strict","--out",str(dst),str(src)],
                                            cwd=folder,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                                            stderr=subprocess.PIPE,timeout=remaining,check=False)
                except (OSError,subprocess.TimeoutExpired) as e:
                    raise ValueError("Sculta failed or timed out") from e
                if result.returncode or not dst.is_file():
                    raise ValueError("Sculta could not generate component: " + p["name"])
                if dst.stat().st_size>MAX_MODEL_BYTES or sum(len(m["model"]) for m in models)>7*1024*1024:
                    raise ValueError("Generated scene exceeds model storage budget")
                data = "data:model/gltf-binary;base64,"+base64.b64encode(dst.read_bytes()).decode("ascii")
                _model(data)
                cache[script] = i
                models.append({"model":data, "script":script})
                refs.append(i)
        return {"plan":plan,"models":models,"modelRefs":refs,"engineVersion":self.version}
