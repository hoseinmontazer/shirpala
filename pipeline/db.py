import sqlite3
from typing import Optional, Dict, Any, List
from pathlib import Path
from .config import DB_PATH

def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    path = db_path or DB_PATH
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn

def init_db(db_path: Optional[Path] = None):
    """Initialize the SQLite database schema if not present."""
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS articles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT UNIQUE NOT NULL,
                source_name TEXT NOT NULL,
                original_title TEXT NOT NULL,
                original_summary TEXT,
                original_published TEXT,
                translated_title TEXT,
                description TEXT,
                translated_content TEXT,
                slug TEXT,
                tags TEXT,
                categories TEXT,
                content_kind TEXT DEFAULT 'deep_dive',
                status TEXT NOT NULL DEFAULT 'FETCHED', -- FETCHED, TRANSLATED, APPROVED, FLAGGED, PUBLISHED, FAILED
                audit_score INTEGER DEFAULT 0,
                audit_notes TEXT,
                output_file TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                published_at TIMESTAMP
            )
        """)
        # Migrate existing DBs safely if content_kind column is missing
        cols = {row[1] for row in cursor.execute("PRAGMA table_info(articles)").fetchall()}
        if "content_kind" not in cols:
            cursor.execute("ALTER TABLE articles ADD COLUMN content_kind TEXT DEFAULT 'deep_dive'")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_url ON articles(url)")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_articles_status ON articles(status)")
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS schedule_slots (
                slot TEXT PRIMARY KEY,
                started_at TIMESTAMP NOT NULL
            )
        """)
        conn.commit()

def slot_already_started(slot_key: str, db_path: Optional[Path] = None) -> bool:
    """True if this named schedule slot already fired today (key includes the date)."""
    try:
        with get_connection(db_path) as conn:
            row = conn.execute(
                "SELECT 1 FROM schedule_slots WHERE slot = ? LIMIT 1", (slot_key,)
            ).fetchone()
        return row is not None
    except Exception:
        return False

def mark_slot_started(slot_key: str, db_path: Optional[Path] = None):
    """Record that a schedule slot fired; drop stale rows older than 3 days."""
    try:
        with get_connection(db_path) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO schedule_slots (slot, started_at) VALUES (?, CURRENT_TIMESTAMP)",
                (slot_key,),
            )
            conn.execute(
                "DELETE FROM schedule_slots WHERE started_at < datetime('now', '-3 days')"
            )
            conn.commit()
    except Exception as e:
        print(f"⚠️ Could not mark schedule slot {slot_key}: {e}")

def is_url_processed(url: str, db_path: Optional[Path] = None) -> bool:
    """Check if the given article URL was already fetched/processed."""
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM articles WHERE url = ?", (url.strip(),))
        return cursor.fetchone() is not None

def record_fetched_article(
    url: str,
    source_name: str,
    original_title: str,
    original_summary: str = "",
    original_published: str = "",
    db_path: Optional[Path] = None
) -> int:
    """Insert a new article record."""
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO articles (url, source_name, original_title, original_summary, original_published, status)
            VALUES (?, ?, ?, ?, ?, 'FETCHED')
        """, (url.strip(), source_name, original_title.strip(), original_summary, original_published))
        conn.commit()
        return cursor.lastrowid

def record_translation(
    article_id: int,
    translated_title: str,
    description: str,
    translated_content: str,
    slug: str,
    tags: str,
    categories: str,
    content_kind: str = "deep_dive",
    db_path: Optional[Path] = None
):
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE articles
            SET translated_title = ?,
                description = ?,
                translated_content = ?,
                slug = ?,
                tags = ?,
                categories = ?,
                content_kind = ?,
                status = 'TRANSLATED'
            WHERE id = ?
        """, (translated_title, description, translated_content, slug, tags, categories, content_kind, article_id))
        conn.commit()

def record_audit_result(
    article_id: int,
    audit_score: int,
    audit_notes: str,
    is_approved: bool,
    output_file: Optional[str] = None,
    db_path: Optional[Path] = None
):
    status = "PUBLISHED" if is_approved else "FLAGGED"
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE articles
            SET audit_score = ?,
                audit_notes = ?,
                status = ?,
                output_file = ?,
                published_at = CASE WHEN ? THEN CURRENT_TIMESTAMP ELSE NULL END
            WHERE id = ?
        """, (audit_score, audit_notes, status, output_file, is_approved, article_id))
        conn.commit()

def get_stats(db_path: Optional[Path] = None) -> Dict[str, int]:
    """Retrieve counts by status."""
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT status, count(*) as cnt FROM articles GROUP BY status")
        counts = {row["status"]: row["cnt"] for row in cursor.fetchall()}
        return counts


def get_published_counts_by_source(db_path: Optional[Path] = None) -> Dict[str, int]:
    """Retrieve count of published articles per source for fair rotation."""
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT source_name, count(*) as cnt FROM articles WHERE status = 'PUBLISHED' GROUP BY source_name"
        )
        return {row["source_name"]: row["cnt"] for row in cursor.fetchall()}


def get_recent_formats(limit: int = 5, db_path: Optional[Path] = None) -> List[str]:
    """Return content_kind of the most recently published articles for format diversity."""
    try:
        with get_connection(db_path) as conn:
            rows = conn.execute(
                """
                SELECT content_kind FROM articles
                WHERE status = 'PUBLISHED' AND content_kind IS NOT NULL AND content_kind != ''
                ORDER BY COALESCE(published_at, created_at) DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [row["content_kind"] for row in rows]
    except Exception:
        return []


def get_fetched_candidates(limit: int = 30, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Retrieve previously fetched but not yet translated/published articles."""
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT id, url, source_name, original_title, original_summary, original_published
            FROM articles
            WHERE status = 'FETCHED'
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        )
        return [
            {
                "article_id": row["id"],
                "url": row["url"],
                "source_name": row["source_name"],
                "title": row["original_title"],
                "summary": row["original_summary"] or "",
                "published": row["original_published"] or "",
            }
            for row in cursor.fetchall()
        ]
