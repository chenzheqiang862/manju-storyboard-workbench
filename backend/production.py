"""Versioned, project-scoped production notes, independent of approved storyboard data."""
import base64
import binascii
import json
import math
import re

MAX_DOCUMENT_BYTES = 16 * 1024 * 1024
MAX_IMAGE_BYTES = 1024 * 1024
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
