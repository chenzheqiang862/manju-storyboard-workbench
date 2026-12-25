"""Versioned, project-scoped production notes, independent of approved storyboard data."""
import base64
import binascii
import json
import math
import re
import struct

MAX_DOCUMENT_BYTES = 16 * 1024 * 1024
MAX_IMAGE_BYTES = 1024 * 1024
MAX_MODEL_BYTES = 4 * 1024 * 1024
MODEL_RE = re.compile(r"data:model/gltf-binary;base64,([A-Za-z0-9+/=]+)\Z")
ID_RE = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
IMAGE_RE = re.compile(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=]+)\Z")
STATE_FIELDS = ("wardrobe", "injury", "props", "emotion", "stance")


class ProductionConflict(ValueError):
    pass


def empty_workspace():
    return {"assets": [], "shots": {}, "threads": [], "currency": "CNY"}


def _object(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label}: expected object")
    return value


def _array(value, label, maximum):
    if not isinstance(value, list) or len(value) > maximum:
        raise ValueError(f"{label}: invalid list (max {maximum})")
    return value


def _text(value, label, limit=2500):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"{label}: invalid text (max {limit})")
    return value


def _id(value, label):
    if not isinstance(value, str) or not ID_RE.fullmatch(value) or value in ("__proto__", "prototype", "constructor"):
        raise ValueError(f"{label}: invalid ID")
    return value


def _number(value, label, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{label}: number must be in [{low}, {high}]")
    return value


def _choice(value, label, choices):
    if value not in choices:
        raise ValueError(f"{label}: invalid option")
    return value


def _image(value, label):
    if value == "":
        return value
    match = IMAGE_RE.fullmatch(_text(value, label, 4 * MAX_IMAGE_BYTES // 3 + 100))
    if not match:
        raise ValueError(f"{label}: only local PNG/JPEG/WebP data images are supported")
    try:
        raw = base64.b64decode(match.group(2), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError(f"{label}: invalid image encoding") from exc
    kind = match.group(1)
    valid = ((kind == "png" and raw.startswith(b"\x89PNG\r\n\x1a\n"))
             or (kind == "jpeg" and raw.startswith(b"\xff\xd8\xff"))
             or (kind == "webp" and raw.startswith(b"RIFF") and raw[8:12] == b"WEBP"))
    if not valid or len(raw) > MAX_IMAGE_BYTES:
        raise ValueError(f"{label}: invalid image header or image exceeds 1 MiB")
    return value


def _model(value):
    if value == "":
        return value
    match = MODEL_RE.fullmatch(_text(value, "model", 4 * MAX_MODEL_BYTES // 3 + 100))
    if not match:
        raise ValueError("model: expected embedded GLB")
    try:
        raw = base64.b64decode(match.group(1), validate=True)
        if len(raw) > MAX_MODEL_BYTES or len(raw) < 20 or struct.unpack_from("<4sII", raw) != (b"glTF", 2, len(raw)):
            raise ValueError("invalid GLB header")
        size, kind = struct.unpack_from("<I4s", raw, 12)
        if kind != b"JSON" or not size or size % 4 or 20 + size > len(raw):
            raise ValueError("invalid GLB JSON chunk")
        meta = _object(json.loads(raw[20:20 + size]), "GLB JSON")
        if meta.get("asset", {}).get("version") != "2.0":
            raise ValueError("GLB 2.0 required")
        # Only self-contained files: reject any URI, including nested extension URIs.
        def embedded(v):
            if isinstance(v, dict):
                for k, x in v.items():
                    if k.lower() == "uri" and (not isinstance(x, str) or not x.startswith("data:")):
                        raise ValueError("external GLB URI prohibited")
                    embedded(x)
            elif isinstance(v, list):
                for x in v:
                    embedded(x)
        embedded(meta)
        if set(meta.get("extensionsRequired", [])) & {"KHR_draco_mesh_compression", "KHR_texture_basisu", "EXT_meshopt_compression"}:
            raise ValueError("compressed GLB requires unsupported decoder")
    except (ValueError, TypeError, AttributeError, struct.error, binascii.Error, RecursionError) as exc:
        raise ValueError("invalid or unsupported self-contained GLB (max 4 MiB)") from exc
    return value


def _pose(value):
    points = _array(value, "pose", 15)
    if len(points) != 15 or any(not isinstance(p, list) or len(p) != 3 for p in points):
        raise ValueError("pose requires 15 xyz points")
    return [[_number(v, "joint", -2, 2) for v in point] for point in points]


def _motion(value, object_kinds):
    frames = []
    times = set()
    for frame in _array(value, "motion", 24):
        f = _object(frame, "keyframe")
        t = _number(f.get("time"), "time", 0, 1)
        if t in times:
            raise ValueError("duplicate keyframe time")
        times.add(t)
        c = _object(f.get("camera"), "keyframe camera")
        cam = {k: _number(c.get(k), k, low, high) for k, low, high in (
            ("x", 0, 100), ("y", 0, 100), ("tx", 0, 100), ("ty", 0, 100),
            ("height", .1, 20), ("pitch", -75, 75), ("lens", 10, 200))}
        cam["yaw"] = None if c.get("yaw") is None else _number(c["yaw"], "yaw", -180, 180)
        cam["roll"] = _number(c.get("roll", 0), "roll", -180, 180)
        objs = {}
        for oid, raw in _object(f.get("objects", {}), "keyframe objects").items():
            _id(oid, "keyframe object")
            # Deleted objects may remain in older local drafts; remove their tracks.
            if oid not in object_kinds:
                continue
            o = _object(raw, "keyframe object")
            entry = {k: _number(o.get(k), k, lo, hi) for k, lo, hi in (("x", 0, 100), ("y", 0, 100), ("angle", -360, 360))}
            if "elevation" in o:
                entry["elevation"] = _number(o["elevation"], "elevation", 0, 12)
            if object_kinds[oid] == "character" and "pose" in o:
                entry["pose"] = _pose(o["pose"])
            objs[oid] = entry
        frames.append({"time": t, "camera": cam, "objects": objs})
    return sorted(frames, key=lambda f: f["time"])


def _unique(items, label):
    seen = set()
    for item in items:
        key = _id(item.get("id"), label)
        if key in seen:
            raise ValueError(f"{label}: duplicate ID")
        seen.add(key)
    return seen


def _strings(obj, names, limit=2500):
    return {name: _text(obj.get(name, ""), name, limit) for name in names}


def normalize_workspace(value):
    """Validate all user-controlled fields; discard unknown fields rather than storing arbitrary JSON."""
    doc = _object(value, "workspace")
    assets = []
    for raw in _array(doc.get("assets", []), "assets", 500):
        a = _object(raw, "asset")
        assets.append({"id": _id(a.get("id"), "asset.id"),
                       "kind": _choice(a.get("kind"), "asset.kind", ("character", "scene", "prop", "costume", "voice", "other")),
                       **_strings(a, ("name", "description", "reference")),
                       "image": _image(a.get("image", ""), "asset.image")})
        if a.get("model", ""):
            if assets[-1]["kind"] != "prop":
                raise ValueError("GLB model is supported for prop assets only")
            assets[-1]["model"] = _model(a["model"])
            if "modelSize" in a:
                size = _object(a["modelSize"], "model size")
                assets[-1]["modelSize"] = {k: _number(size.get(k), k, .05, 20) for k in ("width", "height", "depth")}
    asset_ids = _unique(assets, "asset.id")
    asset_kinds = {a["id"]: a["kind"] for a in assets}
    shots = {}
    raw_shots = _object(doc.get("shots", {}), "shots")
    if len(raw_shots) > 5000:
        raise ValueError("too many shot records")
    for sid, raw in raw_shots.items():
        _id(sid, "shot ID")
        sh = _object(raw, "shot")
        room = _object(sh.get("room", {}), "room")
        room = {"width": _number(room.get("width", 12), "width", 2, 100),
                "depth": _number(room.get("depth", 8), "depth", 2, 100)}
        camera = _object(sh.get("camera", {}), "camera")
        cam = {k: _number(camera.get(k, default), k, lo, hi) for k, default, lo, hi in (
            ("x", room["width"] * .25, 0, room["width"]), ("y", room["depth"] * .75, 0, room["depth"]),
            ("tx", room["width"] * .5, 0, room["width"]), ("ty", room["depth"] * .375, 0, room["depth"]),
            ("height", 1.6, .1, 20), ("pitch", 0, -75, 75), ("lens", 35, 10, 200))}
        cam["yaw"] = None if camera.get("yaw") is None else _number(camera["yaw"], "yaw", -180, 180)
        cam["roll"] = _number(camera.get("roll", 0), "roll", -180, 180)
        cam["aspect"] = _choice(camera.get("aspect", "16:9"), "aspect", ("16:9", "9:16", "2.39:1", "4:3", "1:1"))
        objects = []
        for raw_obj in _array(sh.get("objects", []), "objects", 100):
            ob = _object(raw_obj, "object")
            ref = _text(ob.get("assetId", ""), "assetId", 80)
            if ref and asset_kinds.get(ref) != ob.get("kind", "character"):
                raise ValueError("object references unknown asset")
            objects.append({"id": _id(ob.get("id"), "object.id"), "assetId": ref,
                            "name": _text(ob.get("name", ""), "object.name", 100),
                            "kind": _choice(ob.get("kind", "character"), "object.kind", ("character", "prop")),
                            **{k: _number(ob.get(k, default), k, lo, hi) for k, default, lo, hi in (
                                ("x", 0, 0, room["width"]), ("y", 0, 0, room["depth"]),
                                ("height", 1.7, .05, 20), ("width", .5, .05, 20),
                                ("depth", .4, .05, 20), ("angle", 0, -360, 360))}})
            if objects[-1]["kind"] == "character" and "pose" in ob:
                objects[-1]["pose"] = _pose(ob["pose"])
            if "elevation" in ob:
                objects[-1]["elevation"] = _number(ob["elevation"], "elevation", 0, 12)
            if objects[-1]["kind"] == "prop":
                objects[-1]["shape"] = _choice(ob.get("shape", "box"), "prop shape", ("box", "table", "chair", "wall", "pillar", "sphere", "model"))
                if "color" in ob:
                    color = ob["color"]
                    if not isinstance(color, int) or isinstance(color, bool) or not 0 <= color <= 0xffffff:
                        raise ValueError("Invalid prop color")
                    objects[-1]["color"] = color
        objects_ids = _unique(objects, "object.id")
        refs = _array(sh.get("refs", []), "refs", 500)
        if any(not isinstance(ref, str) or ref not in asset_ids for ref in refs):
            raise ValueError("unknown asset reference")
        states = {}
        for aid, st in _object(sh.get("states", {}), "states").items():
            if asset_kinds.get(aid) != "character":
                raise ValueError("unknown character state asset")
            states[aid] = {phase: _strings(_object(_object(st, "state").get(phase, {}), phase), STATE_FIELDS, 500)
                           for phase in ("start", "end")}
        if len(states) > 500:
            raise ValueError("too many character states")
        scene_id = _text(sh.get("sceneId", ""), "sceneId", 80)
        if scene_id and asset_kinds.get(scene_id) != "scene":
            raise ValueError("unknown scene")
        axis = _array(sh.get("axis", []), "axis", 2)
        if any(not isinstance(x, str) or x not in objects_ids for x in axis) or len(set(axis)) != len(axis):
            raise ValueError("invalid axis objects")
        attempts = []
        for raw_attempt in _array(sh.get("attempts", []), "attempts", 500):
            attempt = _object(raw_attempt, "attempt")
            attempts.append({"id": _id(attempt.get("id"), "attempt.id"),
                             "cost": _number(attempt.get("cost", 0), "cost", 0, 1000000),
                             "result": _choice(attempt.get("result"), "result", ("accepted", "rejected", "pending")),
                             **_strings(attempt, ("date", "note"), 500)})
        _unique(attempts, "attempt.id")
        duration = sh.get("duration")
        sample = sh.get("sample", False)
        if type(sample) is not bool:
            raise ValueError("sample must be boolean")
        staged = sh.get("staged", bool(objects))
        if type(staged) is not bool:
            raise ValueError("staged must be boolean")
        shots[sid] = {"room": room, "camera": cam, "objects": objects, "axis": axis, "sample": sample, "staged": staged,
                      "refs": list(dict.fromkeys(refs)), "states": states, "sceneId": scene_id,
                      "transition": _choice(sh.get("transition", "unknown"), "transition", ("unknown", "continuous", "reset")),
                      "duration": None if duration is None else _number(duration, "duration", .1, 90),
                      "firstFrame": _image(sh.get("firstFrame", ""), "first frame"),
                      "lastFrame": _image(sh.get("lastFrame", ""), "last frame"),
                      **_strings(sh, ("note", "frameNote", "acceptance")),
                      "status": _choice(sh.get("status", "planned"), "status", ("planned", "generating", "review", "accepted", "redo")),
                      "attempts": attempts}
        shots[sid]["motion"] = _motion(sh.get("motion", []), {o["id"]: o["kind"] for o in objects})
        shots[sid]["motionEase"] = _choice(sh.get("motionEase", "linear"), "motion interpolation", ("linear", "smooth"))
        shots[sid]["motionPath"] = _choice(sh.get("motionPath", "linear"), "camera path", ("linear", "curve"))
        motion_target = _text(sh.get("motionTarget", ""), "motionTarget", 80)
        valid_targets = {o["id"] for o in objects if o["kind"] == "character"}
        shots[sid]["motionTarget"] = motion_target if motion_target in valid_targets else ""
        follow = _choice(sh.get("motionFollow", "none"), "camera tracking", ("none", "look", "follow"))
        shots[sid]["motionFollow"] = follow if shots[sid]["motionTarget"] else "none"
        shots[sid]["light"] = _choice(sh.get("light", "studio"), "light", ("studio", "day", "night", "warm"))
    threads = []
    for raw in _array(doc.get("threads", []), "threads", 1000):
        th = _object(raw, "thread")
        threads.append({"id": _id(th.get("id"), "thread.id"),
                        **_strings(th, ("title", "setup", "payoff", "note")),
                        "status": _choice(th.get("status", "open"), "thread.status", ("open", "planned", "resolved"))})
    _unique(threads, "thread.id")
    result = {"assets": assets, "shots": shots, "threads": threads,
              "currency": _choice(doc.get("currency", "CNY"), "currency", ("CNY", "USD", "EUR", "JPY", "credits"))}
    if len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_DOCUMENT_BYTES:
        raise ValueError("production workspace exceeds 16 MiB; reduce reference images or export/remove unused records")
    return result


class ProductionStore:
    def __init__(self, db):
        self.db = db
        with db.connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS production_workspaces (
                project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
                revision INTEGER NOT NULL, document TEXT NOT NULL)""")

    def get(self, project_id):
        with self.db.connect() as conn:
            if not conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
                return None
            row = conn.execute("SELECT revision, document FROM production_workspaces WHERE project_id=?", (project_id,)).fetchone()
            return {"revision": row["revision"], "workspace": json.loads(row["document"])} if row else {"revision": 0, "workspace": empty_workspace()}

    def save(self, project_id, revision, document):
        if type(revision) is not int or revision < 0:
            raise ValueError("invalid revision")
        doc = normalize_workspace(document)
        serialized = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
                return None
            row = conn.execute("SELECT revision, document FROM production_workspaces WHERE project_id=?", (project_id,)).fetchone()
            if (row["revision"] if row else 0) != revision:
                raise ProductionConflict("Production workspace changed in another tab; export local draft and reopen before retrying.")
            live_ids = {r["id"] for r in conn.execute("""SELECT sh.id FROM shots sh
                JOIN segments s ON sh.segment_id=s.id JOIN episodes e ON s.episode_id=e.id
                WHERE e.project_id=?""", (project_id,))}
            # Retain existing records for archived/deleted shots for historical cost and backup purposes.
            existing_ids = set(json.loads(row["document"])["shots"]) if row else set()
            if set(doc["shots"]) - live_ids - existing_ids:
                raise ValueError("shot record does not belong to this project")
            conn.execute("""INSERT INTO production_workspaces(project_id,revision,document) VALUES(?,?,?)
                ON CONFLICT(project_id) DO UPDATE SET revision=excluded.revision, document=excluded.document""",
                         (project_id, revision + 1, serialized))
        return {"revision": revision + 1, "workspace": doc}
