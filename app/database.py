"""
SQLite database layer for the AI Face Tagger desktop application.

Handles thread-safe storage of scanned folders, photos, detected faces,
normalized 512-D embeddings, named people, suggestion scores, explicit
rejections, cluster assignments, and dirty-flag tracking for metadata export.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np

DEFAULT_EXCLUDE_PATTERNS = "@eaDir, .thumbnails, thumbnails, thumbs, .picasaoriginals, .cache"

_SQL_CHUNK = 900


def _chunked(seq: Sequence, size: int = _SQL_CHUNK):
    for i in range(0, len(seq), size):
        yield list(seq[i : i + size])


def parse_exclude_patterns(raw: str) -> List[str]:
    """Parse comma- or newline-separated exclusion patterns."""
    if not raw:
        return []
    parts = [p.strip() for p in raw.replace("\n", ",").split(",")]
    return [p for p in parts if p]


def path_matches_exclude(path: str, patterns: Sequence[str]) -> bool:
    """
    Return True if any directory component, filename, or normalized full path
    matches any case-insensitive glob pattern (e.g. 'thumbs', '*thumb*', '@eaDir',
    or an exact folder path).
    """
    if not patterns:
        return False
    norm = os.path.normpath(os.path.abspath(path))
    norm_low = os.path.normcase(norm)
    parts_low = [p.lower() for p in Path(norm).parts]

    for pat in patterns:
        pat_clean = pat.strip()
        if not pat_clean:
            continue
        pat_low = pat_clean.lower()
        # Full-path prefix match if pattern contains a path separator
        if "\\" in pat_clean or "/" in pat_clean:
            p_norm = os.path.normcase(os.path.normpath(pat_clean))
            pref = p_norm if p_norm.endswith(os.sep) else p_norm + os.sep
            if norm_low == p_norm or norm_low.startswith(pref):
                return True
            if fnmatch.fnmatch(norm_low, p_norm):
                return True
            continue
        # Otherwise match against any folder segment or filename
        for seg in parts_low:
            if fnmatch.fnmatch(seg, pat_low):
                return True
    return False


@dataclass
class PhotoRecord:
    id: int
    path: str
    file_size: int
    mtime: float
    width: int
    height: int
    existing_keywords: List[str]
    existing_people: List[str]
    dirty: bool


@dataclass
class PhotoSummary:
    id: int
    path: str
    width: int
    height: int
    dirty: bool
    total_faces: int
    confirmed_faces: int
    unassigned_faces: int
    first_face_thumb: Optional[str]
    mtime: float = 0.0


@dataclass
class PersonSummary:
    id: int
    name: str
    cover_face_id: Optional[int]
    cover_thumbnail: Optional[str]
    confirmed_count: int
    suggested_count: int


@dataclass
class FaceRecord:
    id: int
    photo_id: int
    photo_path: str
    photo_width: int
    photo_height: int
    bbox_x1: float
    bbox_y1: float
    bbox_x2: float
    bbox_y2: float
    det_score: float
    thumbnail_path: str
    person_id: Optional[int]
    person_name: Optional[str]
    status: str  # 'confirmed', 'suggested', 'unassigned', 'ignored'
    suggested_person_id: Optional[int]
    suggested_person_name: Optional[str]
    suggestion_score: float
    cluster_id: Optional[int]
    exclude_from_training: bool = False
    photo_mtime: float = 0.0


class ThumbDatabase:
    """
    Dedicated thread-safe SQLite BLOB store (thumbs.db) for face crop JPEGs.
    Avoids creating tens of thousands of tiny .jpg files on NTFS (much faster
    on Windows and eliminates Defender per-file scan overhead).
    """

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._write_lock = threading.RLock()
        self._init_schema()

    def _get_conn(self) -> sqlite3.Connection:
        conn: Optional[sqlite3.Connection] = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(
                str(self.db_path),
                timeout=30.0,
                isolation_level=None,
                check_same_thread=False,
            )
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA busy_timeout=30000;")
            self._local.conn = conn
        return conn

    def _init_schema(self) -> None:
        with self._write_lock:
            self._get_conn().execute(
                """
                CREATE TABLE IF NOT EXISTS thumbnails (
                    key TEXT PRIMARY KEY,
                    jpeg_bytes BLOB NOT NULL
                );
                """
            )

    def put_many(self, items: Sequence[Tuple[str, bytes]]) -> None:
        if not items:
            return
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                conn.executemany(
                    """
                    INSERT INTO thumbnails (key, jpeg_bytes) VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET jpeg_bytes = excluded.jpeg_bytes
                    """,
                    items,
                )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise


    def get(self, key: str) -> Optional[bytes]:
        row = self._get_conn().execute(
            "SELECT jpeg_bytes FROM thumbnails WHERE key = ?", (key,)
        ).fetchone()
        return bytes(row[0]) if row is not None else None

    def delete_many(self, keys: Sequence[str]) -> None:
        if not keys:
            return
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                for start in range(0, len(keys), 500):
                    chunk = list(keys[start : start + 500])
                    placeholders = ",".join("?" for _ in chunk)
                    conn.execute(
                        f"DELETE FROM thumbnails WHERE key IN ({placeholders})",
                        chunk,
                    )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise


    def close(self) -> None:
        conn: Optional[sqlite3.Connection] = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None


class FaceDatabase:
    """Thread-safe SQLite wrapper using WAL mode and per-thread connections."""

    EMBEDDING_DIM = 512

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._write_lock = threading.RLock()
        self._conns: List[sqlite3.Connection] = []
        self._init_schema()

    def _get_conn(self) -> sqlite3.Connection:
        conn: Optional[sqlite3.Connection] = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(
                str(self.db_path),
                timeout=30.0,
                isolation_level=None,  # autocommit; explicit transactions used
                check_same_thread=False,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.execute("PRAGMA busy_timeout=30000;")
            self._local.conn = conn
            with self._write_lock:
                self._conns.append(conn)
        return conn

    def close(self) -> None:
        with self._write_lock:
            conns = list(self._conns)
            self._conns.clear()
        for c in conns:
            try:
                c.close()
            except Exception:
                pass
        self._local.conn = None

    def _init_schema(self) -> None:
        with self._write_lock:
            conn = self._get_conn()
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS folders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    path TEXT NOT NULL UNIQUE,
                    added_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS photos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    path TEXT NOT NULL UNIQUE,
                    file_size INTEGER NOT NULL,
                    mtime REAL NOT NULL,
                    width INTEGER NOT NULL DEFAULT 0,
                    height INTEGER NOT NULL DEFAULT 0,
                    existing_keywords TEXT NOT NULL DEFAULT '[]',
                    existing_people TEXT NOT NULL DEFAULT '[]',
                    dirty INTEGER NOT NULL DEFAULT 0,
                    scanned_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS people (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    cover_face_id INTEGER NULL,
                    avatar_thumb_key TEXT NULL,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS person_embeddings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    person_id INTEGER NOT NULL,
                    source_photo_path TEXT NOT NULL DEFAULT '',
                    embedding BLOB NOT NULL,
                    created_at REAL NOT NULL,
                    FOREIGN KEY (person_id) REFERENCES people(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS faces (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    photo_id INTEGER NOT NULL,
                    bbox_x1 REAL NOT NULL,
                    bbox_y1 REAL NOT NULL,
                    bbox_x2 REAL NOT NULL,
                    bbox_y2 REAL NOT NULL,
                    det_score REAL NOT NULL DEFAULT 1.0,
                    thumbnail_path TEXT NOT NULL,
                    embedding BLOB NOT NULL,
                    person_id INTEGER NULL,
                    status TEXT NOT NULL DEFAULT 'unassigned'
                        CHECK (status IN ('confirmed', 'suggested', 'unassigned', 'ignored')),
                    suggested_person_id INTEGER NULL,
                    suggestion_score REAL NOT NULL DEFAULT 0.0,
                    cluster_id INTEGER NULL,
                    exclude_from_training INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    FOREIGN KEY (photo_id) REFERENCES photos(id) ON DELETE CASCADE,
                    FOREIGN KEY (person_id) REFERENCES people(id) ON DELETE SET NULL,
                    FOREIGN KEY (suggested_person_id) REFERENCES people(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS face_rejections (
                    face_id INTEGER NOT NULL,
                    person_id INTEGER NOT NULL,
                    rejected_at REAL NOT NULL,
                    PRIMARY KEY (face_id, person_id),
                    FOREIGN KEY (face_id) REFERENCES faces(id) ON DELETE CASCADE,
                    FOREIGN KEY (person_id) REFERENCES people(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_photos_path ON photos(path);
                CREATE INDEX IF NOT EXISTS idx_photos_dirty ON photos(dirty);
                CREATE INDEX IF NOT EXISTS idx_faces_photo_id ON faces(photo_id);
                CREATE INDEX IF NOT EXISTS idx_faces_person_status ON faces(person_id, status);
                CREATE INDEX IF NOT EXISTS idx_faces_suggested ON faces(suggested_person_id, status, suggestion_score DESC);
                CREATE INDEX IF NOT EXISTS idx_faces_status ON faces(status);
                CREATE INDEX IF NOT EXISTS idx_faces_cluster ON faces(cluster_id);
                CREATE INDEX IF NOT EXISTS idx_faces_status_cluster ON faces(status, cluster_id);
                CREATE INDEX IF NOT EXISTS idx_photos_mtime ON photos(mtime DESC);
                CREATE INDEX IF NOT EXISTS idx_person_emb_person ON person_embeddings(person_id);
                """
            )
            # Safe schema migration for existing databases
            cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(people)").fetchall()
            }
            if "avatar_thumb_key" not in cols:
                conn.execute("ALTER TABLE people ADD COLUMN avatar_thumb_key TEXT NULL")
            face_cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(faces)").fetchall()
            }
            if "exclude_from_training" not in face_cols:
                conn.execute(
                    "ALTER TABLE faces ADD COLUMN exclude_from_training INTEGER NOT NULL DEFAULT 0"
                )
            photo_cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(photos)").fetchall()
            }
            if "ignored_sig" not in photo_cols:
                # Signature of the ignored-face markers last written to / read from the file
                conn.execute("ALTER TABLE photos ADD COLUMN ignored_sig TEXT NULL")

    # ------------------------------------------------------------------
    # Embedding serialization helpers
    # ------------------------------------------------------------------

    @staticmethod
    def encode_embedding(embedding: np.ndarray) -> bytes:
        vec = np.asarray(embedding, dtype=np.float32).reshape(-1)
        norm = float(np.linalg.norm(vec))
        if norm > 0.0:
            vec = vec / norm
        return vec.tobytes()

    @staticmethod
    def decode_embedding(blob: bytes) -> np.ndarray:
        return np.frombuffer(blob, dtype=np.float32).copy()

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def get_setting(self, key: str, default: str = "") -> str:
        row = self._get_conn().execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return str(row["value"]) if row is not None else default

    def set_setting(self, key: str, value: str) -> None:
        with self._write_lock:
            conn = self._get_conn()
            conn.execute(
                """
                INSERT INTO settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, str(value)),
            )

    # ------------------------------------------------------------------
    # Folders
    # ------------------------------------------------------------------

    def add_folder(self, folder_path: str) -> bool:
        norm = os.path.normpath(os.path.abspath(folder_path))
        with self._write_lock:
            conn = self._get_conn()
            cur = conn.execute(
                "INSERT OR IGNORE INTO folders (path, added_at) VALUES (?, ?)",
                (norm, time.time()),
            )
            return cur.rowcount > 0

    def remove_folder(
        self,
        folder_path: str,
        remove_indexed_photos: bool = False,
        thumb_db: Optional[ThumbDatabase] = None,
    ) -> int:
        """
        Remove a root folder from the library.
        When remove_indexed_photos=True, also removes indexed photos (and their
        faces via CASCADE) under that folder that are not covered by any other
        remaining library folder. Never deletes files from disk.
        Returns the number of photo records removed.
        """
        norm = os.path.normpath(os.path.abspath(folder_path))
        removed_photos = 0
        thumb_paths: List[str] = []

        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                conn.execute("DELETE FROM folders WHERE path = ?", (norm,))

                if remove_indexed_photos:
                    remaining_folders = [
                        str(r["path"])
                        for r in conn.execute("SELECT path FROM folders").fetchall()
                    ]
                    all_photos = conn.execute("SELECT id, path FROM photos").fetchall()
                    to_delete_ids: List[int] = []
                    for r in all_photos:
                        p_path = str(r["path"])
                        if not self._path_in_folder(p_path, norm, include_subfolders=True):
                            continue
                        still_covered = any(
                            self._path_in_folder(p_path, rf, include_subfolders=True)
                            for rf in remaining_folders
                        )
                        if not still_covered:
                            to_delete_ids.append(int(r["id"]))

                    if to_delete_ids:
                        placeholders = ",".join("?" for _ in to_delete_ids)
                        now = time.time()

                        # Archive confirmed face embeddings so removed folders' learned
                        # people remain recognizable on future folders/photos!
                        conf_rows = []
                        for id_chunk in _chunked(to_delete_ids):
                            placeholders = ",".join("?" for _ in id_chunk)
                            conf_rows.extend(
                                conn.execute(
                                    f"""
                                    SELECT f.person_id, f.embedding, f.thumbnail_path, p.path AS photo_path
                                    FROM faces f
                                    JOIN photos p ON p.id = f.photo_id
                                    WHERE f.photo_id IN ({placeholders})
                                      AND f.status = 'confirmed'
                                      AND f.person_id IS NOT NULL
                                      AND f.det_score > 0.0
                                      AND f.exclude_from_training = 0
                                    """,
                                    id_chunk,
                                ).fetchall()
                            )
                        if conf_rows:
                            conn.executemany(
                                """
                                INSERT INTO person_embeddings (person_id, source_photo_path, embedding, created_at)
                                VALUES (?, ?, ?, ?)
                                """,
                                [
                                    (int(r["person_id"]), str(r["photo_path"]), r["embedding"], now)
                                    for r in conf_rows
                                ],
                            )
                            # Preserve one avatar thumbnail per person in thumbs.db
                            if thumb_db is not None:
                                seen_p: Set[int] = set()
                                avatars_to_save: List[Tuple[str, bytes]] = []
                                for r in conf_rows:
                                    pid = int(r["person_id"])
                                    if pid in seen_p:
                                        continue
                                    seen_p.add(pid)
                                    p_row = conn.execute(
                                        "SELECT avatar_thumb_key FROM people WHERE id = ?", (pid,)
                                    ).fetchone()
                                    if p_row and p_row["avatar_thumb_key"]:
                                        continue
                                    tp = str(r["thumbnail_path"] or "")
                                    jpg_bytes: Optional[bytes] = None
                                    if tp.startswith("db:"):
                                        jpg_bytes = thumb_db.get(tp)
                                    elif tp and os.path.isfile(tp):
                                        try:
                                            jpg_bytes = Path(tp).read_bytes()
                                        except OSError:
                                            jpg_bytes = None
                                    if jpg_bytes:
                                        av_key = f"db:avatar_{pid}"
                                        avatars_to_save.append((av_key, jpg_bytes))
                                        conn.execute(
                                            "UPDATE people SET avatar_thumb_key = ? WHERE id = ?",
                                            (av_key, pid),
                                        )
                                if avatars_to_save:
                                    thumb_db.put_many(avatars_to_save)

                        # Collect thumbnail files to clean up after commit, clear covers, delete photos
                        thumb_paths = []
                        for id_chunk in _chunked(to_delete_ids):
                            placeholders = ",".join("?" for _ in id_chunk)
                            t_rows = conn.execute(
                                f"SELECT thumbnail_path FROM faces WHERE photo_id IN ({placeholders})",
                                id_chunk,
                            ).fetchall()
                            thumb_paths.extend(
                                str(tr["thumbnail_path"]) for tr in t_rows if tr["thumbnail_path"]
                            )
                            conn.execute(
                                f"""
                                UPDATE people SET cover_face_id = NULL
                                WHERE cover_face_id IN (
                                    SELECT id FROM faces WHERE photo_id IN ({placeholders})
                                )
                                """,
                                id_chunk,
                            )
                            conn.execute(
                                f"DELETE FROM photos WHERE id IN ({placeholders})",
                                id_chunk,
                            )
                        removed_photos = len(to_delete_ids)

                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise


        # Best-effort cleanup of cached face thumbnails (thumbs.db keys + legacy .jpg files)
        db_keys = [tp for tp in thumb_paths if tp.startswith("db:")]
        disk_files = [tp for tp in thumb_paths if not tp.startswith("db:")]
        if db_keys and thumb_db is not None:
            try:
                thumb_db.delete_many(db_keys)
            except Exception:
                pass
        for tp in disk_files:
            try:
                if os.path.isfile(tp):
                    os.remove(tp)
            except OSError:
                pass

        return removed_photos

    def prune_missing_photos(
        self,
        folder_paths: Optional[Sequence[str]] = None,
        photo_paths: Optional[Sequence[str]] = None,
        thumb_db: Optional[ThumbDatabase] = None,
    ) -> int:
        """
        Remove indexed photo records whose files no longer exist on disk.
        Archives any confirmed face embeddings into person_embeddings first so
        learned people remain recognizable, and cleans up cached thumbnails.
        """
        missing_ids: List[int] = []
        thumb_paths: List[str] = []

        # Read photo paths & check os.path.isfile() OUTSIDE _write_lock so
        # slow HDD/NAS stat calls never block DB writes across the app.
        rows = self._get_conn().execute("SELECT id, path FROM photos").fetchall()
        explicit_set = (
            {os.path.normcase(os.path.normpath(os.path.abspath(p))) for p in photo_paths}
            if photo_paths is not None
            else None
        )
        for r in rows:
            p_str = str(r["path"])
            if explicit_set is not None:
                if os.path.normcase(os.path.normpath(p_str)) not in explicit_set:
                    continue
            elif folder_paths is not None:
                if not any(
                    self._path_in_folder(p_str, fp, include_subfolders=True)
                    for fp in folder_paths
                ):
                    continue
            if not os.path.isfile(p_str):
                missing_ids.append(int(r["id"]))

        if not missing_ids:
            return 0

        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                now = time.time()
                thumb_paths = []
                for id_chunk in _chunked(missing_ids):
                    placeholders = ",".join("?" for _ in id_chunk)
                    conf_rows = conn.execute(
                        f"""
                        SELECT f.person_id, f.embedding, p.path AS photo_path
                        FROM faces f
                        JOIN photos p ON p.id = f.photo_id
                        WHERE f.photo_id IN ({placeholders})
                          AND f.status = 'confirmed'
                          AND f.person_id IS NOT NULL
                          AND f.det_score > 0.0
                          AND f.exclude_from_training = 0
                        """,
                        id_chunk,
                    ).fetchall()
                    if conf_rows:
                        conn.executemany(
                            """
                            INSERT INTO person_embeddings (person_id, source_photo_path, embedding, created_at)
                            VALUES (?, ?, ?, ?)
                            """,
                            [
                                (int(r["person_id"]), str(r["photo_path"]), r["embedding"], now)
                                for r in conf_rows
                            ],
                        )

                    t_rows = conn.execute(
                        f"SELECT thumbnail_path FROM faces WHERE photo_id IN ({placeholders})",
                        id_chunk,
                    ).fetchall()
                    thumb_paths.extend(
                        str(tr["thumbnail_path"]) for tr in t_rows if tr["thumbnail_path"]
                    )

                    conn.execute(
                        f"""
                        UPDATE people SET cover_face_id = NULL
                        WHERE cover_face_id IN (
                            SELECT id FROM faces WHERE photo_id IN ({placeholders})
                        )
                        """,
                        id_chunk,
                    )
                    conn.execute(f"DELETE FROM photos WHERE id IN ({placeholders})", id_chunk)
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise


        db_keys = [tp for tp in thumb_paths if tp.startswith("db:")]
        disk_files = [tp for tp in thumb_paths if not tp.startswith("db:")]
        if db_keys and thumb_db is not None:
            try:
                thumb_db.delete_many(db_keys)
            except Exception:
                pass
        for tp in disk_files:
            try:
                if os.path.isfile(tp):
                    os.remove(tp)
            except OSError:
                pass

        return len(missing_ids)

    def prune_excluded_photos(
        self,
        patterns: Sequence[str],
        thumb_db: Optional[ThumbDatabase] = None,
    ) -> int:
        """
        Remove already-indexed photos whose path matches any exclusion pattern.
        Archives confirmed embeddings into person_embeddings first so learned
        people remain recognizable, and cleans up cached thumbnails.
        Never touches files on disk.
        """
        if not patterns:
            return 0
        excluded_ids: List[int] = []
        thumb_paths: List[str] = []

        with self._write_lock:
            conn = self._get_conn()
            rows = conn.execute("SELECT id, path FROM photos").fetchall()
            for r in rows:
                if path_matches_exclude(str(r["path"]), patterns):
                    excluded_ids.append(int(r["id"]))

            if not excluded_ids:
                return 0

            conn.execute("BEGIN")
            try:
                now = time.time()
                thumb_paths = []
                for id_chunk in _chunked(excluded_ids):
                    placeholders = ",".join("?" for _ in id_chunk)
                    conf_rows = conn.execute(
                        f"""
                        SELECT f.person_id, f.embedding, p.path AS photo_path
                        FROM faces f
                        JOIN photos p ON p.id = f.photo_id
                        WHERE f.photo_id IN ({placeholders})
                          AND f.status = 'confirmed'
                          AND f.person_id IS NOT NULL
                          AND f.det_score > 0.0
                          AND f.exclude_from_training = 0
                        """,
                        id_chunk,
                    ).fetchall()
                    if conf_rows:
                        conn.executemany(
                            """
                            INSERT INTO person_embeddings (person_id, source_photo_path, embedding, created_at)
                            VALUES (?, ?, ?, ?)
                            """,
                            [
                                (int(r["person_id"]), str(r["photo_path"]), r["embedding"], now)
                                for r in conf_rows
                            ],
                        )
                    t_rows = conn.execute(
                        f"SELECT thumbnail_path FROM faces WHERE photo_id IN ({placeholders})",
                        id_chunk,
                    ).fetchall()
                    thumb_paths.extend(
                        str(tr["thumbnail_path"]) for tr in t_rows if tr["thumbnail_path"]
                    )
                    conn.execute(
                        f"""
                        UPDATE people SET cover_face_id = NULL
                        WHERE cover_face_id IN (
                            SELECT id FROM faces WHERE photo_id IN ({placeholders})
                        )
                        """,
                        id_chunk,
                    )
                    conn.execute(f"DELETE FROM photos WHERE id IN ({placeholders})", id_chunk)
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise


        db_keys = [tp for tp in thumb_paths if tp.startswith("db:")]
        disk_files = [tp for tp in thumb_paths if not tp.startswith("db:")]
        if db_keys and thumb_db is not None:
            try:
                thumb_db.delete_many(db_keys)
            except Exception:
                pass
        for tp in disk_files:
            try:
                if os.path.isfile(tp):
                    os.remove(tp)
            except OSError:
                pass

        return len(excluded_ids)

    def get_folders(self) -> List[str]:
        rows = self._get_conn().execute(
            "SELECT path FROM folders ORDER BY added_at ASC"
        ).fetchall()
        return [str(r["path"]) for r in rows]

    # ------------------------------------------------------------------
    # Photos
    # ------------------------------------------------------------------

    def get_photo_index_map(self) -> Dict[str, Tuple[int, int, float]]:
        """Return {path: (photo_id, file_size, mtime)} for fast incremental scans."""
        rows = self._get_conn().execute(
            "SELECT id, path, file_size, mtime FROM photos"
        ).fetchall()
        return {
            str(r["path"]): (int(r["id"]), int(r["file_size"]), float(r["mtime"]))
            for r in rows
        }

    def upsert_photo_with_faces(
        self,
        path: str,
        file_size: int,
        mtime: float,
        width: int,
        height: int,
        existing_keywords: Sequence[str],
        existing_people: Sequence[str],
        faces_data: Sequence[dict],
        dirty: bool = False,
    ) -> int:
        """
        Insert or replace a photo and its detected faces in a single transaction.

        Each item in faces_data has keys:
            bbox: (x1, y1, x2, y2)
            det_score: float
            thumbnail_path: str
            embedding: np.ndarray (512-D)
            person_name: Optional[str] (if matched from existing MWG regions)
        """
        norm_path = os.path.normpath(os.path.abspath(path))
        now = time.time()
        kw_json = json.dumps(list(existing_keywords), ensure_ascii=False)
        ppl_json = json.dumps(list(existing_people), ensure_ascii=False)

        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                existing = conn.execute(
                    "SELECT id FROM photos WHERE path = ?", (norm_path,)
                ).fetchone()
                if existing is not None:
                    photo_id = int(existing["id"])
                    conn.execute(
                        """
                        UPDATE photos
                        SET file_size = ?, mtime = ?, width = ?, height = ?,
                            existing_keywords = ?, existing_people = ?,
                            dirty = ?, scanned_at = ?
                        WHERE id = ?
                        """,
                        (
                            file_size,
                            mtime,
                            width,
                            height,
                            kw_json,
                            ppl_json,
                            1 if dirty else 0,
                            now,
                            photo_id,
                        ),
                    )
                    # Clear any people.cover_face_id pointing to faces about to be replaced
                    conn.execute(
                        """
                        UPDATE people SET cover_face_id = NULL
                        WHERE cover_face_id IN (SELECT id FROM faces WHERE photo_id = ?)
                        """,
                        (photo_id,),
                    )
                    conn.execute("DELETE FROM faces WHERE photo_id = ?", (photo_id,))
                else:
                    cur = conn.execute(
                        """
                        INSERT INTO photos (
                            path, file_size, mtime, width, height,
                            existing_keywords, existing_people, dirty, scanned_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            norm_path,
                            file_size,
                            mtime,
                            width,
                            height,
                            kw_json,
                            ppl_json,
                            1 if dirty else 0,
                            now,
                        ),
                    )
                    photo_id = int(cur.lastrowid)

                for fd in faces_data:
                    x1, y1, x2, y2 = fd["bbox"]
                    emb_blob = self.encode_embedding(fd["embedding"])
                    person_name = (fd.get("person_name") or "").strip()
                    person_id: Optional[int] = None
                    status = "unassigned"
                    if person_name:
                        person_id = self._get_or_create_person_in_tx(conn, person_name)
                        status = "confirmed"
                    elif fd.get("ignored"):
                        status = "ignored"

                    cur_face = conn.execute(
                        """
                        INSERT INTO faces (
                            photo_id, bbox_x1, bbox_y1, bbox_x2, bbox_y2,
                            det_score, thumbnail_path, embedding,
                            person_id, status, suggested_person_id,
                            suggestion_score, cluster_id, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0.0, NULL, ?)
                        """,
                        (
                            photo_id,
                            float(x1),
                            float(y1),
                            float(x2),
                            float(y2),
                            float(fd.get("det_score", 1.0)),
                            str(fd["thumbnail_path"]),
                            emb_blob,
                            person_id,
                            status,
                            now,
                        ),
                    )
                    face_id = int(cur_face.lastrowid)
                    if person_id is not None:
                        conn.execute(
                            """
                            UPDATE people SET cover_face_id = ?
                            WHERE id = ? AND cover_face_id IS NULL
                            """,
                            (face_id, person_id),
                        )

                conn.execute("COMMIT")
                return photo_id
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    @staticmethod
    def _path_in_folder(photo_path: str, folder_path: str, include_subfolders: bool) -> bool:
        norm_photo = os.path.normcase(os.path.normpath(photo_path))
        norm_folder = os.path.normcase(os.path.normpath(folder_path))
        photo_dir = os.path.dirname(norm_photo)
        if not include_subfolders:
            return photo_dir == norm_folder
        if photo_dir == norm_folder:
            return True
        prefix = norm_folder if norm_folder.endswith(os.sep) else norm_folder + os.sep
        return photo_dir.startswith(prefix)

    def get_indexed_folder_counts(self) -> Dict[str, Tuple[int, int]]:
        """Return {folder_path: (total_photos, dirty_photos)} for every folder with indexed photos."""
        rows = self._get_conn().execute("SELECT path, dirty FROM photos").fetchall()
        counts: Dict[str, List[int]] = {}
        for r in rows:
            folder = os.path.dirname(os.path.normpath(str(r["path"])))
            entry = counts.setdefault(folder, [0, 0])
            entry[0] += 1
            if r["dirty"]:
                entry[1] += 1
        return {k: (v[0], v[1]) for k, v in counts.items()}

    def get_photos_summary(
        self,
        filter_mode: str = "all",
        search_query: str = "",
        folder_path: Optional[str] = None,
        include_subfolders: bool = True,
    ) -> List[PhotoSummary]:
        """Return indexed photos with face tagging counts for the All Photos browser."""
        sql = """
            SELECT
                p.id,
                p.path,
                p.width,
                p.height,
                p.mtime,
                p.dirty,
                SUM(CASE WHEN f.id IS NOT NULL AND f.status != 'ignored' THEN 1 ELSE 0 END) AS total_faces,
                SUM(CASE WHEN f.status = 'confirmed' THEN 1 ELSE 0 END) AS confirmed_faces,
                SUM(CASE WHEN f.status IN ('unassigned', 'suggested') THEN 1 ELSE 0 END) AS unassigned_faces,
                MIN(CASE WHEN f.status != 'ignored' THEN f.thumbnail_path ELSE NULL END) AS first_face_thumb
            FROM photos p
            LEFT JOIN faces f ON f.photo_id = p.id
        """
        where_clauses: List[str] = []
        params: List = []
        q = search_query.strip()
        if q:
            where_clauses.append("p.path LIKE ? COLLATE NOCASE")
            params.append(f"%{q}%")
        if filter_mode == "dirty":
            where_clauses.append("p.dirty = 1")
        if folder_path:
            norm_f = os.path.normpath(os.path.abspath(folder_path))
            pref = norm_f if norm_f.endswith(os.sep) else norm_f + os.sep
            esc_pref = pref.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            where_clauses.append("p.path LIKE ? ESCAPE '\\' COLLATE NOCASE")
            params.append(f"{esc_pref}%")
        if where_clauses:
            sql += " WHERE " + " AND ".join(where_clauses)
        sql += " GROUP BY p.id"

        if filter_mode == "unassigned":
            sql += " HAVING unassigned_faces > 0"
        elif filter_mode == "none_tagged":
            sql += " HAVING total_faces > 0 AND confirmed_faces = 0"
        elif filter_mode == "with_faces":
            sql += " HAVING total_faces > 0"
        elif filter_mode == "fully_tagged":
            sql += " HAVING confirmed_faces > 0 AND unassigned_faces = 0"

        sql += " ORDER BY p.mtime DESC, p.path ASC"
        rows = self._get_conn().execute(sql, params).fetchall()
        results: List[PhotoSummary] = []
        for r in rows:
            path_str = str(r["path"])
            if folder_path and not self._path_in_folder(path_str, folder_path, include_subfolders):
                continue
            results.append(
                PhotoSummary(
                    id=int(r["id"]),
                    path=path_str,
                    width=int(r["width"]),
                    height=int(r["height"]),
                    dirty=bool(r["dirty"]),
                    total_faces=int(r["total_faces"] or 0),
                    confirmed_faces=int(r["confirmed_faces"] or 0),
                    unassigned_faces=int(r["unassigned_faces"] or 0),
                    first_face_thumb=str(r["first_face_thumb"]) if r["first_face_thumb"] else None,
                    mtime=float(r["mtime"] or 0.0),
                )
            )
        return results

    def get_dirty_photos(
        self,
        photo_ids: Optional[Sequence[int]] = None,
        folder_path: Optional[str] = None,
        include_subfolders: bool = True,
        person_id: Optional[int] = None,
        include_clean_if_explicit_ids: bool = False,
    ) -> List[PhotoRecord]:
        """Return photos to write metadata for, optionally scoped by IDs, folder, or person."""
        if photo_ids is not None:
            ids = [int(i) for i in photo_ids]
            if not ids:
                return []
            dirty_clause = "" if include_clean_if_explicit_ids else "AND dirty = 1"
            rows = []
            conn = self._get_conn()
            for id_chunk in _chunked(ids):
                placeholders = ",".join("?" for _ in id_chunk)
                rows.extend(
                    conn.execute(
                        f"""
                        SELECT id, path, file_size, mtime, width, height,
                               existing_keywords, existing_people, dirty
                        FROM photos
                        WHERE id IN ({placeholders}) {dirty_clause}
                        """,
                        id_chunk,
                    ).fetchall()
                )
            out = [self._row_to_photo(r) for r in rows]
            out.sort(key=lambda p: p.path)
            return out

        if person_id is not None:
            rows = self._get_conn().execute(
                """
                SELECT DISTINCT p.id, p.path, p.file_size, p.mtime, p.width, p.height,
                       p.existing_keywords, p.existing_people, p.dirty
                FROM photos p
                JOIN faces f ON f.photo_id = p.id
                WHERE p.dirty = 1 AND f.person_id = ? AND f.status = 'confirmed'
                ORDER BY p.path ASC
                """,
                (int(person_id),),
            ).fetchall()
            return [self._row_to_photo(r) for r in rows]

        rows = self._get_conn().execute(
            """
            SELECT id, path, file_size, mtime, width, height,
                   existing_keywords, existing_people, dirty
            FROM photos
            WHERE dirty = 1
            ORDER BY path ASC
            """
        ).fetchall()
        photos = [self._row_to_photo(r) for r in rows]
        if folder_path:
            photos = [
                p for p in photos if self._path_in_folder(p.path, folder_path, include_subfolders)
            ]
        return photos

    def get_dirty_count_for_person(self, person_id: int) -> int:
        row = self._get_conn().execute(
            """
            SELECT COUNT(DISTINCT p.id) AS cnt
            FROM photos p
            JOIN faces f ON f.photo_id = p.id
            WHERE p.dirty = 1 AND f.person_id = ? AND f.status = 'confirmed'
            """,
            (int(person_id),),
        ).fetchone()
        return int(row["cnt"]) if row else 0

    def get_dirty_count(self) -> int:
        row = self._get_conn().execute(
            "SELECT COUNT(*) AS cnt FROM photos WHERE dirty = 1"
        ).fetchone()
        return int(row["cnt"]) if row else 0

    def mark_photos_clean(self, photo_updates: Sequence[Tuple[int, int, float, Sequence[str]]]) -> None:
        """
        Mark photos as clean after ExifTool writes metadata.
        Each tuple is (photo_id, new_file_size, mtime, written_people_names).
        """
        if not photo_updates:
            return
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                for photo_id, file_size, mtime, written_people in photo_updates:
                    conn.execute(
                        """
                        UPDATE photos
                        SET dirty = 0, file_size = ?, mtime = ?, existing_people = ?
                        WHERE id = ?
                        """,
                        (
                            int(file_size),
                            float(mtime),
                            json.dumps(list(written_people), ensure_ascii=False),
                            int(photo_id),
                        ),
                    )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise


    def get_dirty_photos_summary(self) -> List[Tuple[int, str, str, int]]:
        """
        Return all photos currently queued for metadata write (dirty = 1) as
        (photo_id, photo_path, confirmed_names_csv, ignored_face_count).
        """
        rows = self._get_conn().execute(
            """
            SELECT
                p.id,
                p.path,
                COALESCE(
                    GROUP_CONCAT(
                        DISTINCT CASE WHEN f.status = 'confirmed' THEN pe.name END
                    ),
                    ''
                ) AS confirmed_names,
                COALESCE(
                    SUM(CASE WHEN f.status = 'ignored' THEN 1 ELSE 0 END),
                    0
                ) AS ignored_cnt
            FROM photos p
            LEFT JOIN faces f ON f.photo_id = p.id
            LEFT JOIN people pe ON pe.id = f.person_id
            WHERE p.dirty = 1
            GROUP BY p.id
            ORDER BY p.path ASC
            """
        ).fetchall()
        return [
            (
                int(r["id"]),
                str(r["path"]),
                str(r["confirmed_names"] or ""),
                int(r["ignored_cnt"] or 0),
            )
            for r in rows
        ]

    def clear_dirty_photos(self, photo_ids: Optional[Sequence[int]] = None) -> int:
        """
        Clear pending metadata write flag (dirty = 0) for specific photo IDs,
        or for all dirty photos when photo_ids is None. Keeps all tags in SQLite.
        """
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                if photo_ids is None:
                    cur = conn.execute("UPDATE photos SET dirty = 0 WHERE dirty = 1")
                    cleared = int(cur.rowcount or 0)
                else:
                    ids = [int(pid) for pid in photo_ids]
                    if not ids:
                        conn.execute("ROLLBACK")
                        return 0
                    cleared = 0
                    for id_chunk in _chunked(ids):
                        placeholders = ",".join("?" for _ in id_chunk)
                        cur = conn.execute(
                            f"UPDATE photos SET dirty = 0 WHERE id IN ({placeholders}) AND dirty = 1",
                            id_chunk,
                        )
                        cleared += int(cur.rowcount or 0)
                conn.execute("COMMIT")
                return cleared
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    @staticmethod
    def _row_to_photo(row: sqlite3.Row) -> PhotoRecord:
        return PhotoRecord(
            id=int(row["id"]),
            path=str(row["path"]),
            file_size=int(row["file_size"]),
            mtime=float(row["mtime"]),
            width=int(row["width"]),
            height=int(row["height"]),
            existing_keywords=json.loads(row["existing_keywords"] or "[]"),
            existing_people=json.loads(row["existing_people"] or "[]"),
            dirty=bool(row["dirty"]),
        )

    # ------------------------------------------------------------------
    # People management
    # ------------------------------------------------------------------

    @staticmethod
    def _get_or_create_person_in_tx(conn: sqlite3.Connection, name: str) -> int:
        clean = name.strip()
        if not clean:
            raise ValueError("Person name cannot be empty.")
        row = conn.execute(
            "SELECT id FROM people WHERE name = ? COLLATE NOCASE", (clean,)
        ).fetchone()
        if row is not None:
            return int(row["id"])
        cur = conn.execute(
            "INSERT INTO people (name, cover_face_id, created_at) VALUES (?, NULL, ?)",
            (clean, time.time()),
        )
        return int(cur.lastrowid)

    def get_or_create_person(self, name: str) -> int:
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                pid = self._get_or_create_person_in_tx(conn, name)
                conn.execute("COMMIT")
                return pid
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def get_person_by_id(self, person_id: int) -> Optional[PersonSummary]:
        row = self._get_conn().execute(
            """
            SELECT
                p.id,
                p.name,
                p.cover_face_id,
                COALESCE(
                    cf.thumbnail_path,
                    (SELECT f2.thumbnail_path FROM faces f2
                     WHERE f2.person_id = p.id AND f2.status = 'confirmed'
                     ORDER BY f2.det_score DESC LIMIT 1),
                    p.avatar_thumb_key
                ) AS cover_thumbnail,
                (SELECT COUNT(*) FROM faces f WHERE f.person_id = p.id AND f.status = 'confirmed') AS confirmed_count,
                (SELECT COUNT(*) FROM faces f WHERE f.suggested_person_id = p.id AND f.status = 'suggested') AS suggested_count
            FROM people p
            LEFT JOIN faces cf ON cf.id = p.cover_face_id
            WHERE p.id = ?
            """,
            (person_id,),
        ).fetchone()
        if row is None:
            return None
        return self._row_to_person_summary(row)

    def get_people_summary(
        self,
        search_query: str = "",
        sort_by: str = "suggested_desc",
    ) -> List[PersonSummary]:
        query = search_query.strip()
        sql = """
            SELECT
                p.id,
                p.name,
                p.cover_face_id,
                COALESCE(
                    cf.thumbnail_path,
                    (SELECT f2.thumbnail_path FROM faces f2
                     WHERE f2.person_id = p.id AND f2.status = 'confirmed'
                     ORDER BY f2.det_score DESC LIMIT 1),
                    p.avatar_thumb_key
                ) AS cover_thumbnail,
                (SELECT COUNT(*) FROM faces f WHERE f.person_id = p.id AND f.status = 'confirmed') AS confirmed_count,
                (SELECT COUNT(*) FROM faces f WHERE f.suggested_person_id = p.id AND f.status = 'suggested') AS suggested_count
            FROM people p
            LEFT JOIN faces cf ON cf.id = p.cover_face_id
        """
        params: Tuple = ()
        if query:
            sql += " WHERE p.name LIKE ? COLLATE NOCASE"
            params = (f"%{query}%",)
        rows = self._get_conn().execute(sql, params).fetchall()
        people = [self._row_to_person_summary(r) for r in rows]

        if sort_by == "first_name":
            people.sort(key=lambda p: p.name.strip().lower())
        elif sort_by == "last_name":
            def _last_name_key(p: PersonSummary) -> Tuple[str, str]:
                parts = p.name.strip().split()
                last = parts[-1].lower() if parts else ""
                return (last, p.name.strip().lower())
            people.sort(key=_last_name_key)
        elif sort_by == "confirmed_desc":
            people.sort(key=lambda p: (-p.confirmed_count, -p.suggested_count, p.name.strip().lower()))
        else:  # "suggested_desc"
            people.sort(key=lambda p: (-p.suggested_count, -p.confirmed_count, p.name.strip().lower()))

        return people

    @staticmethod
    def _row_to_person_summary(row: sqlite3.Row) -> PersonSummary:
        return PersonSummary(
            id=int(row["id"]),
            name=str(row["name"]),
            cover_face_id=int(row["cover_face_id"]) if row["cover_face_id"] is not None else None,
            cover_thumbnail=str(row["cover_thumbnail"]) if row["cover_thumbnail"] else None,
            confirmed_count=int(row["confirmed_count"] or 0),
            suggested_count=int(row["suggested_count"] or 0),
        )

    def set_person_cover(self, person_id: int, face_id: int) -> None:
        with self._write_lock:
            self._get_conn().execute(
                "UPDATE people SET cover_face_id = ? WHERE id = ?",
                (face_id, person_id),
            )

    def rename_person(self, person_id: int, new_name: str) -> None:
        clean = new_name.strip()
        if not clean:
            raise ValueError("Name cannot be empty.")
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                conflict = conn.execute(
                    "SELECT id FROM people WHERE name = ? COLLATE NOCASE AND id != ?",
                    (clean, person_id),
                ).fetchone()
                if conflict is not None:
                    raise ValueError(
                        f"A person named '{clean}' already exists. Use Merge instead."
                    )
                conn.execute(
                    "UPDATE people SET name = ? WHERE id = ?", (clean, person_id)
                )
                # Mark all photos containing confirmed faces of this person as dirty
                conn.execute(
                    """
                    UPDATE photos SET dirty = 1
                    WHERE id IN (
                        SELECT DISTINCT photo_id FROM faces
                        WHERE person_id = ? AND status = 'confirmed'
                    )
                    """,
                    (person_id,),
                )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise


    def merge_people(self, source_person_id: int, target_person_id: int) -> None:
        """Merge source_person_id into target_person_id and delete source."""
        if source_person_id == target_person_id:
            return
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                # Mark photos with source's confirmed faces as dirty
                conn.execute(
                    """
                    UPDATE photos SET dirty = 1
                    WHERE id IN (
                        SELECT DISTINCT photo_id FROM faces
                        WHERE person_id = ? AND status = 'confirmed'
                    )
                    """,
                    (source_person_id,),
                )
                # Move confirmed faces and archived learned embeddings to target
                conn.execute(
                    """
                    UPDATE faces
                    SET person_id = ?, suggested_person_id = NULL, suggestion_score = 0.0
                    WHERE person_id = ? AND status = 'confirmed'
                    """,
                    (target_person_id, source_person_id),
                )
                conn.execute(
                    "UPDATE person_embeddings SET person_id = ? WHERE person_id = ?",
                    (target_person_id, source_person_id),
                )
                # Clear suggestions pointing to source (will be recalculated)
                conn.execute(
                    """
                    UPDATE faces
                    SET status = 'unassigned', suggested_person_id = NULL, suggestion_score = 0.0
                    WHERE suggested_person_id = ? AND status = 'suggested'
                    """,
                    (source_person_id,),
                )
                # Copy remaining rejections from source to target FIRST, then
                # delete any rejections on faces now confirmed as target (prevents self-rejections)
                conn.execute(
                    """
                    INSERT OR IGNORE INTO face_rejections (face_id, person_id, rejected_at)
                    SELECT face_id, ?, rejected_at FROM face_rejections
                    WHERE person_id = ?
                    """,
                    (target_person_id, source_person_id),
                )
                conn.execute(
                    """
                    DELETE FROM face_rejections
                    WHERE person_id = ? AND face_id IN (
                        SELECT id FROM faces WHERE person_id = ? AND status = 'confirmed'
                    )
                    """,
                    (target_person_id, target_person_id),
                )
                # Preserve cover_face_id and avatar_thumb_key if target has none
                src_row = conn.execute(
                    "SELECT cover_face_id, avatar_thumb_key FROM people WHERE id = ?",
                    (source_person_id,),
                ).fetchone()
                if src_row:
                    if src_row["cover_face_id"] is not None:
                        conn.execute(
                            """
                            UPDATE people SET cover_face_id = ?
                            WHERE id = ? AND cover_face_id IS NULL
                            """,
                            (src_row["cover_face_id"], target_person_id),
                        )
                    if src_row["avatar_thumb_key"]:
                        conn.execute(
                            """
                            UPDATE people SET avatar_thumb_key = ?
                            WHERE id = ? AND (avatar_thumb_key IS NULL OR avatar_thumb_key = '')
                            """,
                            (src_row["avatar_thumb_key"], target_person_id),
                        )
                conn.execute("DELETE FROM people WHERE id = ?", (source_person_id,))
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise


    def delete_person(self, person_id: int) -> None:
        """Delete a person and reset their confirmed/suggested faces to unassigned."""
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                conn.execute(
                    """
                    UPDATE photos SET dirty = 1
                    WHERE id IN (
                        SELECT DISTINCT photo_id FROM faces
                        WHERE person_id = ? AND status = 'confirmed'
                    )
                    """,
                    (person_id,),
                )
                conn.execute(
                    """
                    UPDATE faces
                    SET person_id = NULL, status = 'unassigned',
                        suggested_person_id = NULL, suggestion_score = 0.0
                    WHERE person_id = ? OR suggested_person_id = ?
                    """,
                    (person_id, person_id),
                )
                conn.execute("DELETE FROM people WHERE id = ?", (person_id,))
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise


    # ------------------------------------------------------------------
    # Face queries & state transitions
    # ------------------------------------------------------------------

    _FACE_SELECT = """
        SELECT
            f.id, f.photo_id, p.path AS photo_path,
            p.width AS photo_width, p.height AS photo_height,
            f.bbox_x1, f.bbox_y1, f.bbox_x2, f.bbox_y2,
            f.det_score, f.thumbnail_path,
            f.person_id, pe.name AS person_name,
            f.status,
            f.suggested_person_id, spe.name AS suggested_person_name,
            f.suggestion_score, f.cluster_id,
            f.exclude_from_training,
            p.mtime AS photo_mtime
        FROM faces f
        JOIN photos p ON p.id = f.photo_id
        LEFT JOIN people pe ON pe.id = f.person_id
        LEFT JOIN people spe ON spe.id = f.suggested_person_id
    """

    @staticmethod
    def _row_to_face(row: sqlite3.Row) -> FaceRecord:
        return FaceRecord(
            id=int(row["id"]),
            photo_id=int(row["photo_id"]),
            photo_path=str(row["photo_path"]),
            photo_width=int(row["photo_width"]),
            photo_height=int(row["photo_height"]),
            bbox_x1=float(row["bbox_x1"]),
            bbox_y1=float(row["bbox_y1"]),
            bbox_x2=float(row["bbox_x2"]),
            bbox_y2=float(row["bbox_y2"]),
            det_score=float(row["det_score"]),
            thumbnail_path=str(row["thumbnail_path"]),
            person_id=int(row["person_id"]) if row["person_id"] is not None else None,
            person_name=str(row["person_name"]) if row["person_name"] is not None else None,
            status=str(row["status"]),
            suggested_person_id=(
                int(row["suggested_person_id"])
                if row["suggested_person_id"] is not None
                else None
            ),
            suggested_person_name=(
                str(row["suggested_person_name"])
                if row["suggested_person_name"] is not None
                else None
            ),
            suggestion_score=float(row["suggestion_score"] or 0.0),
            cluster_id=int(row["cluster_id"]) if row["cluster_id"] is not None else None,
            exclude_from_training=bool(row["exclude_from_training"]),
            photo_mtime=float(row["photo_mtime"] or 0.0),
        )

    def get_faces_for_photo(self, photo_id: int) -> List[FaceRecord]:
        rows = self._get_conn().execute(
            self._FACE_SELECT + " WHERE f.photo_id = ? ORDER BY f.bbox_x1 ASC",
            (photo_id,),
        ).fetchall()
        return [self._row_to_face(r) for r in rows]

    def get_confirmed_faces_for_photo(self, photo_id: int) -> List[FaceRecord]:
        rows = self._get_conn().execute(
            self._FACE_SELECT
            + " WHERE f.photo_id = ? AND f.status = 'confirmed' AND f.person_id IS NOT NULL "
            + " ORDER BY f.bbox_x1 ASC",
            (photo_id,),
        ).fetchall()
        return [self._row_to_face(r) for r in rows]

    def get_confirmed_faces_for_person(self, person_id: int) -> List[FaceRecord]:
        rows = self._get_conn().execute(
            self._FACE_SELECT
            + " WHERE f.person_id = ? AND f.status = 'confirmed' ORDER BY f.id DESC",
            (person_id,),
        ).fetchall()
        return [self._row_to_face(r) for r in rows]

    def get_suggested_faces_for_person(self, person_id: int) -> List[FaceRecord]:
        rows = self._get_conn().execute(
            self._FACE_SELECT
            + " WHERE f.suggested_person_id = ? AND f.status = 'suggested' "
            + " ORDER BY f.suggestion_score DESC, f.id ASC",
            (person_id,),
        ).fetchall()
        return [self._row_to_face(r) for r in rows]

    def get_unassigned_faces(self, include_suggested: bool = True) -> List[FaceRecord]:
        if include_suggested:
            cond = "f.status IN ('unassigned', 'suggested')"
        else:
            cond = "f.status = 'unassigned'"
        rows = self._get_conn().execute(
            self._FACE_SELECT + f" WHERE {cond} ORDER BY f.cluster_id ASC, f.id DESC"
        ).fetchall()
        return [self._row_to_face(r) for r in rows]

    def get_ignored_faces(self) -> List[FaceRecord]:
        rows = self._get_conn().execute(
            self._FACE_SELECT + " WHERE f.status = 'ignored' ORDER BY f.id DESC"
        ).fetchall()
        return [self._row_to_face(r) for r in rows]

    def get_unnamed_clusters(self) -> List[Tuple[int, List[FaceRecord]]]:
        """
        Return unassigned (non-confirmed, non-ignored) faces grouped by cluster_id.
        Multi-face clusters are ordered by size descending; singletons come last.
        """
        rows = self._get_conn().execute(
            self._FACE_SELECT
            + " WHERE f.status IN ('unassigned', 'suggested') "
            + " ORDER BY f.cluster_id ASC, f.det_score DESC"
        ).fetchall()
        grouped: Dict[int, List[FaceRecord]] = {}
        next_singleton_id = -1
        for r in rows:
            face = self._row_to_face(r)
            cid = face.cluster_id
            if cid is None or cid < 0:
                cid = next_singleton_id
                next_singleton_id -= 1
            grouped.setdefault(cid, []).append(face)

        clusters = list(grouped.items())
        clusters.sort(key=lambda item: (-len(item[1]), item[0]))
        return clusters

    def confirm_faces(self, face_ids: Sequence[int], person_id: int) -> int:
        """
        Confirm or reclassify one or more faces as belonging to person_id.
        If a face was previously confirmed or suggested as a different person,
        records a rejection for that previous person so the suggestion engine
        learns from the correction.
        """
        if not face_ids:
            return 0
        ids = [int(fid) for fid in face_ids]
        now = time.time()
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                prev_rejections: List[Tuple[int, int, float]] = []
                for id_chunk in _chunked(ids):
                    placeholders = ",".join("?" for _ in id_chunk)
                    # Record rejections for any previous (different) person assignment/suggestion
                    prev_rows = conn.execute(
                        f"""
                        SELECT id, person_id, suggested_person_id
                        FROM faces
                        WHERE id IN ({placeholders})
                        """,
                        id_chunk,
                    ).fetchall()
                    for r in prev_rows:
                        fid = int(r["id"])
                        if r["person_id"] is not None and int(r["person_id"]) != person_id:
                            prev_rejections.append((fid, int(r["person_id"]), now))
                        if (
                            r["suggested_person_id"] is not None
                            and int(r["suggested_person_id"]) != person_id
                        ):
                            prev_rejections.append((fid, int(r["suggested_person_id"]), now))

                    # Clear cover_face_id from any OTHER person that used these faces as avatar
                    conn.execute(
                        f"""
                        UPDATE people SET cover_face_id = NULL
                        WHERE id != ? AND cover_face_id IN ({placeholders})
                        """,
                        [person_id, *id_chunk],
                    )
                    conn.execute(
                        f"""
                        UPDATE faces
                        SET person_id = ?, status = 'confirmed',
                            suggested_person_id = NULL, suggestion_score = 0.0,
                            cluster_id = NULL
                        WHERE id IN ({placeholders})
                        """,
                        [person_id, *id_chunk],
                    )
                    # Remove any prior rejection for these faces for this person
                    conn.execute(
                        f"""
                        DELETE FROM face_rejections
                        WHERE person_id = ? AND face_id IN ({placeholders})
                        """,
                        [person_id, *id_chunk],
                    )
                    # Mark affected photos dirty
                    conn.execute(
                        f"""
                        UPDATE photos SET dirty = 1
                        WHERE id IN (SELECT DISTINCT photo_id FROM faces WHERE id IN ({placeholders}))
                        """,
                        id_chunk,
                    )

                if prev_rejections:
                    conn.executemany(
                        """
                        INSERT OR IGNORE INTO face_rejections (face_id, person_id, rejected_at)
                        VALUES (?, ?, ?)
                        """,
                        prev_rejections,
                    )
                # Ensure person has a cover thumbnail
                conn.execute(
                    """
                    UPDATE people SET cover_face_id = ?
                    WHERE id = ? AND cover_face_id IS NULL
                    """,
                    (ids[0], person_id),
                )
                conn.execute("COMMIT")
                return len(ids)
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def reject_suggestions(self, face_ids: Sequence[int], person_id: int) -> int:
        """Explicitly reject suggested faces for person_id so they are never suggested again."""
        if not face_ids:
            return 0
        ids = [int(fid) for fid in face_ids]
        now = time.time()
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                conn.executemany(
                    """
                    INSERT OR IGNORE INTO face_rejections (face_id, person_id, rejected_at)
                    VALUES (?, ?, ?)
                    """,
                    [(fid, person_id, now) for fid in ids],
                )
                for id_chunk in _chunked(ids):
                    placeholders = ",".join("?" for _ in id_chunk)
                    conn.execute(
                        f"""
                        UPDATE faces
                        SET status = 'unassigned', suggested_person_id = NULL, suggestion_score = 0.0
                        WHERE id IN ({placeholders}) AND suggested_person_id = ? AND status = 'suggested'
                        """,
                        [*id_chunk, person_id],
                    )
                conn.execute("COMMIT")
                return len(ids)
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def unassign_faces(self, face_ids: Sequence[int]) -> int:
        """
        Remove confirmed person assignment from faces, mark photos dirty,
        and record a rejection for the previous person so the engine does
        not immediately re-suggest the removed face back to them.
        """
        if not face_ids:
            return 0
        ids = [int(fid) for fid in face_ids]
        now = time.time()
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                prev_rejections: List[Tuple[int, int, float]] = []
                for id_chunk in _chunked(ids):
                    placeholders = ",".join("?" for _ in id_chunk)
                    prev_rows = conn.execute(
                        f"""
                        SELECT id, person_id FROM faces
                        WHERE id IN ({placeholders}) AND person_id IS NOT NULL
                        """,
                        id_chunk,
                    ).fetchall()
                    for r in prev_rows:
                        prev_rejections.append((int(r["id"]), int(r["person_id"]), now))
                    conn.execute(
                        f"""
                        UPDATE photos SET dirty = 1
                        WHERE id IN (
                            SELECT DISTINCT photo_id FROM faces
                            WHERE id IN ({placeholders}) AND status = 'confirmed'
                        )
                        """,
                        id_chunk,
                    )
                    conn.execute(
                        f"""
                        UPDATE people SET cover_face_id = NULL
                        WHERE cover_face_id IN ({placeholders})
                        """,
                        id_chunk,
                    )
                    conn.execute(
                        f"""
                        UPDATE faces
                        SET person_id = NULL, status = 'unassigned',
                            suggested_person_id = NULL, suggestion_score = 0.0
                        WHERE id IN ({placeholders})
                        """,
                        id_chunk,
                    )
                if prev_rejections:
                    conn.executemany(
                        """
                        INSERT OR IGNORE INTO face_rejections (face_id, person_id, rejected_at)
                        VALUES (?, ?, ?)
                        """,
                        prev_rejections,
                    )
                conn.execute("COMMIT")
                return len(ids)
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def ignore_faces(
        self, face_ids: Sequence[int], mark_dirty_for_ignores: bool = True
    ) -> int:
        if not face_ids:
            return 0
        ids = [int(fid) for fid in face_ids]
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                for id_chunk in _chunked(ids):
                    placeholders = ",".join("?" for _ in id_chunk)
                    if mark_dirty_for_ignores:
                        conn.execute(
                            f"""
                            UPDATE photos SET dirty = 1
                            WHERE id IN (
                                SELECT DISTINCT photo_id FROM faces
                                WHERE id IN ({placeholders})
                            )
                            """,
                            id_chunk,
                        )
                    else:
                        conn.execute(
                            f"""
                            UPDATE photos SET dirty = 1
                            WHERE id IN (
                                SELECT DISTINCT photo_id FROM faces
                                WHERE id IN ({placeholders}) AND status = 'confirmed'
                            )
                            """,
                            id_chunk,
                        )
                    conn.execute(
                        f"""
                        UPDATE people SET cover_face_id = NULL
                        WHERE cover_face_id IN ({placeholders})
                        """,
                        id_chunk,
                    )
                    conn.execute(
                        f"""
                        UPDATE faces
                        SET person_id = NULL, status = 'ignored',
                            suggested_person_id = NULL, suggestion_score = 0.0,
                            cluster_id = NULL
                        WHERE id IN ({placeholders})
                        """,
                        id_chunk,
                    )
                conn.execute("COMMIT")
                return len(ids)
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def restore_ignored_faces(
        self, face_ids: Sequence[int], mark_dirty_for_ignores: bool = True
    ) -> int:
        if not face_ids:
            return 0
        ids = [int(fid) for fid in face_ids]
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                for id_chunk in _chunked(ids):
                    placeholders = ",".join("?" for _ in id_chunk)
                    if mark_dirty_for_ignores:
                        conn.execute(
                            f"""
                            UPDATE photos SET dirty = 1
                            WHERE id IN (
                                SELECT DISTINCT photo_id FROM faces
                                WHERE id IN ({placeholders}) AND status = 'ignored'
                            )
                            """,
                            id_chunk,
                        )
                    conn.execute(
                        f"""
                        UPDATE faces SET status = 'unassigned'
                        WHERE id IN ({placeholders}) AND status = 'ignored'
                        """,
                        id_chunk,
                    )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

            return len(ids)

    @staticmethod
    def _ignored_signature(
        width: int,
        height: int,
        ignored_boxes: Sequence[Tuple[float, float, float, float]],
        untagged_count: int,
    ) -> str:
        """Stable signature of the ignored-face markers a photo should carry ('' = none)."""
        if not ignored_boxes:
            return ""
        w = float(max(1, width))
        h = float(max(1, height))
        parts = sorted(
            f"{x1 / w:.2f},{y1 / h:.2f},{x2 / w:.2f},{y2 / h:.2f}"
            for (x1, y1, x2, y2) in ignored_boxes
        )
        flag = 1 if untagged_count == 0 else 0
        raw = "|".join(parts) + f"|U{flag}"
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]

    def _compute_ignored_signatures(self, photo_ids: Sequence[int]) -> Dict[int, str]:
        """Compute the current expected ignored-marker signature for each photo id."""
        out: Dict[int, str] = {}
        ids = [int(i) for i in photo_ids]
        conn = self._get_conn()
        for id_chunk in _chunked(ids):
            placeholders = ",".join("?" for _ in id_chunk)
            dims = {
                int(r["id"]): (int(r["width"]), int(r["height"]))
                for r in conn.execute(
                    f"SELECT id, width, height FROM photos WHERE id IN ({placeholders})",
                    id_chunk,
                ).fetchall()
            }
            boxes: Dict[int, List[Tuple[float, float, float, float]]] = {}
            untagged: Dict[int, int] = {}
            for r in conn.execute(
                f"""
                SELECT photo_id, status, bbox_x1, bbox_y1, bbox_x2, bbox_y2
                FROM faces
                WHERE photo_id IN ({placeholders})
                  AND status IN ('ignored', 'unassigned', 'suggested')
                """,
                id_chunk,
            ).fetchall():
                pid = int(r["photo_id"])
                if r["status"] == "ignored":
                    boxes.setdefault(pid, []).append(
                        (
                            float(r["bbox_x1"]),
                            float(r["bbox_y1"]),
                            float(r["bbox_x2"]),
                            float(r["bbox_y2"]),
                        )
                    )
                else:
                    untagged[pid] = untagged.get(pid, 0) + 1
            for pid in id_chunk:
                w, h = dims.get(pid, (0, 0))
                out[pid] = self._ignored_signature(
                    w, h, boxes.get(pid, []), untagged.get(pid, 0)
                )
        return out

    def record_ignored_signatures(self, photo_ids: Sequence[int]) -> None:
        """Remember that these photos' files now match their current ignored faces."""
        ids = [int(i) for i in photo_ids]
        if not ids:
            return
        sigs = self._compute_ignored_signatures(ids)
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                conn.executemany(
                    "UPDATE photos SET ignored_sig = ? WHERE id = ?",
                    [(sig, pid) for pid, sig in sigs.items()],
                )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def get_photos_needing_ignore_write(self) -> Tuple[List[PhotoRecord], int]:
        """
        Return (photos whose file markers are out of date, total photos with ignored faces).
        A photo needs a write when its current ignored faces differ from what was last
        written to (or read from) the file, including stale markers that must be cleared.
        """
        conn = self._get_conn()
        with_ignored = {
            int(r["photo_id"])
            for r in conn.execute(
                "SELECT DISTINCT photo_id FROM faces WHERE status = 'ignored'"
            ).fetchall()
        }
        stale = {
            int(r["id"])
            for r in conn.execute(
                "SELECT id FROM photos WHERE ignored_sig IS NOT NULL AND ignored_sig != ''"
            ).fetchall()
        }
        candidates = sorted(with_ignored | stale)
        if not candidates:
            return [], 0
        current = self._compute_ignored_signatures(candidates)
        stored: Dict[int, str] = {}
        for id_chunk in _chunked(candidates):
            placeholders = ",".join("?" for _ in id_chunk)
            for r in conn.execute(
                f"SELECT id, ignored_sig FROM photos WHERE id IN ({placeholders})",
                id_chunk,
            ).fetchall():
                stored[int(r["id"])] = str(r["ignored_sig"] or "")
        need_ids = [pid for pid in candidates if current.get(pid, "") != stored.get(pid, "")]
        photos = self.get_dirty_photos(photo_ids=need_ids, include_clean_if_explicit_ids=True)
        return photos, len(with_ignored)

    def mark_photos_dirty(self, photo_ids: Sequence[int]) -> int:
        ids = [int(i) for i in photo_ids]
        if not ids:
            return 0
        total = 0
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                for id_chunk in _chunked(ids):
                    placeholders = ",".join("?" for _ in id_chunk)
                    cur = conn.execute(
                        f"UPDATE photos SET dirty = 1 WHERE id IN ({placeholders})",
                        id_chunk,
                    )
                    total += int(cur.rowcount or 0)
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        return total

    def get_photos_with_ignored_faces(self) -> List[PhotoRecord]:
        """Return all photos that currently contain at least one ignored face."""
        rows = self._get_conn().execute(
            """
            SELECT DISTINCT p.id, p.path, p.file_size, p.mtime, p.width, p.height,
                   p.existing_keywords, p.existing_people, p.dirty
            FROM photos p
            JOIN faces f ON f.photo_id = p.id
            WHERE f.status = 'ignored'
            ORDER BY p.id ASC
            """
        ).fetchall()
        return [
            PhotoRecord(
                id=int(r["id"]),
                path=str(r["path"]),
                file_size=int(r["file_size"]),
                mtime=float(r["mtime"]),
                width=int(r["width"]),
                height=int(r["height"]),
                existing_keywords=json.loads(r["existing_keywords"] or "[]"),
                existing_people=json.loads(r["existing_people"] or "[]"),
                dirty=bool(r["dirty"]),
            )
            for r in rows
        ]

    def mark_ignored_photos_dirty(self) -> int:
        """Mark all photos containing at least one ignored face as dirty = 1."""
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                cur = conn.execute(
                    """
                    UPDATE photos SET dirty = 1
                    WHERE id IN (
                        SELECT DISTINCT photo_id FROM faces WHERE status = 'ignored'
                    )
                    """
                )
                conn.execute("COMMIT")
                return int(cur.rowcount or 0)
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def detach_faces_from_cluster(
        self,
        face_ids: Sequence[int],
        rejected_person_name: Optional[str] = None,
    ) -> int:
        """
        Remove faces from their current unnamed cluster (sets cluster_id = NULL)
        without ignoring or deleting them. Optionally records a rejection for the
        cluster's suggested person so those faces are not immediately re-suggested
        as that person.
        """
        if not face_ids:
            return 0
        ids = [int(fid) for fid in face_ids]
        now = time.time()
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                rej_pid: Optional[int] = None
                if rejected_person_name and rejected_person_name.strip():
                    row = conn.execute(
                        "SELECT id FROM people WHERE LOWER(name) = LOWER(?) LIMIT 1",
                        (rejected_person_name.strip(),),
                    ).fetchone()
                    if row is not None:
                        rej_pid = int(row["id"])

                for id_chunk in _chunked(ids):
                    placeholders = ",".join("?" for _ in id_chunk)
                    conn.execute(
                        f"""
                        UPDATE faces
                        SET cluster_id = NULL
                        WHERE id IN ({placeholders})
                          AND status IN ('unassigned', 'suggested')
                        """,
                        id_chunk,
                    )
                    if rej_pid is not None:
                        conn.executemany(
                            """
                            INSERT OR IGNORE INTO face_rejections (face_id, person_id, rejected_at)
                            VALUES (?, ?, ?)
                            """,
                            [(fid, rej_pid, now) for fid in id_chunk],
                        )
                        conn.execute(
                            f"""
                            UPDATE faces
                            SET suggested_person_id = NULL,
                                suggestion_score = 0.0,
                                status = 'unassigned'
                            WHERE id IN ({placeholders})
                              AND suggested_person_id = ?
                              AND status IN ('unassigned', 'suggested')
                            """,
                            [*id_chunk, rej_pid],
                        )
                conn.execute("COMMIT")
                return len(ids)
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def get_photo_by_id(self, photo_id: int) -> Optional[PhotoRecord]:
        row = self._get_conn().execute(
            """
            SELECT id, path, file_size, mtime, width, height,
                   existing_keywords, existing_people, dirty
            FROM photos
            WHERE id = ?
            """,
            (int(photo_id),),
        ).fetchone()
        return self._row_to_photo(row) if row is not None else None

    def insert_manual_face(
        self,
        photo_id: int,
        bbox: Tuple[float, float, float, float],
        thumbnail_path: str,
        person_id: Optional[int] = None,
    ) -> int:
        """
        Insert a user-drawn face box (for faces missed by the detector).
        Uses det_score=0.0 and a zero embedding so it participates in tagging
        and metadata export without polluting AI cosine-similarity matching.
        """
        x1, y1, x2, y2 = bbox
        zero_emb = np.zeros(self.EMBEDDING_DIM, dtype=np.float32).tobytes()
        status = "confirmed" if person_id is not None else "unassigned"
        now = time.time()
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                cur = conn.execute(
                    """
                    INSERT INTO faces (
                        photo_id, bbox_x1, bbox_y1, bbox_x2, bbox_y2,
                        det_score, thumbnail_path, embedding,
                        person_id, status, suggested_person_id,
                        suggestion_score, cluster_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, 0.0, ?, ?, ?, ?, NULL, 0.0, NULL, ?)
                    """,
                    (
                        int(photo_id),
                        float(x1),
                        float(y1),
                        float(x2),
                        float(y2),
                        str(thumbnail_path),
                        zero_emb,
                        person_id,
                        status,
                        now,
                    ),
                )
                face_id = int(cur.lastrowid)
                if person_id is not None:
                    conn.execute("UPDATE photos SET dirty = 1 WHERE id = ?", (int(photo_id),))
                    conn.execute(
                        "UPDATE people SET cover_face_id = ? WHERE id = ? AND cover_face_id IS NULL",
                        (face_id, int(person_id)),
                    )
                conn.execute("COMMIT")
                return face_id
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

    def delete_face(self, face_id: int, thumb_db: Optional[ThumbDatabase] = None) -> bool:
        """Permanently delete a face box (e.g. a misdrawn manual box) and mark photo dirty if confirmed."""
        thumb_path = ""
        with self._write_lock:
            conn = self._get_conn()
            row = conn.execute(
                "SELECT photo_id, status, thumbnail_path FROM faces WHERE id = ?",
                (int(face_id),),
            ).fetchone()
            if row is None:
                return False
            photo_id = int(row["photo_id"])
            was_confirmed = str(row["status"]) == "confirmed"
            thumb_path = str(row["thumbnail_path"] or "")

            conn.execute("BEGIN")
            try:
                conn.execute(
                    "UPDATE people SET cover_face_id = NULL WHERE cover_face_id = ?",
                    (int(face_id),),
                )
                conn.execute("DELETE FROM faces WHERE id = ?", (int(face_id),))
                if was_confirmed:
                    conn.execute("UPDATE photos SET dirty = 1 WHERE id = ?", (photo_id,))
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise


        if thumb_path.startswith("db:") and thumb_db is not None:
            try:
                thumb_db.delete_many([thumb_path])
            except Exception:
                pass
        return True

    # ------------------------------------------------------------------
    # Embeddings & Bulk Suggestion/Cluster Updates
    # ------------------------------------------------------------------

    def set_faces_training_excluded(self, face_ids: Sequence[int], excluded: bool) -> int:
        """
        Mark or unmark faces as excluded from AI reference training.
        Excluded faces remain tagged as their person and export to metadata,
        but are never used as reference embeddings for suggestions.
        """
        if not face_ids:
            return 0
        ids = [int(fid) for fid in face_ids]
        val = 1 if excluded else 0
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                for id_chunk in _chunked(ids):
                    placeholders = ",".join("?" for _ in id_chunk)
                    conn.execute(
                        f"UPDATE faces SET exclude_from_training = ? WHERE id IN ({placeholders})",
                        [val, *id_chunk],
                    )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

        return len(ids)

    def get_confirmed_embeddings_by_person(
        self,
        min_ref_det_score: float = 0.72,
        min_ref_box_px: float = 40.0,
        min_clear_faces: int = 3,
    ) -> Dict[int, np.ndarray]:
        """
        Return {person_id: np.ndarray of shape (N, 512) float32} combining
        currently confirmed active faces AND archived learned embeddings.

        Quality gate:
        - Always excludes manual boxes (det_score <= 0) and faces explicitly
          marked exclude_from_training = 1.
        - When a person has at least `min_clear_faces` high-confidence clear
          faces (det_score >= 0.72 and bbox >= 40px), uses ONLY those clear
          faces as AI references so blurry/side-profile/back-of-head photos
          never pollute suggestions.
        """
        conn = self._get_conn()
        active_rows = conn.execute(
            """
            SELECT person_id, embedding, det_score,
                   (bbox_x2 - bbox_x1) AS bw, (bbox_y2 - bbox_y1) AS bh
            FROM faces
            WHERE status = 'confirmed'
              AND person_id IS NOT NULL
              AND det_score > 0.0
              AND exclude_from_training = 0
            """
        ).fetchall()
        archived_rows = conn.execute(
            "SELECT person_id, embedding FROM person_embeddings"
        ).fetchall()

        clear_by_person: Dict[int, List[np.ndarray]] = {}
        all_by_person: Dict[int, List[np.ndarray]] = {}

        for r in active_rows:
            pid = int(r["person_id"])
            vec = self.decode_embedding(r["embedding"])
            if float(np.linalg.norm(vec)) <= 1e-6:
                continue
            all_by_person.setdefault(pid, []).append(vec)
            det_s = float(r["det_score"] or 0.0)
            min_side = min(float(r["bw"] or 0.0), float(r["bh"] or 0.0))
            if det_s >= min_ref_det_score and min_side >= min_ref_box_px:
                clear_by_person.setdefault(pid, []).append(vec)

        for r in archived_rows:
            pid = int(r["person_id"])
            vec = self.decode_embedding(r["embedding"])
            if float(np.linalg.norm(vec)) <= 1e-6:
                continue
            all_by_person.setdefault(pid, []).append(vec)
            clear_by_person.setdefault(pid, []).append(vec)

        out: Dict[int, np.ndarray] = {}
        for pid, all_vecs in all_by_person.items():
            clear_vecs = clear_by_person.get(pid, [])
            chosen = clear_vecs if len(clear_vecs) >= min_clear_faces else all_vecs
            if chosen:
                out[pid] = np.vstack(chosen).astype(np.float32)
        return out

    def get_embeddings_for_face_ids(self, face_ids: Sequence[int]) -> Tuple[List[int], np.ndarray]:
        """Return (face_ids, embeddings_matrix) for detected faces (det_score > 0)."""
        if not face_ids:
            return [], np.empty((0, self.EMBEDDING_DIM), dtype=np.float32)
        ids = [int(fid) for fid in face_ids]
        conn = self._get_conn()
        found_ids: List[int] = []
        blobs: List[bytes] = []
        for id_chunk in _chunked(ids):
            placeholders = ",".join("?" for _ in id_chunk)
            rows = conn.execute(
                f"SELECT id, embedding FROM faces WHERE id IN ({placeholders}) AND det_score > 0.0",
                id_chunk,
            ).fetchall()
            for r in rows:
                found_ids.append(int(r["id"]))
                blobs.append(r["embedding"])
        if not found_ids:
            return [], np.empty((0, self.EMBEDDING_DIM), dtype=np.float32)
        matrix = np.empty((len(blobs), self.EMBEDDING_DIM), dtype=np.float32)
        for i, b in enumerate(blobs):
            matrix[i] = np.frombuffer(b, dtype=np.float32)
        return found_ids, matrix

    def get_candidate_unassigned_embeddings(self) -> Tuple[List[int], np.ndarray]:
        """
        Return (face_ids, embeddings_matrix) for all non-confirmed, non-ignored
        AI-detected faces (det_score > 0).
        """
        rows = self._get_conn().execute(
            """
            SELECT id, embedding
            FROM faces
            WHERE status IN ('unassigned', 'suggested') AND det_score > 0.0
            ORDER BY id ASC
            """
        ).fetchall()
        if not rows:
            return [], np.empty((0, self.EMBEDDING_DIM), dtype=np.float32)
        face_ids = [int(r["id"]) for r in rows]
        matrix = np.empty((len(rows), self.EMBEDDING_DIM), dtype=np.float32)
        for i, r in enumerate(rows):
            matrix[i] = np.frombuffer(r["embedding"], dtype=np.float32)
        return face_ids, matrix

    def get_confirmed_embeddings_for_person(
        self, person_id: int
    ) -> Tuple[List[int], np.ndarray]:
        """Return (face_ids, embeddings_matrix) for a person's confirmed AI-detected faces."""
        rows = self._get_conn().execute(
            """
            SELECT id, embedding
            FROM faces
            WHERE person_id = ? AND status = 'confirmed' AND det_score > 0.0
            ORDER BY id ASC
            """,
            (int(person_id),),
        ).fetchall()
        if not rows:
            return [], np.empty((0, self.EMBEDDING_DIM), dtype=np.float32)
        face_ids = [int(r["id"]) for r in rows]
        matrix = np.empty((len(rows), self.EMBEDDING_DIM), dtype=np.float32)
        for i, r in enumerate(rows):
            matrix[i] = np.frombuffer(r["embedding"], dtype=np.float32)
        return face_ids, matrix

    def get_suggested_embeddings_for_person(
        self, person_id: int
    ) -> Tuple[List[int], np.ndarray]:
        """Return (face_ids, embeddings_matrix) for a person's pending suggested AI-detected faces."""
        rows = self._get_conn().execute(
            """
            SELECT id, embedding
            FROM faces
            WHERE suggested_person_id = ? AND status = 'suggested' AND det_score > 0.0
            ORDER BY id ASC
            """,
            (int(person_id),),
        ).fetchall()
        if not rows:
            return [], np.empty((0, self.EMBEDDING_DIM), dtype=np.float32)
        face_ids = [int(r["id"]) for r in rows]
        matrix = np.empty((len(rows), self.EMBEDDING_DIM), dtype=np.float32)
        for i, r in enumerate(rows):
            matrix[i] = np.frombuffer(r["embedding"], dtype=np.float32)
        return face_ids, matrix

    def get_all_rejections(self) -> Set[Tuple[int, int]]:
        rows = self._get_conn().execute(
            "SELECT face_id, person_id FROM face_rejections"
        ).fetchall()
        return {(int(r["face_id"]), int(r["person_id"])) for r in rows}

    def get_suggested_person_map(self) -> Dict[int, int]:
        """Return {face_id: suggested_person_id} for all above-threshold suggested faces."""
        rows = self._get_conn().execute(
            """
            SELECT id, suggested_person_id
            FROM faces
            WHERE status = 'suggested' AND suggested_person_id IS NOT NULL
            """
        ).fetchall()
        return {int(r["id"]): int(r["suggested_person_id"]) for r in rows}

    def apply_suggestions(self, suggestions: Dict[int, Tuple[int, float]]) -> None:
        """
        Replace all current 'suggested' states with the freshly computed map
        {face_id: (person_id, score)}.
        """
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                conn.execute(
                    """
                    UPDATE faces
                    SET status = 'unassigned', suggested_person_id = NULL, suggestion_score = 0.0
                    WHERE status = 'suggested'
                    """
                )
                if suggestions:
                    conn.executemany(
                        """
                        UPDATE faces
                        SET status = 'suggested', suggested_person_id = ?, suggestion_score = ?
                        WHERE id = ?
                          AND status = 'unassigned'
                          AND EXISTS (SELECT 1 FROM people WHERE id = ?)
                          AND NOT EXISTS (
                              SELECT 1 FROM face_rejections
                              WHERE face_id = faces.id AND person_id = ?
                          )
                        """,
                        [
                            (pid, float(score), fid, pid, pid)
                            for fid, (pid, score) in suggestions.items()
                        ],
                    )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise


    def apply_clusters(self, cluster_map: Dict[int, int]) -> None:
        """Update cluster_id for unassigned/suggested faces."""
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                conn.execute(
                    "UPDATE faces SET cluster_id = NULL WHERE status IN ('unassigned', 'suggested')"
                )
                if cluster_map:
                    conn.executemany(
                        """
                        UPDATE faces SET cluster_id = ?
                        WHERE id = ? AND status IN ('unassigned', 'suggested')
                        """,
                        [(int(cid), int(fid)) for fid, cid in cluster_map.items()],
                    )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise


    def get_library_stats(self) -> Dict[str, int]:
        conn = self._get_conn()
        p_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_photos,
                COALESCE(SUM(CASE WHEN dirty = 1 THEN 1 ELSE 0 END), 0) AS dirty_photos
            FROM photos
            """
        ).fetchone()
        people = conn.execute("SELECT COUNT(*) AS c FROM people").fetchone()["c"]
        f_row = conn.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN status = 'confirmed' THEN 1 ELSE 0 END), 0) AS confirmed,
                COALESCE(SUM(CASE WHEN status = 'suggested' THEN 1 ELSE 0 END), 0) AS suggested,
                COALESCE(SUM(CASE WHEN status IN ('unassigned', 'suggested') THEN 1 ELSE 0 END), 0) AS unassigned,
                COALESCE(SUM(CASE WHEN status = 'ignored' THEN 1 ELSE 0 END), 0) AS ignored,
                COUNT(DISTINCT CASE
                    WHEN status IN ('unassigned', 'suggested')
                         AND cluster_id IS NOT NULL AND cluster_id >= 0
                    THEN cluster_id END
                ) AS named_clusters,
                COALESCE(SUM(CASE
                    WHEN status IN ('unassigned', 'suggested')
                         AND (cluster_id IS NULL OR cluster_id < 0)
                    THEN 1 ELSE 0 END
                ), 0) AS singleton_clusters
            FROM faces
            """
        ).fetchone()
        clusters = int(f_row["named_clusters"] or 0) + int(f_row["singleton_clusters"] or 0)
        return {
            "photos": int(p_row["total_photos"] or 0),
            "people": int(people or 0),
            "confirmed": int(f_row["confirmed"] or 0),
            "suggested": int(f_row["suggested"] or 0),
            "unassigned": int(f_row["unassigned"] or 0),
            "clusters": clusters,
            "ignored": int(f_row["ignored"] or 0),
            "dirty": int(p_row["dirty_photos"] or 0),
        }

    def get_all_photos_for_keyword_cleanup(self) -> List[Tuple[int, str, List[str]]]:
        """
        Return [(photo_id, path, known_person_names), ...] for every photo in the
        database, combining existing_people + current confirmed face names.
        """
        conn = self._get_conn()
        photo_rows = conn.execute(
            "SELECT id, path, existing_people FROM photos ORDER BY path ASC"
        ).fetchall()
        face_rows = conn.execute(
            """
            SELECT f.photo_id, p.name
            FROM faces f
            JOIN people p ON p.id = f.person_id
            WHERE f.status = 'confirmed' AND p.name IS NOT NULL
            """
        ).fetchall()
        by_photo: Dict[int, List[str]] = {}
        for fr in face_rows:
            by_photo.setdefault(int(fr["photo_id"]), []).append(str(fr["name"]))

        out: List[Tuple[int, str, List[str]]] = []
        for pr in photo_rows:
            pid = int(pr["id"])
            names: List[str] = list(by_photo.get(pid, ()))
            try:
                ex_ppl = json.loads(pr["existing_people"] or "[]")
                if isinstance(ex_ppl, list):
                    names.extend(str(x) for x in ex_ppl if x)
            except Exception:
                pass
            dedup = list(dict.fromkeys(n.strip() for n in names if n and n.strip()))
            out.append((pid, str(pr["path"]), dedup))
        return out

    def update_photos_after_keyword_cleanup(
        self, cleaned: Sequence[Tuple[int, int, float, List[str]]]
    ) -> None:
        """
        Update file_size, mtime, and existing_keywords in SQLite after stripping
        person names from keywords so incremental scans stay in sync.
        """
        if not cleaned:
            return
        with self._write_lock:
            conn = self._get_conn()
            conn.execute("BEGIN")
            try:
                conn.executemany(
                    """
                    UPDATE photos
                    SET file_size = ?, mtime = ?, existing_keywords = ?
                    WHERE id = ?
                    """,
                    [
                        (
                            int(new_size),
                            float(new_mtime),
                            json.dumps(list(remaining_kw), ensure_ascii=False),
                            int(photo_id),
                        )
                        for photo_id, new_size, new_mtime, remaining_kw in cleaned
                    ],
                )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise


    def get_confirmed_photos_for_upgrade(self) -> List[PhotoRecord]:
        """Return all library photos that have at least one confirmed face tag."""
        rows = self._get_conn().execute(
            """
            SELECT DISTINCT p.id, p.path, p.file_size, p.mtime, p.width, p.height,
                   p.existing_keywords, p.existing_people, p.dirty
            FROM photos p
            JOIN faces f ON f.photo_id = p.id
            WHERE f.status = 'confirmed' AND f.person_id IS NOT NULL
            ORDER BY p.path ASC
            """
        ).fetchall()
        return [self._row_to_photo(r) for r in rows]
