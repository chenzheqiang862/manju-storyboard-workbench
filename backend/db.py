import hashlib
import json
import os
import sqlite3
import re
import tempfile
import time
import uuid
from contextlib import contextmanager, nullcontext
from pathlib import Path

try:
    from .timing import compute_segment_timing_summary, compute_shot_timing, count_shot_spoken_chars
    from .dialogue_sync import (
        build_dialogue_sync_preview,
        compute_line_occurrence_index,
        ensure_segment_dialogue_bindings,
        replace_quote_in_source_text,
        resolve_dialogue_line_targets,
    )
    from .composition import (
        check_cross_segment_shot_size_continuity,
        foreground_display_label,
        is_shot_composition_unconfirmed,
        normalize_eyelines,
        normalize_foreground_characters,
        normalize_in_frame_characters,
        normalize_off_frame_characters,
        normalize_timeline_beats,
        validate_shot_composition,
    )
except ImportError:
    from backend.timing import compute_segment_timing_summary, compute_shot_timing, count_shot_spoken_chars
    from backend.dialogue_sync import (
        build_dialogue_sync_preview,
        compute_line_occurrence_index,
        ensure_segment_dialogue_bindings,
        replace_quote_in_source_text,
        resolve_dialogue_line_targets,
    )
    from backend.composition import (
        check_cross_segment_shot_size_continuity,
        foreground_display_label,
        is_shot_composition_unconfirmed,
        normalize_eyelines,
        normalize_foreground_characters,
        normalize_in_frame_characters,
        normalize_off_frame_characters,
        normalize_timeline_beats,
        validate_shot_composition,
    )


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())


def gen_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


DEFAULT_SHOT_FIELDS = {
    "shot_code": "01",
    "source_origin": "manual",
    "is_director_suggestion": False,
    "source_quote": "",
    "subject_action": "",
    "shot_size": "中近景",
    "start_subject": "",
    "end_subject": "",
    "start_shot_size": "",
    "end_shot_size": "",
    "camera_position": "平视正机位",
    "angle": "平视",
    "camera_move": "固定机位，人物处于画面重心",
    "lighting": "",
    "focus_depth": "",
    "sound_type": "画内对白",
    "dialogue_speaker": "",
    "dialogue_text": "",
    "dialogue_items": [],
    "audio_bridge": "本镜说完硬切",
    "cut_in": "",
    "cut_out": "",
    "estimated_duration_sec": 3.0,
    "is_empty_shot": False,
    "voiceover_covered": False,
    "covered_by_shot_id": "",
    "empty_shot_sec": 1.0,
    "extra_action_sec": 0.0,
    "measured_audio_sec": None,
    "legacy_duration_sec": None,
    "coverage_warning": "",
    "in_frame_characters": [],
    "off_frame_characters": [],
    "foreground_status": "unconfirmed",
    "foreground_characters": [],
    "eyelines": [],
    "entry_mode": "cut",
    "timeline_beats": [],
    "reference_usage": "",
    "composition_recheck_needed": False,
    "composition_recheck_reason": "",
    "audio_review_needed": False,
    "audio_review_reason": "",
    "audience_gain": "",
    "director_note": "",
    "locked": False,
    "locked_fields": [],
}


class WorkbenchDB:
    """SQLite persistence layer for Manju Storyboard Workbench."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._init_schema()
        self.ensure_demo_project()

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self):
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    is_demo INTEGER NOT NULL DEFAULT 0,
                    timing_mode TEXT NOT NULL DEFAULT 'legacy',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS episodes (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    ep_number TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS segments (
                    id TEXT PRIMARY KEY,
                    episode_id TEXT NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
                    seg_code TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    source_text TEXT NOT NULL DEFAULT '',
                    original_source_text TEXT NOT NULL DEFAULT '',
                    dialogue_lines_json TEXT NOT NULL DEFAULT '[]',
                    action_notes TEXT NOT NULL DEFAULT '',
                    plan_status TEXT NOT NULL DEFAULT 'unselected',
                    candidate_plans_json TEXT NOT NULL DEFAULT '{}',
                    supplement_suggestions_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS shots (
                    id TEXT PRIMARY KEY,
                    segment_id TEXT NOT NULL REFERENCES segments(id) ON DELETE CASCADE,
                    shot_code TEXT NOT NULL,
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    source_origin TEXT NOT NULL DEFAULT 'manual',
                    is_director_suggestion INTEGER NOT NULL DEFAULT 0,
                    source_quote TEXT NOT NULL DEFAULT '',
                    subject_action TEXT NOT NULL DEFAULT '',
                    shot_size TEXT NOT NULL DEFAULT '中近景',
                    camera_position TEXT NOT NULL DEFAULT '',
                    angle TEXT NOT NULL DEFAULT '平视',
                    camera_move TEXT NOT NULL DEFAULT '',
                    lighting TEXT NOT NULL DEFAULT '',
                    focus_depth TEXT NOT NULL DEFAULT '',
                    sound_type TEXT NOT NULL DEFAULT '画内对白',
                    dialogue_speaker TEXT NOT NULL DEFAULT '',
                    dialogue_text TEXT NOT NULL DEFAULT '',
                    dialogue_items_json TEXT NOT NULL DEFAULT '[]',
                    audio_bridge TEXT NOT NULL DEFAULT '本镜说完硬切',
                    cut_in TEXT NOT NULL DEFAULT '',
                    cut_out TEXT NOT NULL DEFAULT '',
                    estimated_duration_sec REAL NOT NULL DEFAULT 3.0,
                    audience_gain TEXT NOT NULL DEFAULT '',
                    director_note TEXT NOT NULL DEFAULT '',
                    locked INTEGER NOT NULL DEFAULT 0,
                    locked_fields_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS app_state (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            proj_cols = {r["name"] for r in conn.execute("PRAGMA table_info(projects)").fetchall()}
            if "timing_mode" not in proj_cols:
                conn.execute("ALTER TABLE projects ADD COLUMN timing_mode TEXT NOT NULL DEFAULT 'legacy'")

            seg_cols = {r["name"] for r in conn.execute("PRAGMA table_info(segments)").fetchall()}
            if "original_source_text" not in seg_cols:
                conn.execute("ALTER TABLE segments ADD COLUMN original_source_text TEXT NOT NULL DEFAULT ''")
                conn.execute("UPDATE segments SET original_source_text = source_text WHERE original_source_text = '' AND source_text != ''")

            cols = {r["name"] for r in conn.execute("PRAGMA table_info(shots)").fetchall()}
            if "dialogue_items_json" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN dialogue_items_json TEXT NOT NULL DEFAULT '[]'")
            if "lighting" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN lighting TEXT NOT NULL DEFAULT ''")
            if "focus_depth" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN focus_depth TEXT NOT NULL DEFAULT ''")
            if "is_empty_shot" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN is_empty_shot INTEGER NOT NULL DEFAULT 0")
            if "voiceover_covered" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN voiceover_covered INTEGER NOT NULL DEFAULT 0")
            if "covered_by_shot_id" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN covered_by_shot_id TEXT NOT NULL DEFAULT ''")
            if "empty_shot_sec" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN empty_shot_sec REAL NOT NULL DEFAULT 1.0")
            if "extra_action_sec" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN extra_action_sec REAL NOT NULL DEFAULT 0.0")
            if "measured_audio_sec" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN measured_audio_sec REAL")
            if "legacy_duration_sec" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN legacy_duration_sec REAL")
            if "coverage_warning" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN coverage_warning TEXT NOT NULL DEFAULT ''")
            if "in_frame_characters_json" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN in_frame_characters_json TEXT NOT NULL DEFAULT '[]'")
            if "off_frame_characters_json" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN off_frame_characters_json TEXT NOT NULL DEFAULT '[]'")
            if "foreground_status" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN foreground_status TEXT NOT NULL DEFAULT 'unconfirmed'")
            if "foreground_characters_json" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN foreground_characters_json TEXT NOT NULL DEFAULT '[]'")
            if "eyelines_json" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN eyelines_json TEXT NOT NULL DEFAULT '[]'")
            if "entry_mode" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN entry_mode TEXT NOT NULL DEFAULT 'cut'")
            if "timeline_beats_json" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN timeline_beats_json TEXT NOT NULL DEFAULT '[]'")
            if "reference_usage" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN reference_usage TEXT NOT NULL DEFAULT ''")
            if "composition_recheck_needed" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN composition_recheck_needed INTEGER NOT NULL DEFAULT 0")
            if "composition_recheck_reason" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN composition_recheck_reason TEXT NOT NULL DEFAULT ''")
            for subject_column in ("start_subject", "end_subject"):
                if subject_column not in cols:
                    conn.execute(f"ALTER TABLE shots ADD COLUMN {subject_column} TEXT NOT NULL DEFAULT ''")
            if "start_shot_size" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN start_shot_size TEXT NOT NULL DEFAULT ''")
            if "end_shot_size" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN end_shot_size TEXT NOT NULL DEFAULT ''")
            if "audience_gain" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN audience_gain TEXT NOT NULL DEFAULT ''")
            if "audio_review_needed" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN audio_review_needed INTEGER NOT NULL DEFAULT 0")
            if "audio_review_reason" not in cols:
                conn.execute("ALTER TABLE shots ADD COLUMN audio_review_reason TEXT NOT NULL DEFAULT ''")
            # Backfill stable dialogue item IDs for existing rows once at startup
            rows = conn.execute("SELECT id, sound_type, dialogue_speaker, dialogue_text, dialogue_items_json FROM shots").fetchall()
            for r in rows:
                try:
                    raw_items = json.loads(r["dialogue_items_json"] or "[]")
                except Exception:
                    raw_items = []
                if isinstance(raw_items, list) and raw_items:
                    changed = False
                    norm_items = []
                    for it in raw_items:
                        if not isinstance(it, dict):
                            continue
                        if not str(it.get("id") or "").strip():
                            changed = True
                        norm_items.append(self._normalize_dialogue_item(it, r["sound_type"] or "画内对白"))
                    if changed:
                        conn.execute(
                            "UPDATE shots SET dialogue_items_json = ? WHERE id = ?",
                            (json.dumps(norm_items, ensure_ascii=False), r["id"]),
                        )
                elif (r["dialogue_text"] or "").strip():
                    norm_items = [
                        self._normalize_dialogue_item(
                            {
                                "speaker": r["dialogue_speaker"] or "",
                                "text": r["dialogue_text"] or "",
                                "sound_type": r["sound_type"] or "画内对白",
                            }
                        )
                    ]
                    conn.execute(
                        "UPDATE shots SET dialogue_items_json = ? WHERE id = ?",
                        (json.dumps(norm_items, ensure_ascii=False), r["id"]),
                    )

    def get_cursor(self) -> dict:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT value_json FROM app_state WHERE key = 'cursor'"
            ).fetchone()
            if not row:
                return {"projectId": None, "episodeId": None, "segmentId": None, "shotId": None}
            try:
                return json.loads(row["value_json"])
            except Exception:
                return {"projectId": None, "episodeId": None, "segmentId": None, "shotId": None}

    def set_cursor(self, cursor: dict) -> dict:
        clean = {
            "projectId": cursor.get("projectId"),
            "episodeId": cursor.get("episodeId"),
            "segmentId": cursor.get("segmentId"),
            "shotId": cursor.get("shotId"),
        }
        ts = now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO app_state(key, value_json, updated_at)
                VALUES('cursor', ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at
                """,
                (json.dumps(clean, ensure_ascii=False), ts),
            )
        return clean

    @staticmethod
    def _normalize_companion_reactions(raw) -> list[dict]:
        out = []
        if not isinstance(raw, list):
            return out
        for cr in raw:
            if not isinstance(cr, dict):
                continue
            comp = str(cr.get("companion") or "").strip()
            react = str(cr.get("reaction") or "").strip()
            carry = str(cr.get("carryover_shot") or "").strip()
            if comp or react or carry:
                out.append({"companion": comp, "reaction": react, "carryover_shot": carry})
        return out

    @classmethod
    def _normalize_dialogue_item(cls, it: dict, default_sound: str = "画内对白", fallback_id: str | None = None) -> dict:
        item_id = str(it.get("id") or "").strip() or fallback_id or gen_id("dl")
        sp = str(it.get("speaker") or "").strip()
        st = str(it.get("sound_type") or default_sound).strip()
        default_vs = "画外" if st in ("画外延续", "内心独白(OS)") else "画内"
        vs = str(it.get("voice_source") or default_vs).strip()
        if "mouth_visible" in it and it.get("mouth_visible") is not None:
            mv = bool(it.get("mouth_visible"))
        else:
            mv = (vs == "画内")
        owner = str(it.get("lip_sync_owner") or "").strip()
        if not owner:
            owner = sp if mv else "无（画内闭口）"
        counts_t = True if it.get("counts_for_timing") is None else bool(it.get("counts_for_timing"))
        raw_text = str(it.get("text") or "")
        text_val = raw_text if raw_text.strip() else ""
        return {
            "id": item_id,
            "line_id": str(it.get("line_id") or "").strip(),
            "speaker": sp,
            "text": text_val,
            "sound_type": st,
            "voice_source": vs,
            "mouth_visible": mv,
            "lip_sync_owner": owner,
            "counts_for_timing": counts_t,
            "speaking_performance": str(it.get("speaking_performance") or "").strip(),
            "companion_reactions": cls._normalize_companion_reactions(it.get("companion_reactions")),
        }

    @staticmethod
    def compute_dialogue_version(items: list[dict]) -> str:
        canonical = [
            [
                str(it.get("id") or ""),
                str(it.get("speaker") or ""),
                str(it.get("text") or ""),
                str(it.get("sound_type") or ""),
            ]
            for it in (items or [])
            if isinstance(it, dict)
        ]
        raw = json.dumps(canonical, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()[:16]

    def _row_to_shot(self, row: sqlite3.Row) -> dict:
        d = dict(row)
        d["is_director_suggestion"] = bool(d["is_director_suggestion"])
        d["locked"] = bool(d["locked"])
        d["is_empty_shot"] = bool(d.get("is_empty_shot"))
        d["voiceover_covered"] = bool(d.get("voiceover_covered"))
        d["covered_by_shot_id"] = str(d.get("covered_by_shot_id") or "")
        d["empty_shot_sec"] = float(d["empty_shot_sec"]) if d.get("empty_shot_sec") is not None else 1.0
        d["extra_action_sec"] = float(d["extra_action_sec"]) if d.get("extra_action_sec") is not None else 0.0
        d["measured_audio_sec"] = float(d["measured_audio_sec"]) if d.get("measured_audio_sec") is not None else None
        d["legacy_duration_sec"] = float(d["legacy_duration_sec"]) if d.get("legacy_duration_sec") is not None else None
        d["coverage_warning"] = str(d.get("coverage_warning") or "")
        d["foreground_status"] = str(d.get("foreground_status") or "unconfirmed")
        d["entry_mode"] = str(d.get("entry_mode") or "cut")
        d["reference_usage"] = str(d.get("reference_usage") or "")
        d["start_subject"] = str(d.get("start_subject") or "")
        d["end_subject"] = str(d.get("end_subject") or "")
        d["start_shot_size"] = str(d.get("start_shot_size") or "")
        d["end_shot_size"] = str(d.get("end_shot_size") or "")
        d["composition_recheck_needed"] = bool(d.get("composition_recheck_needed"))
        d["composition_recheck_reason"] = str(d.get("composition_recheck_reason") or "")
        d["audio_review_needed"] = bool(d.get("audio_review_needed"))
        d["audio_review_reason"] = str(d.get("audio_review_reason") or "")
        d["audience_gain"] = str(d.get("audience_gain") or "")
        d.setdefault("lighting", "")
        d.setdefault("focus_depth", "")
        for src_k, dst_k, norm_fn in [
            ("in_frame_characters_json", "in_frame_characters", normalize_in_frame_characters),
            ("off_frame_characters_json", "off_frame_characters", normalize_off_frame_characters),
            ("foreground_characters_json", "foreground_characters", normalize_foreground_characters),
            ("eyelines_json", "eyelines", normalize_eyelines),
            ("timeline_beats_json", "timeline_beats", normalize_timeline_beats),
        ]:
            raw_v = d.pop(src_k, "[]")
            try:
                d[dst_k] = norm_fn(json.loads(raw_v or "[]"))
            except Exception:
                d[dst_k] = []
        d["composition_unconfirmed"] = is_shot_composition_unconfirmed(d)
        d["foreground_display"] = foreground_display_label(d)
        try:
            d["locked_fields"] = json.loads(d.pop("locked_fields_json") or "[]")
        except Exception:
            d["locked_fields"] = []
        try:
            raw_items = json.loads(d.pop("dialogue_items_json", "[]") or "[]")
            d["dialogue_items"] = [
                self._normalize_dialogue_item(
                    it,
                    d.get("sound_type") or "画内对白",
                    fallback_id="dl_" + hashlib.sha256(
                        f"{d.get('id','')}:{idx}:{it.get('speaker','')}:{it.get('text','')}".encode("utf-8")
                    ).hexdigest()[:10],
                )
                for idx, it in enumerate(raw_items)
                if isinstance(it, dict)
            ]
        except Exception:
            d["dialogue_items"] = []
        if not d["dialogue_items"] and (d.get("dialogue_text") or "").strip():
            d["dialogue_items"] = [
                self._normalize_dialogue_item(
                    {
                        "speaker": d.get("dialogue_speaker") or "",
                        "text": d["dialogue_text"],
                        "sound_type": d.get("sound_type") or "画内对白",
                    },
                    fallback_id="dl_" + hashlib.sha256(f"{d.get('id','')}:0".encode("utf-8")).hexdigest()[:10],
                )
            ]
        d["dialogue_version"] = self.compute_dialogue_version(d["dialogue_items"])
        d["composition_issues"] = validate_shot_composition(d)
        return d

    def _row_to_segment(self, row: sqlite3.Row) -> dict:
        d = dict(row)
        for src_key, dst_key, default in [
            ("dialogue_lines_json", "dialogue_lines", []),
            ("candidate_plans_json", "candidate_plans", {}),
            ("supplement_suggestions_json", "supplement_suggestions", []),
        ]:
            raw = d.pop(src_key, "")
            try:
                d[dst_key] = json.loads(raw) if raw else default
            except Exception:
                d[dst_key] = default
        return d

    @staticmethod
    def _attach_segment_timing(seg_d: dict, timing_mode: str = "legacy") -> dict:
        lines, _, _ = ensure_segment_dialogue_bindings(seg_d)
        seg_d["dialogue_lines"] = lines
        shots = seg_d.get("shots") or []
        timings, summary = compute_segment_timing_summary(shots, timing_mode=timing_mode)
        warnings = []
        for sh, tm in zip(shots, timings):
            sh["timing"] = tm
            if sh.get("coverage_warning"):
                warnings.append(sh["coverage_warning"])
        seg_d["timing_mode"] = timing_mode or "legacy"
        seg_d["timing_summary"] = summary
        seg_d["coverage_warnings"] = warnings
        return seg_d

    def list_projects(self) -> list:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM projects ORDER BY is_demo ASC, updated_at DESC"
            ).fetchall()
            result = []
            for r in rows:
                item = dict(r)
                item["is_demo"] = bool(item["is_demo"])
                item["timing_mode"] = item.get("timing_mode") or "legacy"
                ep_cnt = conn.execute(
                    "SELECT COUNT(*) FROM episodes WHERE project_id = ?", (item["id"],)
                ).fetchone()[0]
                seg_cnt = conn.execute(
                    """
                    SELECT COUNT(*) FROM segments s
                    JOIN episodes e ON s.episode_id = e.id
                    WHERE e.project_id = ?
                    """,
                    (item["id"],),
                ).fetchone()[0]
                item["episode_count"] = ep_cnt
                item["segment_count"] = seg_cnt
                result.append(item)
            return result

    def get_project_tree(self, project_id: str, *, episode_id=None, connection=None) -> dict | None:
        with (self.connect() if connection is None else nullcontext(connection)) as conn:
            proj = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            if not proj:
                return None
            p = dict(proj)
            p["is_demo"] = bool(p["is_demo"])
            timing_mode = p.get("timing_mode") or "legacy"
            p["timing_mode"] = timing_mode
            episodes = conn.execute(
                "SELECT * FROM episodes WHERE project_id = ? AND (? IS NULL OR id = ?) "
                "ORDER BY sort_order ASC, created_at ASC",
                (project_id, episode_id, episode_id),
            ).fetchall()
            ep_list = []
            for ep in episodes:
                ep_d = dict(ep)
                segs = conn.execute(
                    "SELECT * FROM segments WHERE episode_id = ? ORDER BY sort_order ASC, created_at ASC",
                    (ep_d["id"],),
                ).fetchall()
                seg_list = []
                for seg in segs:
                    seg_d = self._row_to_segment(seg)
                    shots = conn.execute(
                        "SELECT * FROM shots WHERE segment_id = ? ORDER BY sort_order ASC, created_at ASC",
                        (seg_d["id"],),
                    ).fetchall()
                    seg_d["shots"] = [self._row_to_shot(sh) for sh in shots]
                    self._attach_segment_timing(seg_d, timing_mode=timing_mode)
                    seg_list.append(seg_d)
                ep_d["segments"] = seg_list
                ep_list.append(ep_d)
            p["episodes"] = ep_list
            all_boundary = check_cross_segment_shot_size_continuity(ep_list)
            p["boundary_warnings"] = all_boundary
            for ep_d in ep_list:
                for seg_d in ep_d.get("segments") or []:
                    seg_d["boundary_warnings"] = [
                        w for w in all_boundary
                        if w.get("prev_segment_id") == seg_d["id"] or w.get("next_segment_id") == seg_d["id"]
                    ]
            return p

    def archive_episode(self, project_id: str, episode_id: str, render_archive) -> Path | None:
        with self.connect() as conn:
            # Serialize writers until the file and deletion refer to the same snapshot.
            conn.execute("BEGIN IMMEDIATE")
            project = self.get_project_tree(project_id, episode_id=episode_id, connection=conn)
            if not project or not project["episodes"]:
                return None
            episode = project["episodes"][0]
            archive_dir = Path(self.db_path).resolve().parent / "archives"
            archive_dir.mkdir(exist_ok=True)
            label = f'{episode["ep_number"]} {episode["title"]}'
            label = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", label).strip(" .")[:75] or "章节"
            stamp = time.strftime("%Y%m%d-%H%M%S")
            path = archive_dir / f"{label} - {stamp}-{uuid.uuid4().hex[:12]}.txt"
            content = render_archive(project).encode("utf-8-sig")
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=archive_dir, suffix=".tmp", delete=False) as output:
                    temporary = Path(output.name)
                    output.write(content)
                    output.flush()
                    os.fsync(output.fileno())
                temporary.replace(path)
                if path.read_bytes() != content:
                    raise OSError("归档文件校验失败")
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)

            conn.execute("DELETE FROM episodes WHERE id = ? AND project_id = ?", (episode_id, project_id))
            conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (now_iso(), project_id))
            return path

    def get_segment(self, segment_id: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM segments WHERE id = ?", (segment_id,)).fetchone()
            if not row:
                return None
            ep_row = conn.execute("SELECT * FROM episodes WHERE id = ?", (row["episode_id"],)).fetchone()
            tm_row = conn.execute(
                """
                SELECT p.timing_mode FROM projects p
                JOIN episodes e ON e.project_id = p.id
                WHERE e.id = ?
                """,
                (row["episode_id"],),
            ).fetchone()
            timing_mode = (tm_row["timing_mode"] if tm_row else None) or "legacy"

            # Load sibling segments in the same episode to evaluate adjacent boundary continuity dynamically
            ep_segs = conn.execute(
                "SELECT * FROM segments WHERE episode_id = ? ORDER BY sort_order ASC, created_at ASC",
                (row["episode_id"],),
            ).fetchall()
            ep_dict = {
                "id": row["episode_id"],
                "ep_number": ep_row["ep_number"] if ep_row else "",
                "segments": [],
            }
            target_seg = None
            for s_row in ep_segs:
                sd = self._row_to_segment(s_row)
                sh_rows = conn.execute(
                    "SELECT * FROM shots WHERE segment_id = ? ORDER BY sort_order ASC, created_at ASC",
                    (sd["id"],),
                ).fetchall()
                sd["shots"] = [self._row_to_shot(sh) for sh in sh_rows]
                self._attach_segment_timing(sd, timing_mode=timing_mode)
                ep_dict["segments"].append(sd)
                if sd["id"] == segment_id:
                    target_seg = sd
            if target_seg is None:
                return None
            boundary_warnings = check_cross_segment_shot_size_continuity([ep_dict])
            target_seg["episode_boundary_warnings"] = boundary_warnings
            target_seg["boundary_warnings"] = [
                w for w in boundary_warnings
                if w.get("prev_segment_id") == segment_id or w.get("next_segment_id") == segment_id
            ]
            return target_seg

    def create_project(self, name: str, description: str = "", is_demo: bool = False, timing_mode: str = "v2") -> dict:
        ts = now_iso()
        pid = gen_id("proj")
        mode = timing_mode or "v2"
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO projects(id, name, description, is_demo, timing_mode, created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
                (pid, name, description, 1 if is_demo else 0, mode, ts, ts),
            )
        return self.get_project_tree(pid)

    def delete_project(self, project_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            return cur.rowcount > 0

    def create_episode(self, project_id: str, ep_number: str, title: str = "", sort_order: int | None = None) -> dict:
        ts = now_iso()
        eid = gen_id("ep")
        with self.connect() as conn:
            if sort_order is None:
                row = conn.execute(
                    "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM episodes WHERE project_id = ?",
                    (project_id,),
                ).fetchone()
                sort_order = row[0]
            conn.execute(
                "INSERT INTO episodes(id, project_id, ep_number, title, sort_order, created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
                (eid, project_id, ep_number, title, sort_order, ts, ts),
            )
            conn.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (ts, project_id))
        return {"id": eid, "project_id": project_id, "ep_number": ep_number, "title": title, "sort_order": sort_order, "segments": []}

    def create_segment(
        self,
        episode_id: str,
        seg_code: str,
        title: str = "",
        source_text: str = "",
        dialogue_lines: list | None = None,
        action_notes: str = "",
        plan_status: str = "unselected",
        candidate_plans: dict | None = None,
        supplement_suggestions: list | None = None,
        sort_order: int | None = None,
        original_source_text: str | None = None,
    ) -> dict:
        ts = now_iso()
        sid = gen_id("seg")
        orig_src = source_text if original_source_text is None else original_source_text
        bound_lines, _, _ = ensure_segment_dialogue_bindings({
            "id": sid,
            "dialogue_lines": dialogue_lines or [],
            "shots": [],
        })
        with self.connect() as conn:
            if sort_order is None:
                row = conn.execute(
                    "SELECT COALESCE(MAX(sort_order), -1) + 1 FROM segments WHERE episode_id = ?",
                    (episode_id,),
                ).fetchone()
                sort_order = row[0]
            conn.execute(
                """
                INSERT INTO segments(
                    id, episode_id, seg_code, title, sort_order, source_text, original_source_text,
                    dialogue_lines_json, action_notes, plan_status,
                    candidate_plans_json, supplement_suggestions_json, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    sid,
                    episode_id,
                    seg_code,
                    title,
                    sort_order,
                    source_text,
                    orig_src,
                    json.dumps(bound_lines, ensure_ascii=False),
                    action_notes,
                    plan_status,
                    json.dumps(candidate_plans or {}, ensure_ascii=False),
                    json.dumps(supplement_suggestions or [], ensure_ascii=False),
                    ts,
                    ts,
                ),
            )
        return self.get_segment(sid)

    def update_segment(self, segment_id: str, patch: dict) -> dict | None:
        ts = now_iso()
        allowed = {
            "seg_code": "seg_code",
            "title": "title",
            "sort_order": "sort_order",
            "source_text": "source_text",
            "action_notes": "action_notes",
            "plan_status": "plan_status",
        }
        json_fields = {
            "dialogue_lines": "dialogue_lines_json",
            "candidate_plans": "candidate_plans_json",
            "supplement_suggestions": "supplement_suggestions_json",
        }
        sets = []
        vals = []
        for k, col in allowed.items():
            if k in patch:
                sets.append(f"{col} = ?")
                vals.append(patch[k])
        for k, col in json_fields.items():
            if k in patch:
                sets.append(f"{col} = ?")
                vals.append(json.dumps(patch[k], ensure_ascii=False))
        if not sets:
            return self.get_segment(segment_id)
        sets.append("updated_at = ?")
        vals.append(ts)
        vals.append(segment_id)
        with self.connect() as conn:
            if "source_text" in patch:
                cur_seg = conn.execute("SELECT source_text, original_source_text FROM segments WHERE id = ?", (segment_id,)).fetchone()
                if cur_seg and not (cur_seg["original_source_text"] or "") and (cur_seg["source_text"] or ""):
                    conn.execute("UPDATE segments SET original_source_text = ? WHERE id = ?", (cur_seg["source_text"], segment_id))
            conn.execute(f"UPDATE segments SET {', '.join(sets)} WHERE id = ?", vals)
            conn.execute(
                """
                UPDATE projects SET updated_at = ?
                WHERE id = (SELECT e.project_id FROM episodes e JOIN segments s ON s.episode_id = e.id WHERE s.id = ?)
                """,
                (ts, segment_id),
            )
        return self.get_segment(segment_id)

    @classmethod
    def _sync_dialogue_fields(cls, merged: dict) -> dict:
        items = merged.get("dialogue_items")
        if isinstance(items, list) and len(items) > 0:
            cleaned = []
            for it in items:
                if not isinstance(it, dict):
                    continue
                norm = cls._normalize_dialogue_item(it, merged.get("sound_type") or "画内对白")
                if norm["text"] or norm["speaker"] or norm["speaking_performance"] or norm["companion_reactions"]:
                    cleaned.append(norm)
            merged["dialogue_items"] = cleaned
            if cleaned:
                speakers = []
                for it in cleaned:
                    if it["speaker"] and it["speaker"] not in speakers:
                        speakers.append(it["speaker"])
                merged["dialogue_speaker"] = " / ".join(speakers)
                if len(speakers) > 1:
                    merged["dialogue_text"] = "\n".join(
                        f"{it['speaker']}：{it['text']}" if it["speaker"] else it["text"]
                        for it in cleaned
                    )
                else:
                    merged["dialogue_text"] = "".join(it["text"] for it in cleaned)
                types = []
                for it in cleaned:
                    if it["sound_type"] and it["sound_type"] not in types:
                        types.append(it["sound_type"])
                merged["sound_type"] = types[0] if len(types) == 1 else "混合"
        else:
            txt_raw = str(merged.get("dialogue_text") or "")
            txt = txt_raw if txt_raw.strip() else ""
            sp = str(merged.get("dialogue_speaker") or "").strip()
            st = str(merged.get("sound_type") or "画内对白").strip()
            if txt:
                merged["dialogue_items"] = [cls._normalize_dialogue_item({"speaker": sp, "text": txt, "sound_type": st})]
            else:
                merged["dialogue_items"] = []
        return merged

    @staticmethod
    def _ensure_unique_shot_code(desired: str, existing_codes: set[str]) -> str:
        code = (desired or "01").strip()
        if code not in existing_codes:
            return code
        for suffix in ["补", "a", "b", "c", "d", "e"]:
            cand = f"{code}{suffix}"
            if cand not in existing_codes:
                return cand
        n = 1
        while f"{code}-{n}" in existing_codes:
            n += 1
        return f"{code}-{n}"

    @staticmethod
    def _get_segment_timing_mode(conn: sqlite3.Connection, segment_id: str) -> str:
        row = conn.execute(
            """
            SELECT p.timing_mode FROM projects p
            JOIN episodes e ON e.project_id = p.id
            JOIN segments s ON s.episode_id = e.id
            WHERE s.id = ?
            """,
            (segment_id,),
        ).fetchone()
        return (row["timing_mode"] if row else None) or "legacy"

    @staticmethod
    def _prepare_v2_shot_fields(merged: dict, timing_mode: str, preserve_explicit_duration: bool = False) -> dict:
        if merged.get("shot_size") == "空镜" and "is_empty_shot" not in merged:
            merged["is_empty_shot"] = True
        merged["is_empty_shot"] = bool(merged.get("is_empty_shot"))
        merged["voiceover_covered"] = bool(merged.get("voiceover_covered"))
        merged["covered_by_shot_id"] = str(merged.get("covered_by_shot_id") or "")
        if merged.get("empty_shot_sec") is None:
            merged["empty_shot_sec"] = 1.0
        else:
            merged["empty_shot_sec"] = max(0.0, float(merged["empty_shot_sec"]))
        if merged.get("extra_action_sec") is None:
            merged["extra_action_sec"] = 0.0
        else:
            merged["extra_action_sec"] = max(0.0, float(merged["extra_action_sec"]))
        raw_meas = merged.get("measured_audio_sec")
        if raw_meas is None or str(raw_meas).strip() == "" or float(raw_meas) <= 0:
            merged["measured_audio_sec"] = None
        else:
            merged["measured_audio_sec"] = float(raw_meas)

        if timing_mode == "v2" and not preserve_explicit_duration:
            t = compute_shot_timing(merged, timing_mode="v2")
            merged["estimated_duration_sec"] = round(t["effective_duration_sec_raw"], 1)
        merged["in_frame_characters"] = normalize_in_frame_characters(merged.get("in_frame_characters") or [])
        merged["off_frame_characters"] = normalize_off_frame_characters(merged.get("off_frame_characters") or [])
        merged["foreground_characters"] = normalize_foreground_characters(merged.get("foreground_characters") or [])
        fg_status = str(merged.get("foreground_status") or "unconfirmed").strip()
        if fg_status not in ("unconfirmed", "none", "specified"):
            fg_status = "specified" if merged["foreground_characters"] else "unconfirmed"
        merged["foreground_status"] = fg_status
        merged["eyelines"] = normalize_eyelines(merged.get("eyelines") or [])
        entry_mode = str(merged.get("entry_mode") or "cut").strip()
        merged["entry_mode"] = entry_mode if entry_mode in ("cut", "continuous") else "cut"
        merged["timeline_beats"] = normalize_timeline_beats(merged.get("timeline_beats") or [])
        merged["reference_usage"] = str(merged.get("reference_usage") or "")
        merged["composition_recheck_needed"] = bool(merged.get("composition_recheck_needed"))
        merged["composition_recheck_reason"] = str(merged.get("composition_recheck_reason") or "")
        for key in ("start_subject", "end_subject"):
            merged[key] = str(merged.get(key) or "").strip()
        merged["start_shot_size"] = str(merged.get("start_shot_size") or "").strip()
        merged["end_shot_size"] = str(merged.get("end_shot_size") or "").strip()
        return merged

    def create_shot(self, segment_id: str, data: dict, insert_at: int | None = None, ensure_unique_code: bool = True) -> dict:
        ts = now_iso()
        shid = gen_id("shot")
        merged = self._sync_dialogue_fields({**DEFAULT_SHOT_FIELDS, **data})
        with self.connect() as conn:
            timing_mode = self._get_segment_timing_mode(conn, segment_id)
            if timing_mode == "v2":
                # Under v2 rule, empty shots default to 1.0s and non-empty dialogue/new shots don't carry legacy 3.0s filler
                if data.get("shot_size") == "空镜" and "is_empty_shot" not in data:
                    merged["is_empty_shot"] = True
                if merged.get("is_empty_shot") and "empty_shot_sec" not in data:
                    merged["empty_shot_sec"] = 1.0
                if "extra_action_sec" not in data:
                    merged["extra_action_sec"] = 0.0
                self._prepare_v2_shot_fields(
                    merged,
                    timing_mode="v2",
                    preserve_explicit_duration=False,
                )
            else:
                self._prepare_v2_shot_fields(
                    merged,
                    timing_mode=timing_mode,
                    preserve_explicit_duration=True,
                )
            existing = conn.execute(
                "SELECT id, shot_code, sort_order FROM shots WHERE segment_id = ? ORDER BY sort_order ASC, created_at ASC",
                (segment_id,),
            ).fetchall()
            existing_codes = {r["shot_code"] for r in existing}
            if ensure_unique_code:
                merged["shot_code"] = self._ensure_unique_shot_code(str(merged["shot_code"]), existing_codes)
            if insert_at is None or insert_at >= len(existing):
                sort_order = len(existing)
            else:
                insert_at = max(0, insert_at)
                sort_order = insert_at
                for idx, row in enumerate(existing):
                    if idx >= insert_at:
                        conn.execute(
                            "UPDATE shots SET sort_order = ? WHERE id = ?",
                            (idx + 1, row["id"]),
                        )
            conn.execute(
                """
                INSERT INTO shots(
                    id, segment_id, shot_code, sort_order, source_origin, is_director_suggestion,
                    source_quote, subject_action, shot_size, start_subject, end_subject, start_shot_size, end_shot_size, camera_position, angle, camera_move,
                    lighting, focus_depth,
                    sound_type, dialogue_speaker, dialogue_text, dialogue_items_json, audio_bridge, cut_in, cut_out,
                    estimated_duration_sec, is_empty_shot, voiceover_covered, covered_by_shot_id,
                    empty_shot_sec, extra_action_sec, measured_audio_sec, legacy_duration_sec, coverage_warning,
                    in_frame_characters_json, off_frame_characters_json, foreground_status, foreground_characters_json,
                    eyelines_json, entry_mode, timeline_beats_json, reference_usage,
                    composition_recheck_needed, composition_recheck_reason,
                    audio_review_needed, audio_review_reason,
                    audience_gain, director_note, locked, locked_fields_json, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    shid,
                    segment_id,
                    str(merged["shot_code"]),
                    sort_order,
                    str(merged["source_origin"]),
                    1 if merged["is_director_suggestion"] else 0,
                    str(merged["source_quote"]),
                    str(merged["subject_action"]),
                    str(merged["shot_size"]),
                    str(merged["start_subject"]),
                    str(merged["end_subject"]),
                    str(merged.get("start_shot_size") or ""),
                    str(merged.get("end_shot_size") or ""),
                    str(merged["camera_position"]),
                    str(merged["angle"]),
                    str(merged["camera_move"]),
                    str(merged.get("lighting") or ""),
                    str(merged.get("focus_depth") or ""),
                    str(merged["sound_type"]),
                    str(merged["dialogue_speaker"]),
                    str(merged["dialogue_text"]),
                    json.dumps(merged.get("dialogue_items") or [], ensure_ascii=False),
                    str(merged["audio_bridge"]),
                    str(merged["cut_in"]),
                    str(merged["cut_out"]),
                    float(merged.get("estimated_duration_sec") or 0.0),
                    1 if merged.get("is_empty_shot") else 0,
                    1 if merged.get("voiceover_covered") else 0,
                    str(merged.get("covered_by_shot_id") or ""),
                    float(merged.get("empty_shot_sec") if merged.get("empty_shot_sec") is not None else 1.0),
                    float(merged.get("extra_action_sec") or 0.0),
                    merged.get("measured_audio_sec"),
                    merged.get("legacy_duration_sec"),
                    str(merged.get("coverage_warning") or ""),
                    json.dumps(merged.get("in_frame_characters") or [], ensure_ascii=False),
                    json.dumps(merged.get("off_frame_characters") or [], ensure_ascii=False),
                    str(merged.get("foreground_status") or "unconfirmed"),
                    json.dumps(merged.get("foreground_characters") or [], ensure_ascii=False),
                    json.dumps(merged.get("eyelines") or [], ensure_ascii=False),
                    str(merged.get("entry_mode") or "cut"),
                    json.dumps(merged.get("timeline_beats") or [], ensure_ascii=False),
                    str(merged.get("reference_usage") or ""),
                    1 if merged.get("composition_recheck_needed") else 0,
                    str(merged.get("composition_recheck_reason") or ""),
                    1 if merged.get("audio_review_needed") else 0,
                    str(merged.get("audio_review_reason") or ""),
                    str(merged.get("audience_gain") or ""),
                    str(merged["director_note"]),
                    1 if merged["locked"] else 0,
                    json.dumps(merged.get("locked_fields") or [], ensure_ascii=False),
                    ts,
                    ts,
                ),
            )
            self._reconcile_segment_voiceover_coverage(conn, segment_id, ts=ts)
            conn.execute("UPDATE segments SET updated_at = ? WHERE id = ?", (ts, segment_id))
            row = conn.execute("SELECT * FROM shots WHERE id = ?", (shid,)).fetchone()
            sh = self._row_to_shot(row)
            sh["timing"] = compute_shot_timing(sh, timing_mode=timing_mode)
            return sh

    def replace_segment_shots(self, segment_id: str, shots_data: list[dict]) -> list[dict]:
        ts = now_iso()
        with self.connect() as conn:
            timing_mode = self._get_segment_timing_mode(conn, segment_id)
            conn.execute("DELETE FROM shots WHERE segment_id = ?", (segment_id,))
            result = []
            used_codes: set[str] = set()
            for idx, item in enumerate(shots_data):
                shid = item.get("id") or gen_id("shot")
                merged = self._sync_dialogue_fields({**DEFAULT_SHOT_FIELDS, **item})
                is_locked_dur = bool(merged.get("locked")) or ("estimated_duration_sec" in (merged.get("locked_fields") or []))
                self._prepare_v2_shot_fields(merged, timing_mode=timing_mode, preserve_explicit_duration=is_locked_dur)
                code = self._ensure_unique_shot_code(str(merged["shot_code"]), used_codes)
                used_codes.add(code)
                merged["shot_code"] = code
                conn.execute(
                    """
                    INSERT INTO shots(
                        id, segment_id, shot_code, sort_order, source_origin, is_director_suggestion,
                        source_quote, subject_action, shot_size, start_subject, end_subject, start_shot_size, end_shot_size, camera_position, angle, camera_move,
                        lighting, focus_depth,
                        sound_type, dialogue_speaker, dialogue_text, dialogue_items_json, audio_bridge, cut_in, cut_out,
                        estimated_duration_sec, is_empty_shot, voiceover_covered, covered_by_shot_id,
                        empty_shot_sec, extra_action_sec, measured_audio_sec, legacy_duration_sec, coverage_warning,
                        in_frame_characters_json, off_frame_characters_json, foreground_status, foreground_characters_json,
                        eyelines_json, entry_mode, timeline_beats_json, reference_usage,
                        composition_recheck_needed, composition_recheck_reason,
                        audio_review_needed, audio_review_reason,
                        audience_gain, director_note, locked, locked_fields_json, created_at, updated_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        shid,
                        segment_id,
                        str(merged["shot_code"]),
                        idx,
                        str(merged["source_origin"]),
                        1 if merged["is_director_suggestion"] else 0,
                        str(merged["source_quote"]),
                        str(merged["subject_action"]),
                        str(merged["shot_size"]),
                        str(merged["start_subject"]),
                        str(merged["end_subject"]),
                        str(merged.get("start_shot_size") or ""),
                        str(merged.get("end_shot_size") or ""),
                        str(merged["camera_position"]),
                        str(merged["angle"]),
                        str(merged["camera_move"]),
                        str(merged.get("lighting") or ""),
                        str(merged.get("focus_depth") or ""),
                        str(merged["sound_type"]),
                        str(merged["dialogue_speaker"]),
                        str(merged["dialogue_text"]),
                        json.dumps(merged.get("dialogue_items") or [], ensure_ascii=False),
                        str(merged["audio_bridge"]),
                        str(merged["cut_in"]),
                        str(merged["cut_out"]),
                        float(merged.get("estimated_duration_sec") or 0.0),
                        1 if merged.get("is_empty_shot") else 0,
                        1 if merged.get("voiceover_covered") else 0,
                        str(merged.get("covered_by_shot_id") or ""),
                        float(merged.get("empty_shot_sec") if merged.get("empty_shot_sec") is not None else 1.0),
                        float(merged.get("extra_action_sec") or 0.0),
                        merged.get("measured_audio_sec"),
                        merged.get("legacy_duration_sec"),
                        str(merged.get("coverage_warning") or ""),
                        json.dumps(merged.get("in_frame_characters") or [], ensure_ascii=False),
                        json.dumps(merged.get("off_frame_characters") or [], ensure_ascii=False),
                        str(merged.get("foreground_status") or "unconfirmed"),
                        json.dumps(merged.get("foreground_characters") or [], ensure_ascii=False),
                        json.dumps(merged.get("eyelines") or [], ensure_ascii=False),
                        str(merged.get("entry_mode") or "cut"),
                        json.dumps(merged.get("timeline_beats") or [], ensure_ascii=False),
                        str(merged.get("reference_usage") or ""),
                        1 if merged.get("composition_recheck_needed") else 0,
                        str(merged.get("composition_recheck_reason") or ""),
                        1 if merged.get("audio_review_needed") else 0,
                        str(merged.get("audio_review_reason") or ""),
                        str(merged.get("audience_gain") or ""),
                        str(merged["director_note"]),
                        1 if merged["locked"] else 0,
                        json.dumps(merged.get("locked_fields") or [], ensure_ascii=False),
                        ts,
                        ts,
                    ),
                )
            self._reconcile_segment_voiceover_coverage(conn, segment_id, ts=ts)
            conn.execute("UPDATE segments SET updated_at = ? WHERE id = ?", (ts, segment_id))
            rows = conn.execute(
                "SELECT * FROM shots WHERE segment_id = ? ORDER BY sort_order ASC, created_at ASC",
                (segment_id,),
            ).fetchall()
            result = []
            for row in rows:
                sh = self._row_to_shot(row)
                sh["timing"] = compute_shot_timing(sh, timing_mode=timing_mode)
                result.append(sh)
            return result

    def get_shot(self, shot_id: str) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()
            if not row:
                return None
            sh = self._row_to_shot(row)
            timing_mode = self._get_segment_timing_mode(conn, row["segment_id"])
            sh["timing"] = compute_shot_timing(sh, timing_mode=timing_mode)
            return sh

    def update_shot(self, shot_id: str, patch: dict) -> dict | None:
        ts = now_iso()
        with self.connect() as conn:
            cur_row = conn.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()
            if not cur_row:
                return None
            cur_shot = self._row_to_shot(cur_row)
            timing_mode = self._get_segment_timing_mode(conn, cur_row["segment_id"])
            # If dialogue_items is patched, resync dialogue_speaker/dialogue_text/sound_type;
            # if dialogue_speaker/dialogue_text/sound_type is patched directly (and dialogue_items not supplied) for single-line shot, resync dialogue_items!
            work = dict(patch)
            if "dialogue_items" in work:
                tmp = self._sync_dialogue_fields({**cur_shot, **work})
                work["dialogue_items"] = tmp["dialogue_items"]
                work["dialogue_speaker"] = tmp["dialogue_speaker"]
                work["dialogue_text"] = tmp["dialogue_text"]
                work["sound_type"] = tmp["sound_type"]
            elif any(k in work for k in ("dialogue_speaker", "dialogue_text", "sound_type")):
                # Preserve existing id, speaking_performance & companion_reactions on single-line shot!
                existing_items = cur_shot.get("dialogue_items") or []
                if len(existing_items) <= 1 or "dialogue_text" in work or "dialogue_speaker" in work:
                    txt_raw = str(work.get("dialogue_text", cur_shot.get("dialogue_text", "")))
                    txt = txt_raw if txt_raw.strip() else ""
                    sp = str(work.get("dialogue_speaker", cur_shot.get("dialogue_speaker", ""))).strip()
                    st = str(work.get("sound_type", cur_shot.get("sound_type", "画内对白"))).strip()
                    prev_id = existing_items[0].get("id") if len(existing_items) == 1 else None
                    prev_line_id = existing_items[0].get("line_id", "") if len(existing_items) == 1 else ""
                    prev_perf = existing_items[0].get("speaking_performance", "") if len(existing_items) == 1 else ""
                    prev_reacts = existing_items[0].get("companion_reactions", []) if len(existing_items) == 1 else []
                    work["dialogue_items"] = (
                        [self._normalize_dialogue_item({
                            "id": prev_id,
                            "line_id": prev_line_id,
                            "speaker": sp,
                            "text": txt,
                            "sound_type": st,
                            "speaking_performance": prev_perf,
                            "companion_reactions": prev_reacts,
                        })]
                        if (txt or sp or prev_perf or prev_reacts)
                        else []
                    )

            if "measured_audio_sec" in work:
                raw_m = work["measured_audio_sec"]
                if raw_m is None or str(raw_m).strip() == "" or float(raw_m) <= 0:
                    work["measured_audio_sec"] = None
                else:
                    work["measured_audio_sec"] = float(raw_m)
                if "audio_review_needed" not in work:
                    work["audio_review_needed"] = False
                    work["audio_review_reason"] = ""
            if "empty_shot_sec" in work:
                work["empty_shot_sec"] = max(0.0, float(work["empty_shot_sec"] or 0.0))
            if "extra_action_sec" in work:
                work["extra_action_sec"] = max(0.0, float(work["extra_action_sec"] or 0.0))
            if work.get("is_empty_shot") and "empty_shot_sec" not in work and not cur_shot.get("empty_shot_sec"):
                work["empty_shot_sec"] = 1.0

            if work.get("voiceover_covered") is False:
                work["covered_by_shot_id"] = ""
                work["coverage_warning"] = ""
            elif work.get("voiceover_covered") is True:
                work["coverage_warning"] = ""
                if not work.get("covered_by_shot_id"):
                    # Bind covered_by_shot_id to nearest preceding shot with spoken chars in this segment
                    seg_rows = conn.execute(
                        "SELECT * FROM shots WHERE segment_id = ? ORDER BY sort_order ASC, created_at ASC",
                        (cur_row["segment_id"],),
                    ).fetchall()
                    nearest_src = ""
                    for sr in seg_rows:
                        if sr["id"] == shot_id:
                            break
                        if count_shot_spoken_chars(self._row_to_shot(sr)) > 0:
                            nearest_src = sr["id"]
                    if nearest_src:
                        work["covered_by_shot_id"] = nearest_src

            # Normalize composition fields when present
            if "in_frame_characters" in work:
                work["in_frame_characters"] = normalize_in_frame_characters(work["in_frame_characters"])
            if "off_frame_characters" in work:
                work["off_frame_characters"] = normalize_off_frame_characters(work["off_frame_characters"])
            if "foreground_characters" in work:
                work["foreground_characters"] = normalize_foreground_characters(work["foreground_characters"])
                if "foreground_status" not in work and work["foreground_characters"]:
                    work["foreground_status"] = "specified"
            if "foreground_status" in work:
                fgs = str(work["foreground_status"] or "unconfirmed").strip()
                work["foreground_status"] = fgs if fgs in ("unconfirmed", "none", "specified") else "unconfirmed"
                if work["foreground_status"] == "none" and "foreground_characters" not in work:
                    work["foreground_characters"] = []
            if "eyelines" in work:
                work["eyelines"] = normalize_eyelines(work["eyelines"])
            if "entry_mode" in work:
                em = str(work["entry_mode"] or "cut").strip()
                work["entry_mode"] = em if em in ("cut", "continuous") else "cut"
            if "timeline_beats" in work:
                work["timeline_beats"] = normalize_timeline_beats(work["timeline_beats"])
            # Clear recheck flag automatically once user confirms/updates composition
            if any(k in work for k in ("in_frame_characters", "off_frame_characters", "foreground_status", "foreground_characters", "eyelines", "entry_mode", "composition_recheck_needed")) and "composition_recheck_needed" not in work:
                work["composition_recheck_needed"] = False
                work["composition_recheck_reason"] = ""

            timing_trigger_keys = (
                "dialogue_items", "dialogue_text", "is_empty_shot", "voiceover_covered",
                "covered_by_shot_id", "empty_shot_sec", "extra_action_sec", "measured_audio_sec",
            )
            if (
                timing_mode == "v2"
                and any(k in work for k in timing_trigger_keys)
                and "estimated_duration_sec" not in work
                and "estimated_duration_sec" not in (cur_shot.get("locked_fields") or [])
            ):
                simulated = {**cur_shot, **work}
                sim_timing = compute_shot_timing(simulated, timing_mode="v2")
                work["estimated_duration_sec"] = round(sim_timing["effective_duration_sec_raw"], 1)

            scalar_cols = [
                "shot_code", "sort_order", "source_origin", "source_quote",
                "subject_action", "shot_size", "start_subject", "end_subject", "start_shot_size", "end_shot_size", "camera_position", "angle", "camera_move",
                "lighting", "focus_depth",
                "sound_type", "dialogue_speaker", "dialogue_text", "audio_bridge",
                "cut_in", "cut_out", "estimated_duration_sec", "covered_by_shot_id",
                "empty_shot_sec", "extra_action_sec", "measured_audio_sec", "legacy_duration_sec", "coverage_warning",
                "foreground_status", "entry_mode", "reference_usage", "composition_recheck_reason",
                "audio_review_reason", "audience_gain", "director_note",
            ]
            sets = []
            vals = []
            for col in scalar_cols:
                if col in work:
                    sets.append(f"{col} = ?")
                    vals.append(work[col])
            for json_k, json_col in [
                ("dialogue_items", "dialogue_items_json"),
                ("in_frame_characters", "in_frame_characters_json"),
                ("off_frame_characters", "off_frame_characters_json"),
                ("foreground_characters", "foreground_characters_json"),
                ("eyelines", "eyelines_json"),
                ("timeline_beats", "timeline_beats_json"),
            ]:
                if json_k in work:
                    sets.append(f"{json_col} = ?")
                    vals.append(json.dumps(work[json_k] or [], ensure_ascii=False))
            for bool_k in ("is_director_suggestion", "is_empty_shot", "voiceover_covered", "composition_recheck_needed", "audio_review_needed", "locked"):
                if bool_k in work:
                    sets.append(f"{bool_k} = ?")
                    vals.append(1 if work[bool_k] else 0)
            if "locked_fields" in work:
                sets.append("locked_fields_json = ?")
                vals.append(json.dumps(work["locked_fields"] or [], ensure_ascii=False))
            if not sets:
                return cur_shot
            sets.append("updated_at = ?")
            vals.append(ts)
            vals.append(shot_id)
            conn.execute(f"UPDATE shots SET {', '.join(sets)} WHERE id = ?", vals)
            self._reconcile_segment_voiceover_coverage(conn, cur_row["segment_id"], ts=ts)
            row = conn.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()
            conn.execute("UPDATE segments SET updated_at = ? WHERE id = ?", (ts, row["segment_id"]))
            sh = self._row_to_shot(row)
            sh["timing"] = compute_shot_timing(sh, timing_mode=timing_mode)
            return sh

    def preview_project_timing_v2(self, project_id: str) -> dict | None:
        """Preview v2 voiceover + empty-shot timing calculations on any project without mutating DB."""
        tree = self.get_project_tree(project_id)
        if not tree:
            return None
        current_mode = tree.get("timing_mode") or "legacy"
        seg_previews = []
        proj_current_raw = 0.0
        proj_preview_raw = 0.0
        for ep in tree.get("episodes") or []:
            for seg in ep.get("segments") or []:
                shots = seg.get("shots") or []
                cur_sum = seg.get("timing_summary") or {}
                prev_timings, prev_sum = compute_segment_timing_summary(shots, timing_mode=current_mode, preview_v2=True)
                shot_rows = []
                seg_effective_preview_raw = 0.0
                for sh, pt in zip(shots, prev_timings):
                    is_locked_dur = bool(sh.get("locked")) or ("estimated_duration_sec" in (sh.get("locked_fields") or []))
                    cur_dur = float(sh.get("estimated_duration_sec") or 0.0)
                    next_dur_raw = cur_dur if is_locked_dur else pt["effective_duration_sec_raw"]
                    seg_effective_preview_raw += next_dur_raw
                    shot_rows.append({
                        "shot_id": sh["id"],
                        "shot_code": sh.get("shot_code") or "",
                        "subject_action": (sh.get("subject_action") or "")[:60],
                        "spoken_char_count": pt["spoken_char_count"],
                        "voiceover_sec": pt["voiceover_sec"],
                        "is_empty_shot": pt["is_empty_shot"],
                        "voiceover_covered": pt["voiceover_covered"],
                        "independent_empty_sec": pt["independent_empty_sec"],
                        "extra_action_sec": pt["extra_action_sec"],
                        "has_measured_audio": pt["has_measured_audio"],
                        "measured_audio_sec": pt["measured_audio_sec"],
                        "current_duration_sec": round(cur_dur, 1),
                        "preview_duration_sec": round(next_dur_raw, 1),
                        "locked": bool(sh.get("locked")),
                        "locked_duration": is_locked_dur,
                        "will_update": not is_locked_dur,
                    })
                proj_current_raw += float(cur_sum.get("total_duration_sec_raw") or 0.0)
                proj_preview_raw += seg_effective_preview_raw
                seg_previews.append({
                    "episode_id": ep["id"],
                    "ep_number": ep.get("ep_number") or "",
                    "segment_id": seg["id"],
                    "seg_code": seg.get("seg_code") or "",
                    "title": seg.get("title") or "",
                    "current_total_sec": cur_sum.get("total_duration_sec", 0.0),
                    "preview_total_sec": round(seg_effective_preview_raw, 1),
                    "preview_summary": prev_sum,
                    "shots": shot_rows,
                })
        return {
            "project_id": tree["id"],
            "project_name": tree["name"],
            "current_timing_mode": current_mode,
            "current_project_total_sec": round(proj_current_raw, 1),
            "preview_project_total_sec": round(proj_preview_raw, 1),
            "segments": seg_previews,
        }

    def apply_project_timing_v2(self, project_id: str) -> dict | None:
        """Apply v2 timing rule to a legacy project while preserving manual dialogue, speakers, order, legacy durations & locks."""
        tree = self.get_project_tree(project_id)
        if not tree:
            return None
        ts = now_iso()
        current_mode = tree.get("timing_mode") or "legacy"
        with self.connect() as conn:
            conn.execute("UPDATE projects SET timing_mode = 'v2', updated_at = ? WHERE id = ?", (ts, project_id))
            for ep in tree.get("episodes") or []:
                for seg in ep.get("segments") or []:
                    shots = seg.get("shots") or []
                    prev_timings, _ = compute_segment_timing_summary(shots, timing_mode=current_mode, preview_v2=True)
                    for sh, pt in zip(shots, prev_timings):
                        legacy_saved = sh.get("legacy_duration_sec")
                        if legacy_saved is None:
                            legacy_saved = float(sh.get("estimated_duration_sec") or 0.0)
                        is_locked_dur = bool(sh.get("locked")) or ("estimated_duration_sec" in (sh.get("locked_fields") or []))
                        if is_locked_dur:
                            conn.execute(
                                "UPDATE shots SET legacy_duration_sec = ?, updated_at = ? WHERE id = ?",
                                (legacy_saved, ts, sh["id"]),
                            )
                        else:
                            conn.execute(
                                """
                                UPDATE shots
                                SET is_empty_shot = ?,
                                    voiceover_covered = ?,
                                    covered_by_shot_id = ?,
                                    empty_shot_sec = ?,
                                    extra_action_sec = ?,
                                    estimated_duration_sec = ?,
                                    legacy_duration_sec = ?,
                                    updated_at = ?
                                WHERE id = ?
                                """,
                                (
                                    1 if pt["is_empty_shot"] else 0,
                                    1 if pt["voiceover_covered"] else 0,
                                    str(pt["covered_by_shot_id"] or ""),
                                    float(pt["empty_shot_sec"] if pt["empty_shot_sec"] is not None else 1.0),
                                    float(pt["extra_action_sec_raw"]),
                                    round(pt["effective_duration_sec_raw"], 1),
                                    legacy_saved,
                                    ts,
                                    sh["id"],
                                ),
                            )
        return self.get_project_tree(project_id)

    def update_shot_performance(
        self,
        shot_id: str,
        perf_items: list[dict],
        expected_dialogue_version: str | None = None,
    ) -> tuple[dict | None, str | None, str | None]:
        """Update ONLY speaking_performance & companion_reactions on existing dialogue_items.
        Never alters id, speaker, verbatim text, sound_type, sort_order, locked, or locked_fields.
        Validates expected_dialogue_version and matches strictly by stable item id when supplied."""
        ts = now_iso()
        with self.connect() as conn:
            cur_row = conn.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()
            if not cur_row:
                return None, "not_found", "镜头不存在"
            cur_shot = self._row_to_shot(cur_row)
            existing_items = list(cur_shot.get("dialogue_items") or [])
            current_version = cur_shot.get("dialogue_version") or self.compute_dialogue_version(existing_items)

            if expected_dialogue_version is not None and str(expected_dialogue_version).strip():
                if str(expected_dialogue_version).strip() != current_version:
                    return (
                        cur_shot,
                        "stale_dialogue_version",
                        "该镜对白条目、说话人或顺序已被其他窗口修改，请刷新页面后再保存表演说明（原台词、说话人与顺序已保留）。",
                    )

            has_ids = any(isinstance(p, dict) and str(p.get("id") or "").strip() for p in (perf_items or []))
            if has_ids:
                by_id = {it["id"]: it for it in existing_items if it.get("id")}
                seen_ids = set()
                for p in (perf_items or []):
                    if not isinstance(p, dict):
                        continue
                    pid = str(p.get("id") or "").strip()
                    if not pid or pid not in by_id or pid in seen_ids:
                        return (
                            cur_shot,
                            "stale_dialogue_version",
                            "对白条目 ID 已变更或顺序已失效，请刷新页面后再保存表演说明（原台词、说话人与顺序已保留）。",
                        )
                    seen_ids.add(pid)
                for p in (perf_items or []):
                    if not isinstance(p, dict):
                        continue
                    target = by_id[str(p.get("id")).strip()]
                    if "speaking_performance" in p:
                        target["speaking_performance"] = str(p.get("speaking_performance") or "").strip()
                    if "companion_reactions" in p:
                        target["companion_reactions"] = self._normalize_companion_reactions(p.get("companion_reactions"))
            else:
                for idx, item in enumerate(existing_items):
                    if idx < len(perf_items) and isinstance(perf_items[idx], dict):
                        p = perf_items[idx]
                        if "speaking_performance" in p:
                            item["speaking_performance"] = str(p.get("speaking_performance") or "").strip()
                        if "companion_reactions" in p:
                            item["companion_reactions"] = self._normalize_companion_reactions(p.get("companion_reactions"))

            conn.execute(
                "UPDATE shots SET dialogue_items_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(existing_items, ensure_ascii=False), ts, shot_id),
            )
            conn.execute("UPDATE segments SET updated_at = ? WHERE id = ?", (ts, cur_shot["segment_id"]))
            row = conn.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()
            return self._row_to_shot(row), None, None

    def _reconcile_segment_voiceover_coverage(self, conn: sqlite3.Connection, segment_id: str, ts: str | None = None) -> list[str]:
        """Re-verify voiceover coverage sources across segment shot order.
        If a covered empty shot lost its voiceover source (deleted, cleared, or moved after it),
        restore default empty shot duration (1.0s), clear coverage, and record a prompt to re-link."""
        ts = ts or now_iso()
        timing_mode = self._get_segment_timing_mode(conn, segment_id)
        rows = conn.execute(
            "SELECT * FROM shots WHERE segment_id = ? ORDER BY sort_order ASC, created_at ASC",
            (segment_id,),
        ).fetchall()
        valid_sources: dict[str, str] = {}
        last_source_id: str | None = None
        warnings: list[str] = []

        for r in rows:
            sh = self._row_to_shot(r)
            spoken = count_shot_spoken_chars(sh)
            if sh.get("voiceover_covered"):
                cov_id = str(sh.get("covered_by_shot_id") or "").strip()
                source_lost = (bool(cov_id) and cov_id not in valid_sources) or (not cov_id and not last_source_id)
                if source_lost:
                    is_empty = bool(sh.get("is_empty_shot"))
                    unit_sec = float(sh.get("empty_shot_sec") if sh.get("empty_shot_sec") is not None else 1.0)
                    if is_empty and unit_sec <= 0:
                        unit_sec = 1.0
                    sim = {
                        **sh,
                        "voiceover_covered": False,
                        "covered_by_shot_id": "",
                        "empty_shot_sec": unit_sec,
                    }
                    t = compute_shot_timing(sim, timing_mode=timing_mode)
                    warn_msg = f"镜{sh['shot_code']}原关联的口播来源已删除、清空或调序移至其后，已恢复默认独立空镜时长（{t['effective_duration_sec']:.1f} 秒），请确认是否重新关联口播来源。"
                    is_locked_dur = bool(sh.get("locked")) or ("estimated_duration_sec" in (sh.get("locked_fields") or []))
                    new_est = sh.get("estimated_duration_sec") if is_locked_dur else round(t["effective_duration_sec_raw"], 1)
                    conn.execute(
                        """
                        UPDATE shots
                        SET voiceover_covered = 0,
                            covered_by_shot_id = '',
                            empty_shot_sec = ?,
                            estimated_duration_sec = ?,
                            coverage_warning = ?,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (unit_sec, float(new_est or 0.0), warn_msg, ts, sh["id"]),
                    )
                    warnings.append(warn_msg)
                elif not cov_id and last_source_id:
                    conn.execute(
                        "UPDATE shots SET covered_by_shot_id = ?, coverage_warning = '' WHERE id = ?",
                        (last_source_id, sh["id"]),
                    )
                elif sh.get("coverage_warning"):
                    conn.execute(
                        "UPDATE shots SET coverage_warning = '' WHERE id = ?",
                        (sh["id"],),
                    )
            if spoken > 0:
                valid_sources[sh["id"]] = str(sh.get("shot_code") or "")
                last_source_id = sh["id"]
        return warnings

    def delete_shot_with_reconcile(self, shot_id: str) -> tuple[bool, str | None, list[str]]:
        ts = now_iso()
        with self.connect() as conn:
            row = conn.execute("SELECT segment_id FROM shots WHERE id = ?", (shot_id,)).fetchone()
            if not row:
                return False, None, []
            seg_id = row["segment_id"]
            conn.execute("DELETE FROM shots WHERE id = ?", (shot_id,))
            remaining = conn.execute(
                "SELECT id FROM shots WHERE segment_id = ? ORDER BY sort_order ASC, created_at ASC",
                (seg_id,),
            ).fetchall()
            for idx, r in enumerate(remaining):
                conn.execute("UPDATE shots SET sort_order = ? WHERE id = ?", (idx, r["id"]))
            warnings = self._reconcile_segment_voiceover_coverage(conn, seg_id, ts=ts)
            conn.execute("UPDATE segments SET updated_at = ? WHERE id = ?", (ts, seg_id))
            return True, seg_id, warnings

    def delete_shot(self, shot_id: str) -> bool:
        ok, _, _ = self.delete_shot_with_reconcile(shot_id)
        return ok

    def reorder_shots_with_reconcile(self, segment_id: str, shot_ids: list[str]) -> tuple[list[dict], list[str]]:
        ts = now_iso()
        with self.connect() as conn:
            for idx, shid in enumerate(shot_ids):
                conn.execute(
                    "UPDATE shots SET sort_order = ?, updated_at = ? WHERE id = ? AND segment_id = ?",
                    (idx, ts, shid, segment_id),
                )
            warnings = self._reconcile_segment_voiceover_coverage(conn, segment_id, ts=ts)
            rows = conn.execute(
                "SELECT * FROM shots WHERE segment_id = ? ORDER BY sort_order ASC, created_at ASC",
                (segment_id,),
            ).fetchall()
            conn.execute("UPDATE segments SET updated_at = ? WHERE id = ?", (ts, segment_id))
            return [self._row_to_shot(r) for r in rows], warnings

    def reorder_shots(self, segment_id: str, shot_ids: list[str]) -> list[dict]:
        shots, _ = self.reorder_shots_with_reconcile(segment_id, shot_ids)
        return shots

    def preview_dialogue_line_sync(
        self,
        segment_id: str,
        line_id: str,
        new_text: str | None = None,
        confirmed_shot_ids: list[str] | None = None,
    ) -> dict | None:
        seg = self.get_segment(segment_id)
        if not seg:
            return None
        return build_dialogue_sync_preview(
            seg,
            line_id=line_id,
            new_text=new_text,
            confirmed_shot_ids=confirmed_shot_ids,
            timing_mode=seg.get("timing_mode") or "v2",
        )

    def commit_dialogue_line_sync(
        self,
        segment_id: str,
        line_id: str,
        new_text: str,
        expected_segment_updated_at: str | None = None,
        expected_shot_versions: dict[str, str] | None = None,
        confirmed_shot_ids: list[str] | None = None,
        split_allocations: list[dict] | None = None,
    ) -> tuple[dict | None, str | None, str | None, dict | None]:
        """Atomically update finalized dialogue line, matching quote in source_text (preserving original_source_text),
        all linked shots (with timing recalc & measured-audio review flagging), and cached candidate_plans/supplements."""
        raw_new = "" if new_text is None else str(new_text)
        if not raw_new.strip():
            return None, "empty_text", "台词内容不能为空。", None

        ts = now_iso()
        with self.connect() as conn:
            seg_row = conn.execute("SELECT * FROM segments WHERE id = ?", (segment_id,)).fetchone()
            if not seg_row:
                return None, "not_found", "段落不存在", None
            seg = self._row_to_segment(seg_row)
            timing_mode = self._get_segment_timing_mode(conn, segment_id)

            if expected_segment_updated_at and str(expected_segment_updated_at).strip() != str(seg.get("updated_at") or "").strip():
                return (
                    None,
                    "stale_conflict",
                    "本段内容或台词已在另一窗口被修改，已拦截本次覆盖并保留您的编辑草稿，请先刷新或核对后再保存。",
                    {"segment_updated_at": seg.get("updated_at")},
                )

            shot_rows = conn.execute(
                "SELECT * FROM shots WHERE segment_id = ? ORDER BY sort_order ASC, created_at ASC",
                (segment_id,),
            ).fetchall()
            shots = [self._row_to_shot(r) for r in shot_rows]
            seg["shots"] = shots
            lines, _, _ = ensure_segment_dialogue_bindings(seg)
            seg["dialogue_lines"] = lines

            target_idx = next((i for i, dl in enumerate(lines) if dl.get("id") == line_id), -1)
            if target_idx == -1:
                return None, "not_found", f"未找到台词条目：{line_id}", None

            alloc_shot_ids = (
                [str(a.get("shot_id") or "") for a in split_allocations if a.get("shot_id")]
                if split_allocations is not None
                else None
            )
            eff_confirmed = confirmed_shot_ids if confirmed_shot_ids is not None else alloc_shot_ids
            res = resolve_dialogue_line_targets(seg, line_id, confirmed_shot_ids=eff_confirmed)
            if res["binding_status"] != "resolved":
                preview = build_dialogue_sync_preview(seg, line_id, raw_new, timing_mode=timing_mode)
                return None, "ambiguous_binding", res["binding_reason"], preview

            target_dl = lines[target_idx]
            old_text = str(target_dl.get("text") or "")
            sp = str(target_dl.get("speaker") or "").strip()
            refs = res["refs"]

            # Build per-target assignment map
            alloc_by_key: dict[tuple[str, str], dict] = {}
            alloc_by_shot: dict[str, dict] = {}
            for a in (split_allocations or []):
                sid = str(a.get("shot_id") or "").strip()
                iid = str(a.get("item_id") or "").strip()
                if sid:
                    alloc_by_key[(sid, iid)] = a
                    alloc_by_shot[sid] = a

            # Check concurrent dialogue_version and lock status across ALL affected shots BEFORE writing anything!
            shot_by_id = {sh["id"]: sh for sh in shots}
            target_shots_ordered: list[dict] = []
            seen_sids: set[str] = set()
            for r in refs:
                sid = r["shot"]["id"]
                if sid not in seen_sids:
                    seen_sids.add(sid)
                    target_shots_ordered.append(shot_by_id[sid])

            if expected_shot_versions:
                for sh in target_shots_ordered:
                    exp_v = expected_shot_versions.get(sh["id"])
                    if exp_v and exp_v != sh.get("dialogue_version"):
                        return (
                            None,
                            "stale_conflict",
                            f"镜{sh.get('shot_code', '')}的对白已被另一窗口修改，已拦截本次保存并保留您的编辑草稿。",
                            {"shot_id": sh["id"], "shot_code": sh.get("shot_code")},
                        )

            locked_errs = []
            for sh in target_shots_ordered:
                if sh.get("locked"):
                    locked_errs.append(f"镜{sh.get('shot_code', '')}已整镜锁定")
                else:
                    lf = set(sh.get("locked_fields") or [])
                    if lf & {"dialogue_text", "dialogue_items", "dialogue_speaker"}:
                        locked_errs.append(f"镜{sh.get('shot_code', '')}的对白字段已锁定")
            if locked_errs:
                return (
                    None,
                    "locked_conflict",
                    "存在锁定冲突，本次修改未落库（编辑草稿已保留）：" + "；".join(locked_errs),
                    {"locked_reasons": locked_errs},
                )

            # Determine text assignment for each ref
            preview_info = build_dialogue_sync_preview(seg, line_id, raw_new, confirmed_shot_ids=eff_confirmed, timing_mode=timing_mode)
            suggested_by_key = {(a["shot_id"], a["item_id"]): a["suggested_text"] for a in preview_info["affected_shots"]}
            suggested_by_shot = {a["shot_id"]: a["suggested_text"] for a in preview_info["affected_shots"]}

            # 1. Backup original_source_text if not yet stored, then replace ONLY the target quote in source_text
            orig_src = seg.get("original_source_text") or ""
            cur_src = seg.get("source_text") or ""
            if not orig_src and cur_src:
                orig_src = cur_src
            new_src, src_replaced = replace_quote_in_source_text(
                cur_src,
                old_text,
                raw_new,
                occurrence_index=res["occurrence_index"],
                speaker=sp,
            )

            # 2. Update dialogue_lines entry in place
            target_dl["text"] = raw_new
            for i in range(len(lines)):
                lines[i]["occurrence_index"] = compute_line_occurrence_index(lines, i)

            # 3. Update every linked shot atomically (preserving shot_size, camera, lighting, performance, reactions)
            updated_shot_payloads: dict[str, dict] = {}
            measured_review_codes: list[str] = []
            over_3s_shots: list[dict] = []

            refs_by_shot: dict[str, list[dict]] = {}
            for r in refs:
                refs_by_shot.setdefault(r["shot"]["id"], []).append(r)

            for sh in target_shots_ordered:
                sid = sh["id"]
                items = [dict(it) for it in (sh.get("dialogue_items") or [])]
                s_refs = refs_by_shot.get(sid) or []
                for r in s_refs:
                    it_ref = r["item"]
                    iid = str((it_ref or {}).get("id") or "").strip()
                    alloc = alloc_by_key.get((sid, iid)) or alloc_by_shot.get(sid)
                    if alloc and alloc.get("text") is not None:
                        assigned_txt = str(alloc["text"])
                    else:
                        assigned_txt = suggested_by_key.get((sid, iid), suggested_by_shot.get(sid, raw_new))
                    if not assigned_txt.strip():
                        assigned_txt = raw_new

                    matched_item = None
                    if iid:
                        matched_item = next((x for x in items if str(x.get("id") or "") == iid), None)
                    if matched_item is None and items:
                        matched_item = next(
                            (x for x in items if str(x.get("line_id") or "") == line_id),
                            next((x for x in items if not sp or str(x.get("speaker") or "").strip() == sp), items[0]),
                        )
                    if matched_item is not None:
                        matched_item["text"] = assigned_txt
                        matched_item["line_id"] = line_id
                        if sp and not matched_item.get("speaker"):
                            matched_item["speaker"] = sp
                    else:
                        items.append(self._normalize_dialogue_item({
                            "line_id": line_id,
                            "speaker": sp,
                            "text": assigned_txt,
                            "sound_type": target_dl.get("type") or sh.get("sound_type") or "画内对白",
                        }))

                synced = self._sync_dialogue_fields({**sh, "dialogue_items": items})
                new_items = synced["dialogue_items"]
                new_sp = synced["dialogue_speaker"]
                new_dlg_txt = synced["dialogue_text"]
                new_sound = synced["sound_type"]

                # Sync source_quote / audio_bridge / cut_in / cut_out only if they directly quote old_text
                new_quote = str(sh.get("source_quote") or "")
                if old_text and old_text in new_quote:
                    new_quote = new_quote.replace(old_text, assigned_txt if len(s_refs) == 1 else raw_new)

                new_bridge = str(sh.get("audio_bridge") or "")
                new_cut_in = str(sh.get("cut_in") or "")
                new_cut_out = str(sh.get("cut_out") or "")
                if old_text:
                    if old_text in new_bridge:
                        new_bridge = new_bridge.replace(old_text, raw_new)
                    if old_text in new_cut_in:
                        new_cut_in = new_cut_in.replace(old_text, raw_new)
                    if old_text in new_cut_out:
                        new_cut_out = new_cut_out.replace(old_text, raw_new)

                # Recalculate timing & flag measured audio review
                sim = {**sh, "dialogue_items": new_items, "dialogue_speaker": new_sp, "dialogue_text": new_dlg_txt, "sound_type": new_sound}
                has_measured = bool(sh.get("measured_audio_sec") is not None and float(sh.get("measured_audio_sec") or 0) > 0)
                eff_mode = "v2" if not has_measured else timing_mode
                tm = compute_shot_timing(sim, timing_mode=eff_mode)

                is_dur_locked = "estimated_duration_sec" in (sh.get("locked_fields") or [])
                new_est = float(sh.get("estimated_duration_sec") or 0.0) if (is_dur_locked or has_measured) else round(tm["effective_duration_sec_raw"], 1)
                audio_rev_needed = 1 if has_measured else (1 if sh.get("audio_review_needed") else 0)
                audio_rev_reason = (
                    "台词已定稿改字，请复核实测音频与新台词长度是否一致"
                    if has_measured
                    else str(sh.get("audio_review_reason") or "")
                )
                if has_measured:
                    measured_review_codes.append(str(sh.get("shot_code") or ""))
                if tm["effective_duration_sec_raw"] > 3.0 + 1e-9:
                    over_3s_shots.append({
                        "shot_id": sid,
                        "shot_code": str(sh.get("shot_code") or ""),
                        "estimated_duration_sec": tm["effective_duration_sec"],
                    })

                conn.execute(
                    """
                    UPDATE shots
                    SET dialogue_speaker = ?,
                        dialogue_text = ?,
                        dialogue_items_json = ?,
                        sound_type = ?,
                        source_quote = ?,
                        audio_bridge = ?,
                        cut_in = ?,
                        cut_out = ?,
                        estimated_duration_sec = ?,
                        audio_review_needed = ?,
                        audio_review_reason = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        new_sp,
                        new_dlg_txt,
                        json.dumps(new_items, ensure_ascii=False),
                        new_sound,
                        new_quote,
                        new_bridge,
                        new_cut_in,
                        new_cut_out,
                        new_est,
                        audio_rev_needed,
                        audio_rev_reason,
                        ts,
                        sid,
                    ),
                )
                updated_shot_payloads[sid] = {
                    "dialogue_speaker": new_sp,
                    "dialogue_text": new_dlg_txt,
                    "dialogue_items": new_items,
                    "sound_type": new_sound,
                    "source_quote": new_quote,
                    "estimated_duration_sec": new_est,
                }

            # 4. Keep cached candidate_plans & supplement_suggestions aligned so switching/adopting uses finalized lines
            plans = dict(seg.get("candidate_plans") or {})
            plans_changed = False
            for skey in ("schemeA", "schemeB"):
                sch = plans.get(skey)
                if not isinstance(sch, dict):
                    continue
                for csh in (sch.get("shots") or []):
                    src_sid = csh.get("source_shot_id") or csh.get("id")
                    if src_sid in updated_shot_payloads:
                        upd = updated_shot_payloads[src_sid]
                        csh["dialogue_speaker"] = upd["dialogue_speaker"]
                        csh["dialogue_text"] = upd["dialogue_text"]
                        csh["dialogue_items"] = upd["dialogue_items"]
                        csh["estimated_duration_sec"] = upd["estimated_duration_sec"]
                        if old_text and old_text in str(csh.get("source_quote") or ""):
                            csh["source_quote"] = str(csh["source_quote"]).replace(old_text, raw_new)
                        plans_changed = True

            sups = list(seg.get("supplement_suggestions") or [])
            sups_changed = False
            if old_text:
                for sup in sups:
                    if isinstance(sup, dict) and old_text in str(sup.get("source_quote") or ""):
                        sup["source_quote"] = str(sup["source_quote"]).replace(old_text, raw_new)
                        sups_changed = True

            seg_sets = [
                "source_text = ?",
                "original_source_text = ?",
                "dialogue_lines_json = ?",
                "updated_at = ?",
            ]
            seg_vals = [
                new_src,
                orig_src,
                json.dumps(lines, ensure_ascii=False),
                ts,
            ]
            if plans_changed:
                seg_sets.append("candidate_plans_json = ?")
                seg_vals.append(json.dumps(plans, ensure_ascii=False))
            if sups_changed:
                seg_sets.append("supplement_suggestions_json = ?")
                seg_vals.append(json.dumps(sups, ensure_ascii=False))
            seg_vals.append(segment_id)
            conn.execute(f"UPDATE segments SET {', '.join(seg_sets)} WHERE id = ?", seg_vals)
            conn.execute(
                """
                UPDATE projects SET updated_at = ?
                WHERE id = (SELECT e.project_id FROM episodes e JOIN segments s ON s.episode_id = e.id WHERE s.id = ?)
                """,
                (ts, segment_id),
            )

        updated_seg = self.get_segment(segment_id)
        # Re-check all shots in updated_seg for >3s markers (prioritize newly updated ones + segment overview)
        all_over_3s = [
            {
                "shot_id": s["id"],
                "shot_code": s.get("shot_code") or "",
                "estimated_duration_sec": (s.get("timing") or {}).get("effective_duration_sec", s.get("estimated_duration_sec")),
            }
            for s in ((updated_seg or {}).get("shots") or [])
            if float(((s.get("timing") or {}).get("effective_duration_sec_raw") or s.get("estimated_duration_sec") or 0.0)) > 3.0 + 1e-9
        ]
        summary = {
            "line_id": line_id,
            "old_text": old_text,
            "new_text": raw_new,
            "source_quote_updated": src_replaced,
            "affected_shot_codes": [sh.get("shot_code") or "" for sh in target_shots_ordered],
            "affected_shot_ids": [sh["id"] for sh in target_shots_ordered],
            "measured_review_shots": measured_review_codes,
            "over_3s_shots": over_3s_shots,
            "all_over_3s_shots": all_over_3s,
            "timing_summary": (updated_seg or {}).get("timing_summary") or {},
        }
        return updated_seg, None, None, summary

    def duplicate_project(self, project_id: str, new_name: str | None = None) -> dict | None:
        """Create an independent full copy of an existing project (episodes, segments, shots, backup source, plans)."""
        src = self.get_project_tree(project_id)
        if not src:
            return None
        ts = now_iso()
        copy_name = (new_name or "").strip() or f"{src['name']}（副本）"
        new_pid = gen_id("proj")
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO projects(id, name, description, is_demo, timing_mode, created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
                (new_pid, copy_name, src.get("description") or "", 0, src.get("timing_mode") or "v2", ts, ts),
            )
            for ep_idx, ep in enumerate(src.get("episodes") or []):
                new_eid = gen_id("ep")
                conn.execute(
                    "INSERT INTO episodes(id, project_id, ep_number, title, sort_order, created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
                    (new_eid, new_pid, ep.get("ep_number") or f"第{ep_idx + 1}集", ep.get("title") or "", ep_idx, ts, ts),
                )
                for seg_idx, seg in enumerate(ep.get("segments") or []):
                    new_sid = gen_id("seg")
                    # Preserve shot ID mappings for covered_by_shot_id inside the segment copy
                    old_shots = seg.get("shots") or []
                    shot_id_map = {sh["id"]: gen_id("shot") for sh in old_shots}
                    new_plans = json.loads(json.dumps(seg.get("candidate_plans") or {}, ensure_ascii=False))
                    for skey in ("schemeA", "schemeB"):
                        if isinstance(new_plans.get(skey), dict):
                            for csh in new_plans[skey].get("shots") or []:
                                if csh.get("id") in shot_id_map:
                                    csh["id"] = shot_id_map[csh["id"]]
                                if csh.get("source_shot_id") in shot_id_map:
                                    csh["source_shot_id"] = shot_id_map[csh["source_shot_id"]]
                    conn.execute(
                        """
                        INSERT INTO segments(
                            id, episode_id, seg_code, title, sort_order, source_text, original_source_text,
                            dialogue_lines_json, action_notes, plan_status,
                            candidate_plans_json, supplement_suggestions_json, created_at, updated_at
                        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """,
                        (
                            new_sid,
                            new_eid,
                            seg.get("seg_code") or f"第{seg_idx + 1}段",
                            seg.get("title") or "",
                            seg_idx,
                            seg.get("source_text") or "",
                            seg.get("original_source_text") or seg.get("source_text") or "",
                            json.dumps(seg.get("dialogue_lines") or [], ensure_ascii=False),
                            seg.get("action_notes") or "",
                            seg.get("plan_status") or "unselected",
                            json.dumps(new_plans, ensure_ascii=False),
                            json.dumps(seg.get("supplement_suggestions") or [], ensure_ascii=False),
                            ts,
                            ts,
                        ),
                    )
                    for sh_idx, sh in enumerate(old_shots):
                        new_shid = shot_id_map[sh["id"]]
                        cov_id = shot_id_map.get(sh.get("covered_by_shot_id"), sh.get("covered_by_shot_id") or "")
                        conn.execute(
                            """
                            INSERT INTO shots(
                                id, segment_id, shot_code, sort_order, source_origin, is_director_suggestion,
                                source_quote, subject_action, shot_size, start_subject, end_subject, start_shot_size, end_shot_size, camera_position, angle, camera_move,
                                lighting, focus_depth,
                                sound_type, dialogue_speaker, dialogue_text, dialogue_items_json, audio_bridge, cut_in, cut_out,
                                estimated_duration_sec, is_empty_shot, voiceover_covered, covered_by_shot_id,
                                empty_shot_sec, extra_action_sec, measured_audio_sec, legacy_duration_sec, coverage_warning,
                                in_frame_characters_json, off_frame_characters_json, foreground_status, foreground_characters_json,
                                eyelines_json, entry_mode, timeline_beats_json, reference_usage,
                                composition_recheck_needed, composition_recheck_reason,
                                audio_review_needed, audio_review_reason,
                                audience_gain, director_note, locked, locked_fields_json, created_at, updated_at
                            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                            """,
                            (
                                new_shid, new_sid, sh.get("shot_code") or f"{sh_idx + 1:02d}", sh_idx,
                                sh.get("source_origin") or "manual", 1 if sh.get("is_director_suggestion") else 0,
                                sh.get("source_quote") or "", sh.get("subject_action") or "", sh.get("shot_size") or "中近景",
                                sh.get("start_subject") or "", sh.get("end_subject") or "", sh.get("start_shot_size") or "", sh.get("end_shot_size") or "",
                                sh.get("camera_position") or "", sh.get("angle") or "平视", sh.get("camera_move") or "",
                                sh.get("lighting") or "", sh.get("focus_depth") or "",
                                sh.get("sound_type") or "画内对白", sh.get("dialogue_speaker") or "", sh.get("dialogue_text") or "",
                                json.dumps(sh.get("dialogue_items") or [], ensure_ascii=False), sh.get("audio_bridge") or "",
                                sh.get("cut_in") or "", sh.get("cut_out") or "", float(sh.get("estimated_duration_sec") or 0.0),
                                1 if sh.get("is_empty_shot") else 0, 1 if sh.get("voiceover_covered") else 0, cov_id,
                                float(sh.get("empty_shot_sec") if sh.get("empty_shot_sec") is not None else 1.0),
                                float(sh.get("extra_action_sec") or 0.0), sh.get("measured_audio_sec"), sh.get("legacy_duration_sec"),
                                sh.get("coverage_warning") or "",
                                json.dumps(sh.get("in_frame_characters") or [], ensure_ascii=False),
                                json.dumps(sh.get("off_frame_characters") or [], ensure_ascii=False),
                                sh.get("foreground_status") or "unconfirmed",
                                json.dumps(sh.get("foreground_characters") or [], ensure_ascii=False),
                                json.dumps(sh.get("eyelines") or [], ensure_ascii=False),
                                sh.get("entry_mode") or "cut",
                                json.dumps(sh.get("timeline_beats") or [], ensure_ascii=False),
                                sh.get("reference_usage") or "",
                                1 if sh.get("composition_recheck_needed") else 0, sh.get("composition_recheck_reason") or "",
                                1 if sh.get("audio_review_needed") else 0, sh.get("audio_review_reason") or "",
                                sh.get("audience_gain") or "", sh.get("director_note") or "",
                                1 if sh.get("locked") else 0, json.dumps(sh.get("locked_fields") or [], ensure_ascii=False),
                                ts, ts,
                            ),
                        )
        return self.get_project_tree(new_pid)

    def search_in_project(self, project_id: str, query: str) -> list[dict]:
        q = (query or "").strip().lower()
        if not q:
            return []
        tree = self.get_project_tree(project_id)
        if not tree:
            return []
        hits = []
        for ep in tree["episodes"]:
            for seg in ep["segments"]:
                matched_shot = None
                snippet = ""
                match_type = ""
                for sh in seg["shots"]:
                    items_txt = " ".join(
                        f"{it.get('speaker', '')} {it.get('text', '')}"
                        for it in (sh.get("dialogue_items") or [])
                    )
                    hay_shot = " ".join([
                        sh.get("shot_code", ""),
                        sh.get("dialogue_speaker", ""),
                        sh.get("dialogue_text", ""),
                        items_txt,
                        sh.get("subject_action", ""),
                        sh.get("source_quote", ""),
                    ]).lower()
                    if q in hay_shot:
                        matched_shot = sh
                        snippet = sh.get("dialogue_text") or sh.get("subject_action") or sh.get("shot_code")
                        match_type = "镜头/台词"
                        break
                if not matched_shot and q in (seg.get("source_text") or "").lower():
                    idx = seg["source_text"].lower().find(q)
                    start = max(0, idx - 18)
                    end = min(len(seg["source_text"]), idx + len(q) + 32)
                    snippet = seg["source_text"][start:end].replace("\n", " ")
                    match_type = "原文"
                elif not matched_shot:
                    for dl in seg.get("dialogue_lines") or []:
                        if q in (dl.get("text") or "").lower() or q in (dl.get("speaker") or "").lower():
                            snippet = f"{dl.get('speaker', '')}：{dl.get('text', '')}"
                            match_type = "定稿台词"
                            break
                if matched_shot or snippet:
                    hits.append({
                        "episode_id": ep["id"],
                        "ep_number": ep["ep_number"],
                        "segment_id": seg["id"],
                        "seg_code": seg["seg_code"],
                        "seg_title": seg["title"],
                        "shot_id": matched_shot["id"] if matched_shot else (seg["shots"][0]["id"] if seg["shots"] else None),
                        "shot_code": matched_shot["shot_code"] if matched_shot else None,
                        "match_type": match_type,
                        "snippet": snippet,
                    })
        return hits

    def ensure_demo_project(self):
        with self.connect() as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM projects WHERE is_demo = 1").fetchone()[0]
            if cnt > 0:
                return
        self._seed_demo_project()

    def reset_demo_project(self) -> dict:
        with self.connect() as conn:
            conn.execute("DELETE FROM projects WHERE is_demo = 1")
        return self._seed_demo_project()

    def _seed_demo_project(self) -> dict:
        proj = self.create_project(
            name="《雨夜茶馆》内置演示项目",
            description="独立内置演示项目：含环境、声音、道具、无台词动作与双套可切换拍法示例（与任何外部档案完全隔离）",
            is_demo=True,
            timing_mode="legacy",
        )
        ep1 = self.create_episode(proj["id"], "第1集", "雨夜对账")

        seg1_source = (
            "窗外暴雨砸在青瓦上，茶馆木窗框轻微发颤。柜台后的黄铜座钟走过十一点。\n"
            "掌柜周伯垂眼抹着湿漉漉的茶盘，指节把抹布拧得发白，始终没抬头。\n"
            "顾沉推门进来，雨水顺着黑色风衣下摆滴在青砖上，他在门槛站了两秒才开口：\n"
            "顾沉：“账本不在柜子里，周伯，别擦了。”\n"
            "周伯擦桌的手顿在半空，水珠从抹布边缘砸回木面，啪嗒一声。门口挂着的铜铃还在余震里轻晃。\n"
            "阿宁站在楼梯阴影里，悄悄把手里那枚带缺口的铜钥匙滑进袖口，没作声。"
        )
        seg1 = self.create_segment(
            episode_id=ep1["id"],
            seg_code="第1段",
            title="雨夜进门与试探",
            source_text=seg1_source,
            dialogue_lines=[
                {"id": "dl_demo_1", "speaker": "顾沉", "text": "账本不在柜子里，周伯，别擦了。", "type": "画内对白", "note": "门槛停住两秒后低声开口"}
            ],
            action_notes="暴雨环境声、座钟十一点、周伯拧抹布发白、顾沉滴水风衣、抹布水滴木面声、阿宁袖口藏铜钥匙。",
            plan_status="selected",
            candidate_plans={
                "activeScheme": "A",
                "generatedAt": now_iso(),
                "modelUsed": "内置演示双方案",
                "schemeA": {
                    "scheme_name": "方案A｜言毕切反应·主客直面压迫",
                    "attention_focus": "把观众注意力锁在顾沉与周伯的正面心理压迫上，言毕再给听者停手反应。",
                    "cut_rationale": "顾沉说完“别擦了”留半拍静音再切周伯手部，让台词信息先落稳，再用停手动作接住压迫感。",
                    "shots": [
                        {
                            "shot_code": "01",
                            "source_origin": "demo",
                            "is_director_suggestion": False,
                            "source_quote": "窗外暴雨砸在青瓦上，茶馆木窗框轻微发颤。柜台后的黄铜座钟走过十一点。",
                            "subject_action": "暴雨敲打发颤的木窗框，镜头带出柜台后指向十一点的黄铜座钟。",
                            "shot_size": "中景",
                            "camera_position": "茶馆内侧偏窗机位",
                            "angle": "平视",
                            "camera_move": "从震颤的木窗边框起机，向右慢摇经过雨丝反光的桌面，最终落在十一点的黄铜座钟表盘",
                            "sound_type": "同期声/无对白",
                            "dialogue_speaker": "",
                            "dialogue_text": "",
                            "audio_bridge": "环境声铺垫后硬切",
                            "cut_in": "开场暴雨敲窗声入",
                            "cut_out": "座钟秒针跳过一格时切出",
                            "estimated_duration_sec": 2.5,
                            "director_note": "建立雨夜封闭空间与时间压力。",
                        },
                        {
                            "shot_code": "02",
                            "source_origin": "demo",
                            "is_director_suggestion": False,
                            "source_quote": "顾沉推门进来，雨水顺着黑色风衣下摆滴在青砖上，他在门槛站了两秒才开口：顾沉：“账本不在柜子里，周伯，别擦了。”",
                            "subject_action": "顾沉推门立于门槛，肩头滴水，定住两秒后直视柜台开口。",
                            "shot_size": "中近景",
                            "camera_position": "柜台方向对门轴线",
                            "angle": "平视",
                            "camera_move": "固定机位略带极缓前推，从胸口以上稳住顾沉面部与滴水肩线，落定于开口瞬间",
                            "sound_type": "画内对白",
                            "dialogue_speaker": "顾沉",
                            "dialogue_text": "账本不在柜子里，周伯，别擦了。",
                            "audio_bridge": "本镜说完硬切",
                            "cut_in": "木门推开带出铜铃轻响切入",
                            "cut_out": "“别擦了”尾音落定后停顿0.4秒切出",
                            "estimated_duration_sec": 4.2,
                            "director_note": "台词完整落在本镜内，说话人清晰。",
                        },
                        {
                            "shot_code": "03",
                            "source_origin": "demo",
                            "is_director_suggestion": False,
                            "source_quote": "周伯擦桌的手顿在半空，水珠从抹布边缘砸回木面，啪嗒一声。",
                            "subject_action": "周伯拧得发白的手与湿抹布顿在半空，一滴水砸回茶盘木面，周伯仍不抬头。",
                            "shot_size": "特写",
                            "camera_position": "茶盘正前斜上方机位",
                            "angle": "俯视",
                            "camera_move": "从周伯紧绷发白的指节起，随水滴下落轻微下压视线，落在木面水渍反光",
                            "sound_type": "同期声/无对白",
                            "dialogue_speaker": "",
                            "dialogue_text": "",
                            "audio_bridge": "纯动作与水滴同期声",
                            "cut_in": "顾沉句末停顿后切入",
                            "cut_out": "水滴“啪嗒”落桌后0.5秒切出",
                            "estimated_duration_sec": 2.2,
                            "director_note": "用沉默手部反应代替正反打对白。",
                        },
                    ],
                },
                "schemeB": {
                    "scheme_name": "方案B｜声延错位切·道具与暗线牵引",
                    "attention_focus": "声音继续压迫，同时把观众视线提前带到“手上的动作与第三人藏钥匙”，埋下悬念。",
                    "cut_rationale": "顾沉话音未落到最后三个字时提前切走（L-cut），让“周伯，别擦了”直接叠在周伯顿手的动作与楼梯阴影处阿宁藏钥匙的瞬间，形成双重反应。",
                    "shots": [
                        {
                            "shot_code": "01",
                            "source_origin": "demo",
                            "is_director_suggestion": False,
                            "source_quote": "窗外暴雨砸在青瓦上，茶馆木窗框轻微发颤。柜台后的黄铜座钟走过十一点。",
                            "subject_action": "暴雨敲窗与座钟指针同框，先声后画建立雨夜窒息感。",
                            "shot_size": "全景",
                            "camera_position": "大堂斜角纵深机位",
                            "angle": "平视",
                            "camera_move": "从门外雨帘阴影起机，缓推穿过柜台边缘，最后落在座钟与湿茶盘的纵深关系上",
                            "sound_type": "同期声/无对白",
                            "dialogue_speaker": "",
                            "dialogue_text": "",
                            "audio_bridge": "门外脚步声J-cut提前半秒带入",
                            "cut_in": "雨声敲窗起",
                            "cut_out": "门栓轻响时切出",
                            "estimated_duration_sec": 2.5,
                            "director_note": "先交待柜台、门与楼梯的空间位置。",
                        },
                        {
                            "shot_code": "02",
                            "source_origin": "demo",
                            "is_director_suggestion": False,
                            "source_quote": "顾沉：“账本不在柜子里，周伯，别擦了。”",
                            "subject_action": "顾沉站在门口逆光处只露半侧脸与滴水风衣肩线，开口说出前半句，后半句声音延入下一镜。",
                            "shot_size": "近景",
                            "camera_position": "门口斜侧逆光机位",
                            "angle": "侧面",
                            "camera_move": "固定机位微带门外冷光，保持顾沉侧脸轮廓稳固",
                            "sound_type": "画内对白",
                            "dialogue_speaker": "顾沉",
                            "dialogue_text": "账本不在柜子里，",
                            "audio_bridge": "L-cut：后半句“周伯，别擦了。”声音延续到03镜",
                            "cut_in": "推门站定2秒吸气时切入",
                            "cut_out": "说到“柜子里”尾字尚未断气时硬切",
                            "estimated_duration_sec": 2.6,
                            "director_note": "话留一半切画面，制造节奏压迫。",
                        },
                        {
                            "shot_code": "03",
                            "source_origin": "demo",
                            "is_director_suggestion": True,
                            "source_quote": "周伯擦桌的手顿在半空，水珠从抹布边缘砸回木面，啪嗒一声。阿宁站在楼梯阴影里，悄悄把手里那枚带缺口的铜钥匙滑进袖口。",
                            "subject_action": "画外传来“周伯，别擦了”的同时，周伯手部骤停、水滴砸落；镜头小幅拉摇带出楼梯阴影里阿宁将缺口铜钥匙滑入袖口。",
                            "shot_size": "特写",
                            "camera_position": "柜台桌角低平贴近抹布，后景虚带楼梯暗角",
                            "angle": "顶视",
                            "camera_move": "从顶视桌面的湿抹布与水滴起机，顺水声轻甩横移虚焦转实，落在后景阿宁袖口藏铜钥匙的手",
                            "sound_type": "画外延续",
                            "dialogue_speaker": "顾沉",
                            "dialogue_text": "周伯，别擦了。",
                            "audio_bridge": "承接02镜L-cut画外余音，句末与水滴声重叠",
                            "cut_in": "“周伯”二字发声瞬间切入",
                            "cut_out": "钥匙完全没入袖口后0.3秒切出",
                            "estimated_duration_sec": 3.4,
                            "director_note": "编导建议：用声画错位把周伯停手与阿宁藏钥匙两条暗线串在一处。",
                        },
                    ],
                },
            },
            supplement_suggestions=[
                {
                    "id": "sup_demo_1",
                    "category": "道具",
                    "source_quote": "阿宁站在楼梯阴影里，悄悄把手里那枚带缺口的铜钥匙滑进袖口，没作声。",
                    "insert_after_shot_code": "03",
                    "insert_position_label": "插在 03 镜之后（段尾）",
                    "visual_subject": "楼梯阴影中阿宁低垂的半张脸与滑入袖口的缺口铜钥匙",
                    "shot_size": "特写",
                    "camera_position": "楼梯侧暗角低机位",
                    "angle": "侧面",
                    "camera_move": "固定特写从指尖缺口铜钥匙起，随手腕回收带向衣袖阴影",
                    "sound_type": "同期声/无对白",
                    "cut_in": "水滴声刚落时切入",
                    "cut_out": "钥匙没入袖口、衣料轻微摩擦声止切出",
                    "estimated_duration_sec": 2.0,
                    "audience_gain": "让观众立刻意识到除了顾沉和周伯，楼梯上还有第三双眼睛且她手里握着关键证物。",
                    "reason": "原文明确交代了阿宁无声藏钥匙，若只拍顾周二人正反打会完全漏掉这条悬疑伏笔。",
                    "status": "pending",
                    "is_director_suggestion": True,
                },
                {
                    "id": "sup_demo_2",
                    "category": "声音",
                    "source_quote": "门口挂着的铜铃还在余震里轻晃。",
                    "insert_after_shot_code": "02",
                    "insert_position_label": "插在 02 镜之后",
                    "visual_subject": "门楣上独自余震轻晃的黄铜门铃，下方虚影是顾沉未动的肩背",
                    "shot_size": "大特写",
                    "camera_position": "门框内侧仰视机位",
                    "angle": "仰视",
                    "camera_move": "固定极近景，铜铃随余震由急转缓直至接近静止",
                    "sound_type": "同期声/无对白",
                    "cut_in": "门推开余音未绝时切入",
                    "cut_out": "铃舌停住瞬间切出",
                    "estimated_duration_sec": 1.5,
                    "audience_gain": "强化顾沉进门后双方僵持的时间流逝与空气凝固感。",
                    "reason": "细微声响与静止物件能拉紧无对白停顿，避免画面干等。",
                    "status": "pending",
                    "is_director_suggestion": True,
                },
            ],
        )

        # Seed initial active shots from Scheme A
        for sh in seg1["candidate_plans"]["schemeA"]["shots"]:
            self.create_shot(seg1["id"], sh)

        seg2_source = (
            "周伯慢慢把抹布搭回铜盆边沿，喉结滚动了一下，没有直接接账本的话头。\n"
            "周伯：“外头雨这么大，先喝口热茶再说话？”\n"
            "他提起紫砂壶去斟茶，壶嘴倒出的却是一股已经凉透的浅水，热气半点没有。\n"
            "顾沉目光落在那杯没冒热气的凉茶上，没去端。"
        )
        seg2 = self.create_segment(
            episode_id=ep1["id"],
            seg_code="第2段",
            title="斟凉茶的试探",
            source_text=seg2_source,
            dialogue_lines=[
                {"id": "dl_demo_2", "speaker": "周伯", "text": "外头雨这么大，先喝口热茶再说话？", "type": "画内对白", "note": "喉结滚动后故作镇定"}
            ],
            action_notes="抹布搭盆边、喉结滚动、紫砂壶倒出凉透无热气的茶、顾沉看杯子不端。",
            plan_status="unselected",
            candidate_plans={},
            supplement_suggestions=[],
        )
        self.create_shot(seg2["id"], {
            "shot_code": "04",
            "source_origin": "demo",
            "source_quote": "周伯：“外头雨这么大，先喝口热茶再说话？”",
            "subject_action": "周伯搭回抹布，喉结滚动后抬手提壶，说出台词。",
            "shot_size": "中近景",
            "camera_position": "柜台正对侧",
            "angle": "平视",
            "camera_move": "固定机位，人物处于柜台后侧",
            "sound_type": "画内对白",
            "dialogue_speaker": "周伯",
            "dialogue_text": "外头雨这么大，先喝口热茶再说话？",
            "audio_bridge": "本镜说完硬切",
            "cut_in": "搭抹布动作起",
            "cut_out": "句末问号落停后切出",
            "estimated_duration_sec": 3.5,
            "director_note": "待选双方案拍法",
        })
        self.create_shot(seg2["id"], {
            "shot_code": "05",
            "source_origin": "demo",
            "source_quote": "他提起紫砂壶去斟茶，壶嘴倒出的却是一股已经凉透的浅水，热气半点没有。顾沉目光落在那杯没冒热气的凉茶上，没去端。",
            "subject_action": "紫砂壶往杯里倒出毫无热气的凉茶，顾沉目光垂向茶杯却不动手。",
            "shot_size": "特写",
            "camera_position": "桌面茶杯斜侧机位",
            "angle": "俯视",
            "camera_move": "从壶嘴水流起机，下移落在静止无雾气的茶水面，虚焦带出顾沉垂落的视线",
            "sound_type": "同期声/无对白",
            "dialogue_speaker": "",
            "dialogue_text": "",
            "audio_bridge": "倒水声同期声",
            "cut_in": "壶嘴出水面切入",
            "cut_out": "水声止、杯面平复后切出",
            "estimated_duration_sec": 2.8,
            "director_note": "揭穿周伯心不在焉或茶馆早已无人烧水的异常。",
        })

        tree = self.get_project_tree(proj["id"])
        first_seg = tree["episodes"][0]["segments"][0]
        self.set_cursor({
            "projectId": proj["id"],
            "episodeId": tree["episodes"][0]["id"],
            "segmentId": first_seg["id"],
            "shotId": first_seg["shots"][0]["id"],
        })
        return tree
