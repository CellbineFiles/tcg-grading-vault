import threading
import io
import json
import os
import csv
import re
import shutil
import sqlite3
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import quote_plus, urljoin

import openpyxl
import time
from concurrent.futures import ThreadPoolExecutor
import requests
from requests.adapters import HTTPAdapter
from bs4 import BeautifulSoup
from PIL import Image, ImageOps
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from infographic import generate_card_infographic, generate_multi_cards_infographic, generate_summary_infographic

BASE_DIR = Path(__file__).resolve().parent

_HTTP_SESSION = requests.Session()
_HTTP_ADAPTER = HTTPAdapter(pool_connections=16, pool_maxsize=16)
_HTTP_SESSION.mount("https://", _HTTP_ADAPTER)
_HTTP_SESSION.mount("http://", _HTTP_ADAPTER)

_MARKET_CACHE_LOCK = threading.Lock()
_MARKET_SEARCH_CACHE = {}
_MARKET_CACHE_TTL_S = 300.0


def _cache_get(key):
    now = time.monotonic()
    with _MARKET_CACHE_LOCK:
        entry = _MARKET_SEARCH_CACHE.get(key)
        if entry and (now - entry[0]) < _MARKET_CACHE_TTL_S:
            import copy
            return copy.deepcopy(entry[1])
        if entry:
            _MARKET_SEARCH_CACHE.pop(key, None)
    return None


def _cache_set(key, val):
    if not val or not val.get("success"):
        return
    import copy
    with _MARKET_CACHE_LOCK:
        if len(_MARKET_SEARCH_CACHE) >= 200:
            oldest_k = min(_MARKET_SEARCH_CACHE, key=lambda k: _MARKET_SEARCH_CACHE[k][0])
            _MARKET_SEARCH_CACHE.pop(oldest_k, None)
        _MARKET_SEARCH_CACHE[key] = (time.monotonic(), copy.deepcopy(val))


def _resolve_data_dir() -> Path:
    local_data = BASE_DIR / "data"
    local_db = local_data / "tcg_tracker.db"
    parent_data = BASE_DIR.parent / "data"
    parent_db = parent_data / "tcg_tracker.db"
    if parent_db.exists():
        if not local_db.exists():
            return parent_data
        try:
            c_loc = sqlite3.connect(local_db).execute("SELECT COUNT(*) FROM submissions").fetchone()[0]
            c_par = sqlite3.connect(parent_db).execute("SELECT COUNT(*) FROM submissions").fetchone()[0]
            if c_loc == 0 and c_par > 0:
                return parent_data
        except Exception:
            pass
    return local_data


DATA_DIR = _resolve_data_dir()
UPLOADS_DIR = DATA_DIR / "uploads"
RAW_UPLOADS_DIR = UPLOADS_DIR / "raw"
CERT_UPLOADS_DIR = UPLOADS_DIR / "certs"
BRAND_UPLOADS_DIR = UPLOADS_DIR / "brand"
SHARED_SUBS_DIR = DATA_DIR / "shared_submissions"
STATIC_DIR = BASE_DIR / "static"
DB_PATH = DATA_DIR / "tcg_tracker.db"

for d in (DATA_DIR, UPLOADS_DIR, RAW_UPLOADS_DIR, CERT_UPLOADS_DIR, BRAND_UPLOADS_DIR, SHARED_SUBS_DIR, STATIC_DIR):
    d.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Local TCG Grading Tracker", version="3.4.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def no_cache_static(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    return response


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


_PW_PROFILE_LOCK = threading.Lock()

def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    return conn


def clean_card_number(val: str) -> str:
    s = re.sub(r"[^A-Za-z0-9/\-\s]", "", (val or "").strip())
    return re.sub(r"\s+", " ", s).strip()


def init_db() -> None:
    conn = get_db()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS submissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                company TEXT NOT NULL CHECK(company IN ('PSA', 'CGC', 'Beckett', 'TAG')),
                submission_number TEXT DEFAULT '',
                submitted_date TEXT DEFAULT '',
                grading_started_date TEXT DEFAULT '',
                grading_finished_date TEXT DEFAULT '',
                status TEXT DEFAULT 'In Grading',
                submit_channel TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                submission_id INTEGER NOT NULL,
                card_name TEXT NOT NULL,
                card_year TEXT DEFAULT '',
                set_name TEXT DEFAULT '',
                card_number TEXT DEFAULT '',
                language TEXT DEFAULT '',
                language_locked INTEGER DEFAULT 0,
                acquisition_cost REAL DEFAULT 0.0,
                grading_cost REAL DEFAULT 0.0,
                shipping_cost REAL DEFAULT 0.0,
                pred_corners REAL,
                pred_edges REAL,
                pred_centering REAL,
                pred_surface REAL,
                raw_front_image TEXT DEFAULT '',
                raw_back_image TEXT DEFAULT '',
                cert_number TEXT DEFAULT '',
                cert_front_image TEXT DEFAULT '',
                cert_back_image TEXT DEFAULT '',
                cert_lookup_url TEXT DEFAULT '',
                actual_grade TEXT DEFAULT '',
                actual_subgrades TEXT DEFAULT '',
                status TEXT DEFAULT 'In Grading',
                fanatics_url TEXT DEFAULT '',
                sold_price REAL,
                selling_fees REAL DEFAULT 0.0,
                sold_date TEXT DEFAULT '',
                initial_graded_value REAL,
                market_value REAL,
                raw_market_value REAL,
                market_value_source TEXT DEFAULT '',
                pricecharting_url TEXT DEFAULT '',
                psa_images_zip_url TEXT DEFAULT '',
                ebay_order_number TEXT DEFAULT '',
                ebay_item_number TEXT DEFAULT '',
                ebay_shipping_collected REAL DEFAULT 0.0,
                ebay_tax_collected REAL DEFAULT 0.0,
                market_value_updated_at TEXT DEFAULT '',
                pop_report TEXT DEFAULT '',
                sale_source TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (submission_id) REFERENCES submissions(id) ON DELETE CASCADE
            );
            """
        )
        existing_cols = {r[1] for r in conn.execute("PRAGMA table_info(cards)").fetchall()}
        migrations = {
            "card_year": "ALTER TABLE cards ADD COLUMN card_year TEXT DEFAULT ''",
            "language": "ALTER TABLE cards ADD COLUMN language TEXT DEFAULT ''",
            "language_locked": "ALTER TABLE cards ADD COLUMN language_locked INTEGER DEFAULT 0",
            "initial_graded_value": "ALTER TABLE cards ADD COLUMN initial_graded_value REAL",
            "market_value": "ALTER TABLE cards ADD COLUMN market_value REAL",
            "raw_market_value": "ALTER TABLE cards ADD COLUMN raw_market_value REAL",
            "market_value_source": "ALTER TABLE cards ADD COLUMN market_value_source TEXT DEFAULT ''",
            "pricecharting_url": "ALTER TABLE cards ADD COLUMN pricecharting_url TEXT DEFAULT ''",
            "psa_images_zip_url": "ALTER TABLE cards ADD COLUMN psa_images_zip_url TEXT DEFAULT ''",
            "ebay_order_number": "ALTER TABLE cards ADD COLUMN ebay_order_number TEXT DEFAULT ''",
            "ebay_item_number": "ALTER TABLE cards ADD COLUMN ebay_item_number TEXT DEFAULT ''",
            "ebay_shipping_collected": "ALTER TABLE cards ADD COLUMN ebay_shipping_collected REAL DEFAULT 0.0",
            "ebay_tax_collected": "ALTER TABLE cards ADD COLUMN ebay_tax_collected REAL DEFAULT 0.0",
            "market_value_updated_at": "ALTER TABLE cards ADD COLUMN market_value_updated_at TEXT DEFAULT ''",
            "curated_date": "ALTER TABLE cards ADD COLUMN curated_date TEXT DEFAULT ''",
            "pred_overall": "ALTER TABLE cards ADD COLUMN pred_overall TEXT DEFAULT ''",
            "pop_report": "ALTER TABLE cards ADD COLUMN pop_report TEXT DEFAULT ''",
            "sale_source": "ALTER TABLE cards ADD COLUMN sale_source TEXT DEFAULT ''",
        }
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT DEFAULT ''
            );
            """
        )
        for col, sql in migrations.items():
            if col not in existing_cols:
                conn.execute(sql)
        sub_sql_row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='submissions'").fetchone()
        if sub_sql_row and "'TAG'" not in (sub_sql_row["sql"] or ""):
            conn.execute("PRAGMA foreign_keys = OFF;")
            conn.execute("""
                CREATE TABLE submissions_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    company TEXT NOT NULL CHECK(company IN ('PSA', 'CGC', 'Beckett', 'TAG')),
                    submission_number TEXT DEFAULT '',
                    submitted_date TEXT DEFAULT '',
                grading_started_date TEXT DEFAULT '',
                grading_finished_date TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'In Grading',
                    notes TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
            """)
            conn.execute("INSERT INTO submissions_new SELECT * FROM submissions;")
            conn.execute("DROP TABLE submissions;")
            conn.execute("ALTER TABLE submissions_new RENAME TO submissions;")
            conn.execute("PRAGMA foreign_keys = ON;")
        sub_cols = {r[1] for r in conn.execute("PRAGMA table_info(submissions)").fetchall()}
        if "submit_channel" not in sub_cols:
            conn.execute("ALTER TABLE submissions ADD COLUMN submit_channel TEXT DEFAULT ''")
        if "grading_started_date" not in sub_cols:
            conn.execute("ALTER TABLE submissions ADD COLUMN grading_started_date TEXT DEFAULT ''")
        if "grading_finished_date" not in sub_cols:
            conn.execute("ALTER TABLE submissions ADD COLUMN grading_finished_date TEXT DEFAULT ''")
        conn.execute("UPDATE cards SET status = 'Unsold' WHERE status = 'Graded'")
        dirty_nums = conn.execute(
            "SELECT id, card_number FROM cards WHERE card_number LIKE '%#%' OR card_number GLOB '*[^A-Za-z0-9/\\- ]*'"
        ).fetchall()
        for dn in dirty_nums:
            cleaned_cn = clean_card_number(dn["card_number"])
            if cleaned_cn != (dn["card_number"] or ""):
                conn.execute("UPDATE cards SET card_number = ? WHERE id = ?", (cleaned_cn, dn["id"]))
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cards_sub_id ON cards(submission_id);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cards_cert ON cards(cert_number);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cards_status ON cards(status);")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS auctions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT NOT NULL,
                platform TEXT DEFAULT 'eBay',
                title TEXT DEFAULT '',
                image_url TEXT DEFAULT '',
                current_bid REAL DEFAULT 0.0,
                bid_count INTEGER DEFAULT 0,
                time_left TEXT DEFAULT '',
                status TEXT DEFAULT 'Active',
                cost REAL DEFAULT 0.0,
                final_price REAL,
                linked_card_id INTEGER,
                role TEXT DEFAULT 'buying',
                listing_type TEXT DEFAULT 'auction',
                last_refreshed TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        for col_sql in (
            "ALTER TABLE auctions ADD COLUMN role TEXT DEFAULT 'buying'",
            "ALTER TABLE auctions ADD COLUMN listing_type TEXT DEFAULT 'auction'",
        ):
            try:
                conn.execute(col_sql)
            except sqlite3.OperationalError:
                pass
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS imported_bundles (
                bundle_uid TEXT PRIMARY KEY,
                source_name TEXT DEFAULT '',
                submission_id INTEGER,
                imported_at TEXT NOT NULL
            )
            """
        )
        conn.commit()
        conn.execute("UPDATE cards SET market_value = NULL WHERE COALESCE(TRIM(cert_number), '') = '' AND market_value IS NOT NULL")
        conn.commit()
    finally:
        conn.close()


init_db()
try:
    _c = sqlite3.connect(DB_PATH)
    _sc = _c.execute("SELECT COUNT(*) FROM submissions").fetchone()[0]
    _cc = _c.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
    _c.close()
    print(f"[TCG Vault] Database: {DB_PATH} ({_sc} submissions, {_cc} cards)")
except Exception as _e:
    print(f"[TCG Vault] Database check warning: {_e}")


def save_bytes_dedup(content: bytes, subdir: Path, ext: str = ".jpg") -> str:
    if not content:
        return ""
    import hashlib as _hl
    digest = _hl.sha256(content).hexdigest()[:24]
    filename = f"{digest}{ext}"
    dest = subdir / filename
    if not dest.exists():
        dest.write_bytes(content)
    return f"{subdir.name}/{filename}"


def copy_local_upload(rel_path: str) -> str:
    if not rel_path or rel_path.startswith("http"):
        return rel_path or ""
    src = UPLOADS_DIR / rel_path
    if not src.exists() or not src.is_file():
        return ""
    return rel_path


def save_upload_file(upload: Optional[UploadFile], subdir: Path) -> str:
    if not upload or not upload.filename:
        return ""
    content = upload.file.read()
    if not content:
        return ""
    ext = Path(upload.filename).suffix.lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}:
        ext = ".jpg"

    if subdir == RAW_UPLOADS_DIR:
        try:
            im = Image.open(io.BytesIO(content))
            im = ImageOps.exif_transpose(im)
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGB")
            buf = io.BytesIO()
            im.save(buf, format="WEBP", quality=85, method=6)
            return save_bytes_dedup(buf.getvalue(), subdir, ".webp")
        except Exception:
            pass

    return save_bytes_dedup(content, subdir, ext)


def delete_upload_if_local(rel_path: str) -> None:
    if not rel_path or rel_path.startswith("http"):
        return
    try:
        conn = get_db()
        try:
            cnt = conn.execute(
                """
                SELECT COUNT(*) FROM cards
                WHERE raw_front_image = ? OR raw_back_image = ? OR cert_front_image = ? OR cert_back_image = ?
                """,
                (rel_path, rel_path, rel_path, rel_path),
            ).fetchone()[0]
        finally:
            conn.close()
        if cnt > 0:
            return
    except Exception:
        pass
    target = UPLOADS_DIR / rel_path
    if target.exists() and target.is_file():
        try:
            target.unlink()
        except OSError:
            pass


def cleanup_orphan_uploads() -> int:
    removed = 0
    try:
        conn = get_db()
        try:
            rows = conn.execute("SELECT raw_front_image, raw_back_image, cert_front_image, cert_back_image FROM cards").fetchall()
        finally:
            conn.close()
        referenced = set()
        for r in rows:
            for col in ("raw_front_image", "raw_back_image", "cert_front_image", "cert_back_image"):
                val = (r[col] or "").strip()
                if val and not val.startswith("http"):
                    referenced.add(val)
        for sub in (RAW_UPLOADS_DIR, CERT_UPLOADS_DIR):
            if not sub.exists():
                continue
            for p in sub.iterdir():
                if p.is_file():
                    rel = f"{sub.name}/{p.name}"
                    if rel not in referenced:
                        try:
                            p.unlink()
                            removed += 1
                        except OSError:
                            pass
    except Exception:
        pass
    return removed


def extract_cert_number(raw_cert: str) -> str:
    s = str(raw_cert or "").strip()
    if not s:
        return ""
    if s.startswith("http://") or s.startswith("https://"):
        low = s.lower()
        if any(d in low for d in ("psacard.com", "cgc", "beckett.com", "taggrading.com")):
            m = re.search(r"(\d{5,})", s)
            return m.group(1) if m else ""
        return ""
    return s


def build_cert_url(company: str, cert_number: str) -> str:
    c = extract_cert_number(cert_number)
    if not c:
        return ""
    if company == "PSA":
        return f"https://www.psacard.com/cert/{c}"
    if company == "CGC":
        return f"https://www.cgcgrading.com/certlookup/cards/{c}/"
    if company == "Beckett":
        return f"https://www.beckett.com/grading/card-lookup?item_id={c}&item_type=BGS"
    if company == "TAG":
        return f"https://my.taggrading.com/card/{c}"
    return ""


def is_valid_grade(grade_str: str) -> bool:
    g = (grade_str or "").strip()
    return bool(g) and g.lower() not in ("not yet graded", "none", "n/a", "-")


def is_gem_grade(grade_str: str) -> bool:
    g = (grade_str or "").strip()
    return bool(re.search(r"\b10\b", g))


def grade_sort_key(grade_str: str) -> tuple:
    g = (grade_str or "").strip().lower()
    if "black" in g and "10" in g:
        return (10.5, g)
    if "pristine" in g and "10" in g:
        return (10.3, g)
    m = re.search(r"(\d+(?:\.\d+)?)", g)
    num = float(m.group(1)) if m else 0.0
    return (num, g)


def compute_grade_metrics(cards_list: list) -> dict:
    counts = {}
    graded_total = 0
    gem_10_count = 0

    for c in cards_list:
        g = (c.get("actual_grade") or "").strip()
        if not is_valid_grade(g):
            continue
        if g.lower() == "pristine 10":
            g = "Pristine 10"
        graded_total += 1
        if is_gem_grade(g):
            gem_10_count += 1
        counts[g] = counts.get(g, 0) + 1

    gem_rate = round((gem_10_count / graded_total) * 100, 1) if graded_total > 0 else 0.0
    breakdown = []
    for g, cnt in sorted(counts.items(), key=lambda kv: grade_sort_key(kv[0]), reverse=True):
        breakdown.append({
            "grade": g,
            "count": cnt,
            "pct": round((cnt / graded_total) * 100, 1) if graded_total > 0 else 0.0,
            "is_gem": is_gem_grade(g),
        })

    return {
        "graded_with_grade_count": graded_total,
        "gem_10_count": gem_10_count,
        "gem_rate": gem_rate,
        "grade_breakdown": breakdown,
    }


def _cleanup_stale_pw_locks(pw_profile_dir: Path) -> None:
    """Remove stale Chromium Singleton* lock files when no other sync holds _PW_PROFILE_LOCK."""
    for fname in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        fp = pw_profile_dir / fname
        try:
            if fp.exists() or fp.is_symlink():
                fp.unlink()
        except Exception:
            pass


def fetch_html_with_playwright(url: str, visible: bool = True, max_wait_s: int = 45, window_bounds: Optional[tuple] = None, wait_for_login: bool = False) -> tuple:
    """
    Uses a local Edge/Chrome browser via Playwright with a persistent
    local profile (data/pw_profile) so Cloudflare verification cookies are saved.
    """
    pw_profile_path = (DATA_DIR / "pw_profile").resolve()
    pw_profile_path.mkdir(parents=True, exist_ok=True)
    pw_profile = str(pw_profile_path)
    pop_w, pop_h, pop_x, pop_y = 960, 760, None, None
    if window_bounds and all(v is not None for v in window_bounds):
        wx, wy, ww, wh = [int(v) for v in window_bounds]
        pop_w = min(980, max(680, ww - 80))
        pop_h = min(760, max(560, wh - 90))
        pop_x = wx + max(20, (ww - pop_w) // 2)
        pop_y = wy + max(20, (wh - pop_h) // 2)

    helper_code = """
import json, sys, time
from playwright.sync_api import sync_playwright

url = sys.argv[1]
profile_dir = sys.argv[2]
visible = sys.argv[3] == "1"
max_wait_s = int(sys.argv[4])
wait_for_login = sys.argv[5] == "1"
pop_w, pop_h = int(sys.argv[6]), int(sys.argv[7])
pop_x, pop_y = sys.argv[8], sys.argv[9]

res = {"url": url, "html": "", "highres_urls": [], "error": ""}
args = ["--disable-blink-features=AutomationControlled"]
if visible:
    args.append(f"--window-size={pop_w},{pop_h}")
    if pop_x != "none" and pop_y != "none":
        args.append(f"--window-position={pop_x},{pop_y}")
else:
    args.append("--headless=new")

with sync_playwright() as p:
    ctx = None
    for ch in ("msedge", "chrome", None):
        try:
            kw = {"headless": (not visible), "args": args}
            if ch:
                kw["channel"] = ch
            ctx = p.chromium.launch_persistent_context(profile_dir, **kw)
            break
        except Exception:
            pass
    if not ctx:
        res["error"] = "Playwright browser unavailable."
        print(json.dumps(res))
        sys.exit(0)
    try:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")
        page.goto(url, wait_until="domcontentloaded", timeout=25000)
        if "tcgplayer.com/search" in url.lower():
            try:
                page.wait_for_selector("a[href*='/product/']", timeout=min(9000, max_wait_s * 1000))
            except Exception:
                pass
        deadline = time.time() + max(5, max_wait_s)
        while time.time() < deadline:
            cu = (page.url or "").lower()
            tt = (page.title() or "").lower()
            bt = ""
            try:
                bt = page.inner_text("body")[:400].lower()
            except Exception:
                pass
            needs_challenge = ("just a moment" in tt or "verify you are human" in bt)
            needs_login = wait_for_login and any(k in cu for k in ("/login", "/signin", "/auth"))
            if not needs_challenge and not needs_login:
                try:
                    page.wait_for_load_state("networkidle", timeout=4000)
                except Exception:
                    pass
                page.wait_for_timeout(1200)
                break
            time.sleep(0.8)
        res["url"] = page.url or url
        res["html"] = page.content() or ""
    except Exception as exc:
        res["error"] = str(exc)
    finally:
        try:
            ctx.close()
        except Exception:
            pass
print(json.dumps(res))
"""
    with _PW_PROFILE_LOCK:
        _cleanup_stale_pw_locks(pw_profile_path)
        try:
            proc = subprocess.run(
                [
                    sys.executable, "-c", helper_code,
                    url, pw_profile,
                    "1" if visible else "0",
                    str(max_wait_s),
                    "1" if wait_for_login else "0",
                    str(pop_w), str(pop_h),
                    str(pop_x) if pop_x is not None else "none",
                    str(pop_y) if pop_y is not None else "none",
                ],
                capture_output=True, text=True, timeout=max(35, max_wait_s + 20),
            )
            lines_out = [ln for ln in (proc.stdout or "").strip().splitlines() if ln.strip()]
            if not lines_out:
                return url, "", []
            data = json.loads(lines_out[-1])
            return data.get("url", url), data.get("html", ""), data.get("highres_urls", [])
        except Exception:
            return url, "", []


def upgrade_cert_image_candidates(img_url: str) -> list:
    from urllib.parse import urlparse, parse_qs, unquote
    u = (img_url or "").strip()
    if not u:
        return []
    out = []

    # 0. Unwrap Next.js /_next/image?url=...&w=384&q=75 proxy URLs (used by CGC)
    base_targets = []
    try:
        parsed_u = urlparse(u)
        qs = parse_qs(parsed_u.query)
        if "url" in qs and qs["url"]:
            inner = unquote(qs["url"][0]).strip()
            if inner.startswith("http"):
                # Strip TN_ thumbnail prefix (e.g. TN_CAR6260059-022_OBV.jpg -> CAR6260059-022_OBV.jpg)
                no_tn = re.sub(r"/(?:TN_|tn_)", "/", inner)
                if no_tn != inner:
                    base_targets.append(no_tn)
                base_targets.append(inner)
    except Exception:
        pass

    no_tn_u = re.sub(r"/(?:TN_|tn_)", "/", u)
    if no_tn_u != u:
        base_targets.append(no_tn_u)
    base_targets.append(u)

    for tgt in base_targets:
        if tgt not in out:
            out.append(tgt)

    # 1. Strip common CDN resize query params like ?width=300 or &w=400 on direct URLs
    no_q = re.sub(r"([?&])(?:w|width|h|height|size|quality|q)=\d+&?", r"\1", base_targets[0], flags=re.I).rstrip("?&")
    if no_q not in out and "/_next/image" not in no_q:
        out.insert(0, no_q)
    # 2. Replace /small/, /medium/, /thumb/, /thumbnails/ with /large/ or /original/
    for folder in ("/large/", "/original/", "/full/"):
        u_dir = re.sub(r"/(?:small|med|medium|thumb|thumbs|thumbnail|thumbnails)/", folder, no_q, flags=re.I)
        if u_dir not in out:
            out.append(u_dir)
    # 3. Replace filename suffixes like _small, _med, _thumb, -thumb, _300
    u_suf = re.sub(r"([_-])(?:small|sm|med|medium|thumb|thumbnail)(?=\.[a-z]+(?:$|\?))", "", no_q, flags=re.I)
    if u_suf not in out:
        out.append(u_suf)
    u_suf_lg = re.sub(r"([_-])(?:small|sm|med|medium|thumb|thumbnail)(?=\.[a-z]+(?:$|\?))", r"\1large", no_q, flags=re.I)
    if u_suf_lg not in out:
        out.append(u_suf_lg)
    if no_q not in out:
        out.append(no_q)
    if u not in out:
        out.append(u)
    return out


def upgrade_cert_image_url(img_url: str) -> str:
    cands = upgrade_cert_image_candidates(img_url)
    return cands[0] if cands else (img_url or "").strip()


def download_image_to_certs(img_url: str, cert_number: str, side: str) -> str:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0.0.0 Safari/537.36"
        )
    }
    resp = None
    best_bytes = 0
    for cand_url in upgrade_cert_image_candidates(img_url):
        try:
            r_cand = requests.get(cand_url, headers=headers, timeout=12)
            if r_cand.status_code == 200 and len(r_cand.content) > best_bytes:
                try:
                    with Image.open(io.BytesIO(r_cand.content)) as im_chk:
                        w, h = im_chk.size
                    if w >= 120 and h >= 120:
                        resp = r_cand
                        best_bytes = len(r_cand.content)
                        break
                except Exception:
                    pass
        except Exception:
            continue
    if resp is None:
        resp = requests.get(img_url, headers=headers, timeout=12)
        resp.raise_for_status()
    ctype = resp.headers.get("Content-Type", "").lower()
    ext = ".jpg"
    if "png" in ctype or img_url.lower().endswith(".png"):
        ext = ".png"
    elif "webp" in ctype or img_url.lower().endswith(".webp"):
        ext = ".webp"
    safe_cert = re.sub(r"[^a-zA-Z0-9_-]", "", cert_number)[:32] or "cert"
    filename = f"{safe_cert}_{side}_{uuid.uuid4().hex[:8]}{ext}"
    if side == "back":
        try:
            with Image.open(io.BytesIO(resp.content)) as im:
                w, h = im.size
                if w > h * 1.15:
                    raise ValueError(f"Rejected landscape non-slab image ({w}x{h}) for cert back")
        except ValueError:
            raise
        except Exception:
            pass
    dest = CERT_UPLOADS_DIR / filename
    dest.write_bytes(resp.content)
    return f"certs/{filename}"


SET_ABBREVIATIONS = {
    "por": "Perfect Order",
    "cz": "Crown Zenith",
    "crz": "Crown Zenith",
    "svi": "Scarlet & Violet",
    "pal": "Paldea Evolved",
    "obf": "Obsidian Flames",
    "mew": "Pokemon 151",
    "par": "Paradox Rift",
    "paf": "Paldean Fates",
    "tef": "Temporal Forces",
    "twm": "Twilight Masquerade",
    "sfa": "Shrouded Fable",
    "scr": "Stellar Crown",
    "ssp": "Surging Sparks",
    "pre": "Prismatic Evolutions",
    "jtg": "Journey Together",
    "dri": "Destined Rivals",
    "sit": "Silver Tempest",
    "st": "Silver Tempest",
    "lor": "Lost Origin",
    "asr": "Astral Radiance",
    "brs": "Brilliant Stars",
    "fst": "Fusion Strike",
    "evs": "Evolving Skies",
    "cre": "Chilling Reign",
    "bst": "Battle Styles",
    "swsh": "Sword & Shield",
    "mep": "Mega Evolution Promo",
}


def expand_set_name(raw_set: str, card_name_hint: str = "") -> str:
    s = (raw_set or "").strip()
    if s.lower() in SET_ABBREVIATIONS:
        return SET_ABBREVIATIONS[s.lower()]
    for src in (s, card_name_hint or ""):
        for tok in re.findall(r"\b([A-Za-z]{2,5})\b", src):
            if tok.lower() in SET_ABBREVIATIONS:
                if not s or s.lower() == tok.lower():
                    return SET_ABBREVIATIONS[tok.lower()]
    return s


def parse_cert_details_from_html(html: str, company: str, base_url: str, cert_clean: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text("\n", strip=True)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    # 1. Extract images
    candidates = []
    for meta in soup.find_all("meta", attrs={"property": re.compile(r"og:image", re.I)}):
        content = (meta.get("content") or "").strip()
        if content:
            candidates.append(("og", urljoin(base_url, content)))

    def _in_related_section(tag) -> bool:
        for parent in tag.parents:
            p_attr = " ".join([
                parent.get("id") or "",
                " ".join(parent.get("class") or []),
                parent.get("aria-label") or "",
                parent.get("data-testid") or "",
            ]).lower()
            if any(k in p_attr for k in ("similar", "related", "recommend", "also-like", "suggested", "more-from", "other-lot")):
                return True
        return False

    for img in soup.find_all("img"):
        if _in_related_section(img):
            continue
        parent_a = img.find_parent("a", href=True)
        parent_href = (parent_a.get("href") or "").strip() if parent_a else ""
        if parent_href and not re.search(r"\.(?:jpg|jpeg|png|webp)(?:\?|$)", parent_href, re.I):
            parent_href = ""
        src = (
            parent_href
            or img.get("data-zoom-image")
            or img.get("data-highres")
            or img.get("data-full")
            or img.get("data-large")
            or img.get("data-lg-src")
            or img.get("data-original")
            or img.get("data-image")
            or img.get("src")
            or img.get("data-src")
            or ""
        ).strip()
        srcset = (img.get("srcset") or "").strip()
        if srcset:
            best_ss_url = ""
            best_ss_w = -1
            for part in srcset.split(","):
                toks = part.strip().split()
                if toks:
                    w_val = 0
                    if len(toks) >= 2 and toks[1].endswith("w") and toks[1][:-1].isdigit():
                        w_val = int(toks[1][:-1])
                    if w_val >= best_ss_w:
                        best_ss_w = w_val
                        best_ss_url = toks[0]
            if best_ss_url:
                src = best_ss_url
        if not src or src.startswith("data:"):
            continue
        full_src = urljoin(base_url, src)
        alt = (img.get("alt") or "").lower()
        cls = " ".join(img.get("class") or []).lower()
        combined = f"{full_src.lower()} {alt} {cls}"
        if any(bad in combined for bad in ["logo", "icon", "favicon", "avatar", "banner", "spinner", "placeholder", "mobile_v1", "foundation", "promo", "hero", "social", "marketing", "wp-content"]):
            continue
        candidates.append((combined, full_src))

    next_script = soup.find("script", id="__NEXT_DATA__")
    if next_script and next_script.string:
        raw_json = next_script.string
        for m in re.findall(r'https?://[^"\'\s<>]+\.(?:jpg|jpeg|png|webp)(?:\?[^"\'\s<>]*)?', raw_json, re.I):
            low = m.lower()
            if any(bad in low for bad in ["logo", "icon", "favicon", "avatar", "ctfassets", "mobile_v1", "foundation", "banner", "promo", "hero", "marketing"]):
                continue
            candidates.append((low, m))

    for m in re.findall(r'https?://[^"\'\s<>]+(?:cloudfront|amazonaws|psacard|cgc|beckett)[^"\'\s<>]*\.(?:jpg|jpeg|png|webp)', html, re.I):
        low = m.lower()
        if any(bad in low for bad in ["logo", "icon", "favicon", "avatar", "banner", "mobile_v1", "foundation", "promo", "hero", "marketing"]):
            continue
        candidates.append((low, m))

    front_img_url = ""
    back_img_url = ""
    for meta_str, url in candidates:
        low = f"{meta_str} {url.lower()}"
        if not front_img_url and ("front" in low or "obverse" in low or "_obv" in low or "_f" in low or cert_clean.lower() in url.lower()):
            front_img_url = url
        elif not back_img_url and ("back" in low or "reverse" in low or "_rev" in low or "_b" in low):
            back_img_url = url
    slab_urls = []
    for meta_str, url in candidates:
        if url not in slab_urls and (meta_str == "og" or any(k in url.lower() for k in ["cert", "slab", "cloudfront", "amazonaws", "images"])):
            slab_urls.append(url)
    if not front_img_url and slab_urls:
        front_img_url = slab_urls[0]
    is_marketplace = any(d in (base_url or "").lower() for d in ("fanaticscollect", "ebay.", "goldin.", "ha.com", "pwcc"))
    def _norm_img_key(u: str) -> str:
        return (u or "").split("?")[0].rstrip("/").lower()

    if back_img_url and front_img_url and _norm_img_key(back_img_url) == _norm_img_key(front_img_url):
        back_img_url = ""

    if not back_img_url and len(slab_urls) >= 2:
        front_host = front_img_url.split("/")[2] if front_img_url.startswith("http") else ""
        front_dir = front_img_url.rsplit("/", 1)[0] if "/" in front_img_url else ""
        front_key = _norm_img_key(front_img_url)
        og_urls = {u for m, u in candidates if m == "og"}
        for u in slab_urls:
            if u == front_img_url or (front_key and _norm_img_key(u) == front_key):
                continue
            u_low = u.lower()
            if any(b in u_low for b in ["foundation", "banner", "promo", "og-", "marketing", "default", "share"]):
                continue
            u_host = u.split("/")[2] if u.startswith("http") else ""
            if front_host and u_host and u_host != front_host and cert_clean.lower() not in u_low:
                continue
            if is_marketplace:
                u_dir = u.rsplit("/", 1)[0] if "/" in u else ""
                has_back_hint = any(k in u_low for k in ("back", "reverse", "_b.", "-b.", "/b.", "_2.", "-2."))
                if u in og_urls and not has_back_hint:
                    continue
                same_item_dir = bool(front_dir and u_dir == front_dir and not front_dir.endswith("/slabs"))
                if not has_back_hint and not same_item_dir:
                    continue
            back_img_url = u
            break

    # 2. Extract official label-value pairs (Year, Brand/Set, Card Number, Subject/Card Name, Grade)
    kv = {}
    for tbl in soup.find_all("table"):
        rows = tbl.find_all("tr")
        for r_idx, tr in enumerate(rows):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
            low_cells = [c.lower().rstrip(":") for c in cells]
            if len(cells) >= 3 and any(k in low_cells for k in ("centering", "corners", "edges", "surface")):
                if r_idx + 1 < len(rows):
                    next_cells = [c.get_text(" ", strip=True) for c in rows[r_idx + 1].find_all(["th", "td"])]
                    for hk, hv in zip(low_cells, next_cells):
                        if hk and hv:
                            kv[hk] = hv
            elif len(cells) >= 2:
                kv[low_cells[0]] = cells[1].strip()
    for tr in soup.find_all("tr"):
        if tr.find_parent("table"):
            continue
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
        if len(cells) >= 2:
            kv[cells[0].lower().rstrip(":")] = cells[1].strip()

    for dl in soup.find_all("dl"):
        dts = dl.find_all("dt")
        dds = dl.find_all("dd")
        for dt, dd in zip(dts, dds):
            k = dt.get_text(" ", strip=True).lower().rstrip(":")
            v = dd.get_text(" ", strip=True)
            if k and v and k not in kv:
                kv[k] = v

    for key_pat, kv_key in [
        (r'"Year"\s*:\s*"([^"]+)"', "year"),
        (r'"Brand"\s*:\s*"([^"]+)"', "brand"),
        (r'"SetName"\s*:\s*"([^"]+)"', "set"),
        (r'"Subject"\s*:\s*"([^"]+)"', "subject"),
        (r'"CardNumber"\s*:\s*"([^"]+)"', "card number"),
        (r'"GradeDescription"\s*:\s*"([^"]+)"', "grade"),
    ]:
        if kv_key not in kv:
            mj = re.search(key_pat, html, re.I)
            if mj and mj.group(1).strip():
                kv[kv_key] = mj.group(1).strip()

    for idx, ln in enumerate(lines[:-1]):
        low_ln = ln.lower().rstrip(":")
        if low_ln in ("year", "brand", "set", "series", "subject", "player", "card", "card name", "card number", "card #", "grade", "variety/pedigree", "category", "corners", "corner", "corners grade", "corner grade", "edges", "edge", "edges grade", "edge grade", "centering", "center", "centering grade", "center grade", "surface", "surface grade"):
            if low_ln not in kv and len(lines[idx + 1]) < 120:
                kv[low_ln] = lines[idx + 1]

    official_year = kv.get("year", "")
    official_set = kv.get("brand") or kv.get("set") or kv.get("series") or ""
    official_name = kv.get("subject") or kv.get("card name") or kv.get("player") or kv.get("card") or ""
    official_number = kv.get("card number") or kv.get("card #") or ""
    official_grade = kv.get("grade") or ""

    if not official_grade:
        grade_match = re.search(
            r"(?:Grade|PSA|CGC|BGS)\s*[:#]?\s*(Pristine\s*10|Gem\s*Mint\s*10|10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)",
            text,
            re.I,
        )
        if grade_match:
            official_grade = grade_match.group(1).strip()

    # Clean numeric grade if PSA says "GEM MT 10" -> "10" or keep "Pristine 10" / "Black Label 10"
    if official_grade:
        if "pristine" in official_grade.lower() and "10" in official_grade:
            official_grade = "Pristine 10"
        elif "black" in official_grade.lower() and "10" in official_grade:
            official_grade = "Black Label 10"
        else:
            m_g = re.search(r"(10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)\b", official_grade)
            if m_g:
                official_grade = m_g.group(1)
    if official_grade == "10" and re.search(r"\bpristine\b", text[:4000], re.I):
        official_grade = "Pristine 10"
    if official_grade == "10" and (company or "").upper() in ("BECKETT", "BGS") and re.search(r"\bblack\s*label\b", text[:4000], re.I):
        official_grade = "Black Label 10"

    def _clean_sub(val: str) -> str:
        m_s = re.search(r"(10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)\b", str(val or ""))
        return m_s.group(1) if m_s else ""

    sub_corners = _clean_sub(kv.get("corners", "") or kv.get("corner", "") or kv.get("corners grade", "") or kv.get("corner grade", ""))
    sub_edges = _clean_sub(kv.get("edges", "") or kv.get("edge", "") or kv.get("edges grade", "") or kv.get("edge grade", ""))
    sub_center = _clean_sub(kv.get("centering", "") or kv.get("center", "") or kv.get("centering grade", "") or kv.get("center grade", ""))
    sub_surface = _clean_sub(kv.get("surface", "") or kv.get("surface grade", ""))

    _NUM_PAT = r"(10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)\b"
    def _find_sub(label_pat: str, json_key: str) -> str:
        for pat in (
            rf'(?:{label_pat}|"{json_key}")\s*(?:Grade)?\s*[:=\"]?\s*{_NUM_PAT}',
            rf'{_NUM_PAT}\s*(?:{label_pat})(?:\s*Grade)?',
        ):
            m = re.search(pat, text if '"' not in pat else html, re.I)
            if m:
                return m.group(1)
        return ""

    if not sub_corners:
        sub_corners = _find_sub(r"Corners?", "CornersGrade")
    if not sub_edges:
        sub_edges = _find_sub(r"Edges?", "EdgesGrade")
    if not sub_center:
        sub_center = _find_sub(r"Center(?:ing)?", "CenteringGrade")
    if not sub_surface:
        sub_surface = _find_sub(r"Surface", "SurfaceGrade")

    sub_parts = []
    if sub_corners:
        sub_parts.append(f"C:{sub_corners}")
    if sub_edges:
        sub_parts.append(f"E:{sub_edges}")
    if sub_center:
        sub_parts.append(f"Ct:{sub_center}")
    if sub_surface:
        sub_parts.append(f"S:{sub_surface}")
    detected_subgrades = " ".join(sub_parts)

    return {
        "front_img_url": front_img_url,
        "back_img_url": back_img_url,
        "official_name": official_name,
        "official_year": official_year,
        "official_set": expand_set_name(official_set, official_name),
        "official_number": official_number,
        "detected_grade": official_grade,
        "detected_subgrades": detected_subgrades,
        "pop_report": _extract_pop_report_from_html(html, text),
    }


def fetch_cert_scans_from_web(company: str, cert_number: str, window_bounds: Optional[tuple] = None, headless_only: bool = False) -> dict:
    cert_clean = extract_cert_number(cert_number)
    if not cert_clean:
        return {
            "success": False,
            "message": "Please enter a cert number first.",
            "lookup_url": "",
            "front_image": "",
            "back_image": "",
        }

    urls_to_try = [build_cert_url(company, cert_clean)]
    if company == "CGC":
        urls_to_try.append(f"https://www.cgccards.com/certlookup/{cert_clean}")

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }

    parsed = {}
    error_reason = ""
    primary_url = urls_to_try[0]
    needs_browser = False

    for url in urls_to_try:
        try:
            resp = requests.get(url, headers=headers, timeout=10, allow_redirects=True)
            if resp.status_code in (403, 429):
                needs_browser = True
                continue
            if resp.status_code >= 400:
                error_reason = f"{company} returned HTTP {resp.status_code} for cert {cert_clean}."
                continue

            info = parse_cert_details_from_html(resp.text, company, resp.url, cert_clean)
            if info["front_img_url"] or info["official_name"]:
                parsed = info
                primary_url = resp.url
                break
            else:
                needs_browser = True
        except requests.RequestException as exc:
            error_reason = f"Network error reaching {company}: {exc}"

    # CGC shows low-res thumbnails until clicked: capture clicked high-res images if available
    if company == "CGC" and (not parsed.get("front_img_url") or not parsed.get("back_img_url")):
        cgc_url, cgc_html, hi_urls = fetch_cgc_highres_with_playwright(primary_url)
        if cgc_html:
            info = parse_cert_details_from_html(cgc_html, company, cgc_url, cert_clean)
            if info.get("official_name") or info.get("front_img_url"):
                parsed = info
                primary_url = cgc_url
        if hi_urls:
            # Prefer largest / clicked high-res URLs
            parsed["front_img_url"] = hi_urls[0]
            if len(hi_urls) >= 2:
                parsed["back_img_url"] = hi_urls[1]

    # Visible browser Playwright fallback for Cloudflare-protected PSA / Beckett / CGC pages
    if not parsed.get("front_img_url") and needs_browser:
        if company == "Beckett" and not headless_only:
            pw_url, pw_html, pw_err = fetch_html_with_playwright(primary_url, visible=True, max_wait_s=60, window_bounds=window_bounds)
        else:
            pw_url, pw_html, pw_err = fetch_html_with_playwright(primary_url, visible=False, max_wait_s=10, window_bounds=window_bounds)
            if (not pw_html or "just a moment" in pw_html.lower() or "verify you are human" in pw_html.lower()) and not headless_only:
                pw_url, pw_html, pw_err = fetch_html_with_playwright(primary_url, visible=True, max_wait_s=50, window_bounds=window_bounds)
        if pw_html and "just a moment" not in pw_html.lower():
            info = parse_cert_details_from_html(pw_html, company, pw_url, cert_clean)
            if info["front_img_url"] or info["official_name"] or info["detected_grade"]:
                parsed = info
                primary_url = pw_url
        elif pw_err:
            error_reason = pw_err

    saved_front = ""
    saved_back = ""
    if parsed.get("front_img_url"):
        try:
            saved_front = download_image_to_certs(parsed["front_img_url"], cert_clean, "front")
        except Exception:
            saved_front = parsed["front_img_url"]
    if parsed.get("back_img_url"):
        try:
            saved_back = download_image_to_certs(parsed["back_img_url"], cert_clean, "back")
        except Exception:
            saved_back = parsed["back_img_url"]

    has_any = bool(saved_front or saved_back or parsed.get("official_name") or parsed.get("detected_grade"))
    if has_any:
        return {
            "success": True,
            "message": f"Pulled cert data & scans from {company}!",
            "lookup_url": primary_url,
            "front_image": saved_front,
            "back_image": saved_back,
            "detected_grade": parsed.get("detected_grade", ""),
            "detected_subgrades": parsed.get("detected_subgrades", ""),
            "official_name": parsed.get("official_name", ""),
            "official_year": parsed.get("official_year", ""),
            "official_set": parsed.get("official_set", ""),
            "official_number": parsed.get("official_number", ""),
            "pop_report": parsed.get("pop_report", ""),
        }

    return {
        "success": False,
        "message": error_reason or (
            f"{company} required manual verification. Click 'Open Official Cert ↗', right-click the slab photo -> Copy Image, "
            "then click Cert Front/Back here and press Ctrl+V."
        ),
        "lookup_url": primary_url,
        "front_image": "",
        "back_image": "",
        "detected_grade": "",
        "detected_subgrades": "",
        "official_name": "",
        "official_year": "",
        "official_set": "",
        "official_number": "",
        "pop_report": "",
    }


def score_pricecharting_candidate(href: str, link_text: str, card_name: str, set_name: str, card_number: str) -> int:
    score = 0
    combined = f"{href} {link_text}".lower()
    if "/game/" not in href.lower():
        return -1000

    # Match card number strongly (e.g., 160 from 160/159)
    num_token = ""
    if card_number:
        num_token = card_number.split("/")[0].strip().lstrip("0").lower()
    else:
        m = re.search(r"\b(\d{1,4})\s*/\s*\d{1,4}\b", card_name or "")
        if m:
            num_token = m.group(1).lstrip("0").lower()

    if num_token and re.search(rf"(?<!\d)0*{re.escape(num_token)}(?!\d)", combined):
        score += 50

    # Match language preference
    is_jp = any(k in (card_name + " " + set_name).lower() for k in ("(jp)", "japanese", "jpn"))
    has_jp_in_url = "japanese" in combined
    if is_jp == has_jp_in_url:
        score += 20
    else:
        score -= 25

    # Match set words
    for word in re.findall(r"[a-z0-9]{3,}", (set_name or "").lower()):
        if word in ("pokemon", "card", "tcg", "the", "and"):
            continue
        if word in combined:
            score += 15

    # Match card name words
    clean_name = re.sub(r"\([^)]*\)", "", card_name or "").lower()
    for word in re.findall(r"[a-z]{3,}", clean_name):
        if word in combined:
            score += 12

    return score



def fetch_tcgplayer_raw_price(card_name: str, set_name: str, card_number: str, language: str = "") -> dict:
    """Fetch TCGplayer market price & full English Pokemon Cards-only candidate list."""
    orig_low = (card_name or "").lower()
    want_reverse = "reverse" in orig_low
    want_holo = "holo" in orig_low and not want_reverse
    want_master_ball = "master ball" in orig_low
    want_poke_ball = ("poke ball" in orig_low) or ("poké ball" in orig_low)

    clean_name = re.sub(r"\s*\([^)]*\)", "", card_name or "").strip()
    clean_name = re.sub(r"\s*#[A-Za-z0-9/\-]+", "", clean_name).strip()
    clean_name = re.sub(r"\b\d{1,4}/\d{1,4}\b", "", clean_name).strip()
    clean_name = re.sub(
        r"\b(master\s*ball|pok[eé]\s*ball|cosmos\s*(?:holo)?|stamped|reverse\s*holo(?:foil)?|holofoil|holo|1st\s*edition|first\s*edition|shadowless|full\s*art|alt\s*art|special\s*illustration\s*rare|illustration\s*rare)\b",
        "",
        clean_name,
        flags=re.I,
    )
    clean_name = re.sub(r"\s{2,}", " ", clean_name).strip(" -•")
    clean_num = re.sub(r"^#", "", (card_number or "").strip()).split("/")[0].lstrip("0") or ""
    if not clean_name:
        return {"success": False, "raw_price": None}

    # Search uses ONLY card_name and card_number (never set_name)
    _tcg_search_q = " ".join(p for p in [clean_name, clean_num] if p).strip()
    _tcg_search_u = (
        f"https://www.tcgplayer.com/search/pokemon/product"
        f"?Language=English&productLineName=pokemon&q={quote_plus(_tcg_search_q or clean_name)}"
        f"&view=grid&ProductTypeName=Cards&page=1"
    )
    collected_candidates = []
    seen_cand_urls = set()

    name_toks = [t for t in re.findall(r"[a-z0-9]+", clean_name.lower()) if len(t) >= 2]
    num_bare = clean_num.lstrip("0") if clean_num else ""
    bad_prod = ("booster", "box", "pack", "etb", "elite trainer", "sleeve", "deck", "playmat", "binder", "tin", "code card", "bundle")

    _lang_clean = (language or "").strip()
    _cache_key = ("tcg_raw", clean_name.lower(), clean_num.lower(), (set_name or "").strip().lower(), _lang_clean.lower(), want_reverse, want_holo, want_master_ball, want_poke_ball)
    _cached = _cache_get(_cache_key)
    if _cached is not None:
        return _cached

    # 1. Fast TCGplayer Search JSON API (English Pokemon Cards-only)
    try:
        api_headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Origin": "https://www.tcgplayer.com",
            "Referer": _tcg_search_u,
        }
        api_payload = {
            "algorithm": "sales_dismax",
            "from": 0,
            "size": 24,
            "filters": {
                "term": {
                    "productLineName": ["pokemon"],
                    "productTypeName": ["Cards"],
                    **({"language": ["English"]} if (not _lang_clean or _lang_clean.lower() == "english") else {}),
                },
                "range": {},
                "match": {},
            },
            "listingSearch": {
                "context": {"cart": {}},
                "filters": {
                    "term": {"sellerStatus": "Live", "channelId": 0},
                    "range": {"quantity": {"gte": 1}},
                    "exclude": {"channelExclusion": 0},
                },
            },
            "context": {"cart": {}, "shippingCountry": "US", "userProfile": {}},
            "settings": {"useFuzzySearch": True, "didYouMean": {}},
            "sort": {},
        }
        ar = _HTTP_SESSION.post(
            f"https://mp-search-api.tcgplayer.com/v1/search/request?q={quote_plus(_tcg_search_q or clean_name)}&isList=false",
            json=api_payload,
            headers=api_headers,
            timeout=5,
        )
        if ar.status_code == 200:
            adata = ar.json()
            res_blocks = adata.get("results") or []
            raw_items = (res_blocks[0].get("results") or []) if res_blocks and isinstance(res_blocks[0], dict) else []
            scored_api = []
            for item in raw_items:
                pid = item.get("productId")
                if not pid:
                    continue
                pname = (item.get("productName") or "").strip()
                pset = (item.get("setName") or "").strip()
                pset = re.sub(r"^(?:ME|SV|SWSH|SM|XY|BW)\s*:\s*", "", pset, flags=re.I).strip()
                custom = item.get("customAttributes") or {}
                pnum = str(custom.get("number") or "").strip()
                if not pnum:
                    m_cn = re.search(r"\b(\d{1,4}/\d{1,4})\b", pname)
                    if m_cn:
                        pnum = m_cn.group(1)
                combo = f"{pname} {pset} {pnum}".lower()
                if any(bw in combo and bw not in clean_name.lower() for bw in bad_prod):
                    continue
                sc = 0
                for t in name_toks:
                    if t in combo:
                        sc += 15
                if clean_num and (clean_num.lower() in combo or (num_bare and re.search(rf"\b0*{re.escape(num_bare)}\b", combo))):
                    sc += 35
                if set_name:
                    for sw in re.findall(r"[a-z0-9]{3,}", set_name.lower()):
                        if sw not in ("pokemon", "card", "tcg", "the", "and") and sw in pset.lower():
                            sc += 20
                if want_master_ball and "master ball" in combo:
                    sc += 25
                elif want_poke_ball and ("poke ball" in combo or "poké ball" in combo):
                    sc += 25
                elif want_reverse and "reverse" in combo:
                    sc += 10
                scored_api.append((sc, item, pname, pset, pnum))
            scored_api.sort(key=lambda x: x[0], reverse=True)
            for _, item, pname, pset, pnum in scored_api[:16]:
                pid = int(item["productId"])
                du = f"https://www.tcgplayer.com/product/{pid}"
                if du in seen_cand_urls:
                    continue
                seen_cand_urls.add(du)
                mp = item.get("marketPrice")
                if mp is None:
                    mp = item.get("lowestPriceWithShipping") or item.get("lowestPrice")
                p_lang = str(custom.get("language") or item.get("language") or "").strip()
                if not p_lang:
                    low_combo = f"{pname} {pset}".lower()
                    for _lg in ("japanese", "chinese", "korean", "spanish", "french", "german", "italian", "portuguese"):
                        if _lg in low_combo:
                            p_lang = _lg.title()
                            break
                if not p_lang:
                    p_lang = "English"
                cand_price = round(float(mp), 2) if mp is not None else None
                collected_candidates.append({
                    "name": re.sub(r"\s*-\s*\d{1,4}/\d{1,4}.*$", "", pname).strip()[:120] or pname[:120],
                    "set_name": pset[:80],
                    "number": pnum,
                    "language": p_lang,
                    "raw_price": cand_price,
                    "source": "TCGplayer",
                    "source_url": du,
                    "image": f"https://tcgplayer-cdn.tcgplayer.com/product/{pid}_in_400x400.jpg",
                })
    except Exception:
        pass

    # 2. Fast parallel TCGdex supplement/fallback (much faster than Playwright)
    if len(collected_candidates) < 2:
        try:
            r = _HTTP_SESSION.get(
                "https://api.tcgdex.net/v2/en/cards",
                params={"name": clean_name},
                timeout=4,
            )
            if r.status_code == 200:
                candidates = r.json() if isinstance(r.json(), list) else []
                scored = []
                for c in candidates[:30]:
                    cid = c.get("id") or ""
                    local_id = str(c.get("localId") or "").lstrip("0")
                    sc = 0
                    if clean_num and local_id.lower() == clean_num.lower():
                        sc += 60
                    if (c.get("name") or "").lower() == clean_name.lower():
                        sc += 25
                    scored.append((sc, cid))
                scored.sort(reverse=True)
                max_tcgdex = 10 if not clean_num else 8
                cids = [cid for _, cid in scored[:max_tcgdex] if cid]

                def _fetch_tcgdex_detail(cid):
                    try:
                        dr = _HTTP_SESSION.get(f"https://api.tcgdex.net/v2/en/cards/{cid}", timeout=4)
                        return dr.json() if dr.status_code == 200 else None
                    except Exception:
                        return None

                if cids:
                    with ThreadPoolExecutor(max_workers=min(8, len(cids))) as pool:
                        details = list(pool.map(_fetch_tcgdex_detail, cids))
                    for data in details:
                        if not data:
                            continue
                        tcgp = ((data.get("pricing") or {}).get("tcgplayer") or {})
                        if not isinstance(tcgp, dict):
                            tcgp = {}
                        order = (
                            ["reverse-holofoil", "reverse", "holofoil", "normal"]
                            if want_reverse
                            else (["holofoil", "normal", "1st-edition-holofoil", "reverse-holofoil"] if want_holo else ["normal", "holofoil", "reverse-holofoil"])
                        )
                        chosen = None
                        for k in order:
                            v = tcgp.get(k)
                            if isinstance(v, dict) and (v.get("marketPrice") or v.get("midPrice") or v.get("lowPrice")):
                                chosen = v.get("marketPrice") or v.get("midPrice") or v.get("lowPrice")
                                break
                        if chosen is None:
                            for k, v in tcgp.items():
                                if isinstance(v, dict) and (v.get("marketPrice") or v.get("midPrice")):
                                    chosen = v.get("marketPrice") or v.get("midPrice")
                                    break
                        if chosen is not None:
                            prod_id = tcgp.get("productId")
                            if not prod_id:
                                for v in tcgp.values():
                                    if isinstance(v, dict) and v.get("productId"):
                                        prod_id = v.get("productId")
                                        break
                            tcg_direct_url = (
                                f"https://www.tcgplayer.com/product/{prod_id}"
                                if prod_id
                                else _tcg_search_u
                            )
                            _img_base = (data.get("image") or "").strip()
                            _cand_img = (
                                f"https://tcgplayer-cdn.tcgplayer.com/product/{prod_id}_in_400x400.jpg"
                                if prod_id
                                else (f"{_img_base}/low.webp" if _img_base else "")
                            )
                            cand_obj = {
                                "name": (data.get("name") or clean_name or "").strip(),
                                "set_name": ((data.get("set") or {}).get("name") or "").strip(),
                                "number": str(data.get("localId") or "").strip(),
                                "language": "English",
                                "raw_price": round(float(chosen), 2),
                                "source": "TCGplayer (TCGdex)",
                                "source_url": tcg_direct_url,
                                "image": _cand_img,
                            }
                            if tcg_direct_url not in seen_cand_urls:
                                seen_cand_urls.add(tcg_direct_url)
                                collected_candidates.append(cand_obj)
        except Exception:
            pass

    # 3. Last-resort fallback: Live TCGplayer Playwright search (only if API & TCGdex both found nothing)
    if not collected_candidates:
        try:
            final_u, html, _ = fetch_html_with_playwright(_tcg_search_u, visible=False, max_wait_s=7)
            if html:
                soup = BeautifulSoup(html, "html.parser")
                all_prods = soup.find_all("a", href=re.compile(r"^/product/\d+"))
                if all_prods:
                    scored_prods = []
                    for a_cand in all_prods[:30]:
                        card_box = a_cand.find_parent(["section", "article", "div", "li"]) or a_cand
                        ctext = card_box.get_text(" ", strip=True).lower()
                        chref = (a_cand.get("href") or "").lower()
                        combo = f"{ctext} {chref}"
                        sc = 0
                        for t in name_toks:
                            if t in combo:
                                sc += 15
                        if clean_num and (clean_num.lower() in combo or (num_bare and re.search(rf"\b0*{re.escape(num_bare)}\b", combo))):
                            sc += 35
                        for bw in bad_prod:
                            if bw in combo and bw not in clean_name.lower():
                                sc -= 40
                        scored_prods.append((sc, a_cand))
                    scored_prods.sort(key=lambda x: x[0], reverse=True)
                    for idx_c, (_, a_cand) in enumerate(scored_prods[:16]):
                        href = a_cand.get("href") or ""
                        if not href:
                            continue
                        du = urljoin("https://www.tcgplayer.com", href.split("?")[0])
                        if du in seen_cand_urls:
                            continue
                        seen_cand_urls.add(du)
                        _m_pid = re.search(r"/product/(\d+)", du)
                        _pimg = f"https://tcgplayer-cdn.tcgplayer.com/product/{_m_pid.group(1)}_in_400x400.jpg" if _m_pid else ""
                        card_box = a_cand.find_parent(["section", "article", "div", "li"]) or a_cand
                        c_txt = card_box.get_text(" ", strip=True)
                        m_cp = re.search(r"Market Price[:\s]*\$([\d,]+\.\d{2})", c_txt, re.I) or re.search(r"\$([\d,]+\.\d{2})", c_txt)
                        cand_price = round(float(m_cp.group(1).replace(",", "")), 2) if m_cp else None
                        t_el = card_box.select_one(".product-card__title, .search-result__title, h4, h3")
                        s_el = card_box.select_one(".product-card__set-name, .search-result__subtitle")
                        cand_title = (t_el.get_text(" ", strip=True) if t_el else "") or a_cand.get_text(" ", strip=True) or clean_name
                        cand_set = (s_el.get_text(" ", strip=True) if s_el else "")
                        cand_num = clean_num
                        m_cn = re.search(r"\b(\d{1,4}/\d{1,4})\b", cand_title + " " + c_txt)
                        if m_cn:
                            cand_num = m_cn.group(1)
                        if idx_c == 0 and cand_price is None:
                            pd_cand = fetch_tcgplayer_product_data(du)
                            if pd_cand.get("price") is not None:
                                cand_price = round(float(pd_cand["price"]), 2)
                            cand_title = pd_cand.get("name") or cand_title
                            cand_set = pd_cand.get("set_name") or cand_set
                            cand_num = pd_cand.get("card_number") or cand_num
                            if pd_cand.get("image_url"):
                                _pimg = pd_cand["image_url"]
                        collected_candidates.append({
                            "name": cand_title[:120],
                            "set_name": cand_set[:80],
                            "number": cand_num,
                            "language": "English",
                            "raw_price": cand_price,
                            "source": "TCGplayer",
                            "source_url": du,
                            "image": _pimg,
                        })
        except Exception:
            pass

    if collected_candidates:
        top = collected_candidates[0]
        _res_tcg = {
            "success": True,
            "raw_price": top["raw_price"],
            "source": top["source"],
            "source_url": top["source_url"],
            "search_url": _tcg_search_u,
            "matched_name": top["name"],
            "matched_set": top["set_name"],
            "matched_number": top["number"],
            "matched_language": top.get("language") or "English",
            "matched_image": top["image"],
            "candidates": collected_candidates,
        }
        _cache_set(_cache_key, _res_tcg)
        return _res_tcg
    return {"success": False, "raw_price": None, "search_url": _tcg_search_u, "candidates": []}


def fetch_ebay_sold_graded_value(card_name: str, set_name: str, card_number: str, grade: str, company: str) -> dict:
    """Fetch recent eBay Sold Listings for a graded slab and compute median sold price."""
    g_clean = (grade or "").strip()
    comp_clean = (company or "").strip()
    if not g_clean or not comp_clean:
        return {"success": False, "price": None}

    clean_name = re.sub(r"\s*\([^)]*\)", "", card_name or "").strip()
    clean_num = re.sub(r"^#", "", (card_number or "").strip()).split("/")[0].strip()
    q_parts = [clean_name]
    if clean_num:
        q_parts.append(clean_num)
    q_parts.append(comp_clean)
    q_parts.append(g_clean)
    query = " ".join(p for p in q_parts if p).strip()
    search_url = f"https://www.ebay.com/sch/i.html?_nkw={quote_plus(query)}&LH_Sold=1&LH_Complete=1&_sop=13"

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }
    try:
        html = ""
        r = _HTTP_SESSION.get(search_url, headers=headers, timeout=5)
        if r.status_code == 200:
            html = r.text
        if not html or ("s-item" not in html and "s-card" not in html):
            _, pw_html, _ = fetch_html_with_playwright(search_url, visible=False, max_wait_s=6)
            if pw_html:
                html = pw_html
        if not html:
            return {"success": False, "price": None}
        soup = BeautifulSoup(html, "html.parser")
        prices = []
        comp_low = comp_clean.lower()
        g_low = g_clean.lower()
        bad_words = ("lot ", "bundle", "digital", "code card", "proxy", "empty", "mystery", "repack")
        for li in soup.select("li.s-item, li.s-card"):
            title_el = li.select_one(".s-item__title, .s-card__title")
            price_el = li.select_one(".s-item__price, .s-card__price")
            if not title_el or not price_el:
                continue
            title_txt = title_el.get_text(" ", strip=True).lower()
            if not title_txt or "shop on ebay" in title_txt:
                continue
            if any(bw in title_txt for bw in bad_words):
                continue
            if comp_low not in title_txt and not (comp_low == "beckett" and "bgs" in title_txt):
                continue
            g_tokens = [t for t in g_low.split() if t]
            if not all(t in title_txt for t in g_tokens):
                continue
            p_txt = price_el.get_text(" ", strip=True)
            if "to" in p_txt.lower():
                continue
            m_p = re.search(r"\$([\d,]+(?:\.\d{2})?)", p_txt)
            if m_p:
                val = float(m_p.group(1).replace(",", ""))
                if 1.0 <= val <= 500000.0:
                    prices.append(val)
            if len(prices) >= 7:
                break
        if len(prices) >= 1:
            prices.sort()
            mid = len(prices) // 2
            med = prices[mid] if len(prices) % 2 == 1 else (prices[mid - 1] + prices[mid]) / 2.0
            return {
                "success": True,
                "price": round(med, 2),
                "comps_count": len(prices),
                "source": f"eBay Sold ({len(prices)} comps)",
                "source_url": search_url,
                "message": f"Pulled eBay Sold Median ({len(prices)} comps): ${med:,.2f}",
            }
    except Exception:
        pass
    return {"success": False, "price": None}

def fetch_graded_market_value(card_name: str, set_name: str, card_number: str, grade: str, company: str) -> dict:
    """
    Searches PriceCharting using official card name, set, and card number,
    scores search results to pick the exact card, and reads the exact
    Company + Grade row from PriceCharting's Full Price Guide table.
    """
    clean_name = re.sub(r"\([^)]*\)", "", card_name or "").strip()
    num_part = card_number.split("/")[0].strip() if card_number else ""
    expanded_set = expand_set_name(set_name, card_name)
    set_part = expanded_set.split("(")[0].strip() if expanded_set else ""
    query = " ".join(p for p in [clean_name, num_part, set_part] if p)
    search_url = f"https://www.pricecharting.com/search-products?q={quote_plus(query)}&type=prices"

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0.0.0 Safari/537.36"
        )
    }

    html = ""
    final_url = search_url
    try:
        r = _HTTP_SESSION.get(search_url, headers=headers, timeout=6, allow_redirects=True)
        if r.status_code == 200:
            html = r.text
            final_url = r.url
        elif r.status_code in (403, 429):
            final_url, html, _ = fetch_html_with_playwright(search_url, visible=False, max_wait_s=6)
    except requests.RequestException:
        pass

    if not html:
        return {
            "success": False,
            "price": None,
            "source_url": search_url,
            "message": "Could not reach PriceCharting right now.",
        }

    soup = BeautifulSoup(html, "html.parser")

    if "/search-products" in final_url:
        best_href = None
        best_score = -999
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if "/game/" not in href:
                continue
            sc = score_pricecharting_candidate(href, a.get_text(" ", strip=True), card_name, set_name, card_number)
            if sc > best_score:
                best_score = sc
                best_href = urljoin(final_url, href)
        if best_href:
            try:
                r2 = _HTTP_SESSION.get(best_href, headers=headers, timeout=6)
                if r2.status_code == 200:
                    soup = BeautifulSoup(r2.text, "html.parser")
                    final_url = r2.url
            except requests.RequestException:
                pass

    # Parse PriceCharting's exact Full Price Guide rows (e.g. "PSA 10", "CGC 10", "CGC 10 Pristine", "BGS 10", "Grade 9.5", "Grade 9", "Ungraded")
    exact_prices = {}
    for tr in soup.find_all("tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
        if len(cells) == 2:
            key = cells[0].strip().lower()
            m_price = re.search(r"^\s*\$([\d,]+(?:\.\d{2})?)", cells[1])
            if m_price:
                exact_prices[key] = float(m_price.group(1).replace(",", ""))

    g_low = (grade or "").strip().lower()
    comp_low = (company or "").strip().lower()

    # Build strict priority keys based on Grading Company + Grade
    priority_keys = []
    if "black" in g_low and "10" in g_low:
        priority_keys = ["bgs 10 black", "bgs 10", "psa 10"]
    elif "pristine" in g_low and "10" in g_low:
        if "cgc" in comp_low:
            priority_keys = ["cgc 10 pristine", "cgc 10", "psa 10"]
        else:
            priority_keys = ["bgs 10", "cgc 10 pristine", "psa 10"]
    elif "10" in g_low:
        if "cgc" in comp_low:
            priority_keys = ["cgc 10", "psa 10"]
        elif "beckett" in comp_low or "bgs" in comp_low:
            priority_keys = ["bgs 10", "psa 10"]
        elif "tag" in comp_low:
            priority_keys = ["tag 10", "psa 10", "cgc 10"]
        else:
            priority_keys = ["psa 10", "cgc 10", "bgs 10"]
    elif "9.5" in g_low:
        priority_keys = ["grade 9.5", "bgs 9.5", "cgc 9.5"]
    elif "9" in g_low:
        priority_keys = ["grade 9", "psa 9"]
    elif "8.5" in g_low or "8" in g_low:
        priority_keys = ["grade 8", "psa 8"]
    elif "7.5" in g_low or "7" in g_low:
        priority_keys = ["grade 7", "psa 7"]
    elif "6" in g_low:
        priority_keys = ["grade 6"]
    elif "5" in g_low:
        priority_keys = ["grade 5"]
    else:
        priority_keys = ["ungraded"]

    chosen_price = None
    matched_label = ""
    for pk in priority_keys:
        if pk in exact_prices:
            chosen_price = exact_prices[pk]
            matched_label = pk.upper()
            break

    pc_set = ""
    pc_num = ""
    title_tag = soup.find("title")
    if title_tag and "|" in title_tag.get_text():
        parts = [pt.strip() for pt in title_tag.get_text().split("|")]
        m_num = re.search(r"#([A-Za-z0-9/\-]+)", parts[0])
        if m_num:
            pc_num = m_num.group(1).strip()
        if len(parts) >= 2:
            pc_set = re.sub(r"^(?:Pokemon|Magic|One Piece|Lorcana|Dragon Ball|Yu-Gi-Oh!?)\s+", "", parts[1], flags=re.I).strip()

    raw_price = round(exact_prices["ungraded"], 2) if "ungraded" in exact_prices else None
    if chosen_price is not None:
        return {
            "success": True,
            "price": round(chosen_price, 2),
            "raw_price": raw_price,
            "matched_label": matched_label,
            "pricecharting_set": pc_set,
            "pricecharting_number": pc_num,
            "source_url": final_url,
            "message": f"Pulled PriceCharting ({matched_label}): ${chosen_price:,.2f}",
        }

    return {
        "success": False,
        "price": None,
        "raw_price": raw_price,
        "source_url": final_url,
        "message": "Could not match that exact grade on PriceCharting. Open the link or enter Market Value manually.",
    }


def resolve_card_status(
    requested_status: str,
    sold_price: Optional[float],
    cert_number: str,
    actual_grade: str,
    listing_url: str,
    explicit_save: bool = False,
) -> str:
    st = (requested_status or "In Grading").strip()
    if st == "Graded":
        st = "Unsold"
    if explicit_save:
        if st == "Sold":
            return "Sold" if sold_price is not None else "Unsold"
        if st in ("Not Submitted", "In Grading", "Unsold", "Hold", "Listed"):
            return st
    if sold_price is not None:
        return "Sold"
    if st == "Sold":
        return "Unsold"
    if st == "Not Submitted":
        return "Not Submitted"
    if st == "In Grading" and (listing_url.strip() or cert_number.strip() or is_valid_grade(actual_grade)):
        return "Unsold"
    return st


class SubmissionCreate(BaseModel):
    title: str
    company: str
    submission_number: str = ""
    submitted_date: str = ""
    grading_started_date: str = ""
    grading_finished_date: str = ""
    status: str = "In Grading"
    submit_channel: str = ""
    notes: str = ""


class SubmissionUpdate(BaseModel):
    title: Optional[str] = None
    company: Optional[str] = None
    submission_number: Optional[str] = None
    submitted_date: Optional[str] = None
    grading_started_date: Optional[str] = None
    grading_finished_date: Optional[str] = None
    status: Optional[str] = None
    submit_channel: Optional[str] = None
    notes: Optional[str] = None


class CertFetchRequest(BaseModel):
    cert_number: Optional[str] = None
    company: Optional[str] = None
    fanatics_url: Optional[str] = None
    win_x: Optional[int] = None
    win_y: Optional[int] = None
    win_w: Optional[int] = None
    win_h: Optional[int] = None
    background: bool = False


class OpenLocalPathRequest(BaseModel):
    path: str
    mode: str = "folder"


class ScanUrlUploadRequest(BaseModel):
    side: str = "cert_front"
    image_url: str


class ExtractLinkRequest(BaseModel):
    url: str
    company: str = ""


def parse_opt_float(val: Optional[str]) -> Optional[float]:
    if val is None or str(val).strip() == "":
        return None
    try:
        return float(val)
    except ValueError:
        return None


def parse_float(val: Optional[str], default: float = 0.0) -> float:
    res = parse_opt_float(val)
    return res if res is not None else default


@app.get("/api/stats")
def get_stats():
    conn = get_db()
    try:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT c.*, s.company AS submission_company, s.title AS submission_title, COALESCE(s.submit_channel, '') AS submit_channel
                FROM cards c
                JOIN submissions s ON s.id = c.submission_id
                """
            ).fetchall()
        ]
        sub_count = conn.execute("SELECT COUNT(*) FROM submissions WHERE COALESCE(submit_channel, '') != 'eBay'").fetchone()[0]

        grading_rows = [r for r in rows if (r.get("submit_channel") or "") != "eBay"]
        total_cards = len(grading_rows)
        completed_count = 0
        grading_count = 0
        not_submitted_count = 0
        sold_count = 0
        not_shipped_subs = conn.execute("SELECT COUNT(*) FROM submissions WHERE status = 'Not Shipped'").fetchone()[0]

        total_acq = 0.0
        total_grading = 0.0
        total_shipping = 0.0
        total_sold_revenue = 0.0
        sold_cards_cost = 0.0
        total_selling_fees = 0.0
        total_market_value_unsold = 0.0
        total_est_profit_unsold = 0.0
        unsold_with_mv_cost = 0.0
        total_card_values = 0.0

        top_card = None
        best_profit = None

        for r in rows:
            status = (r["status"] or "In Grading").strip()
            is_ebay_row = (r.get("submit_channel") or "") == "eBay"
            if not is_ebay_row:
                if status == "Not Submitted":
                    not_submitted_count += 1
                elif status == "In Grading":
                    grading_count += 1
                else:
                    completed_count += 1

            acq = float(r["acquisition_cost"] or 0.0)
            grd = float(r["grading_cost"] or 0.0)
            shp = float(r["shipping_cost"] or 0.0)
            fees = float(r["selling_fees"] or 0.0)

            total_acq += acq
            total_grading += grd
            total_shipping += shp

            if status != "Sold":
                held_val = r.get("market_value") if r.get("market_value") is not None else r.get("initial_graded_value")
                is_graded_card = bool((r.get("actual_grade") or "").strip()) or (status not in ("In Grading", "Not Submitted"))
                if is_graded_card and held_val is not None:
                    total_card_values += float(held_val)
                elif held_val is not None:
                    total_card_values += float(held_val)
                else:
                    total_card_values += acq
                if held_val is not None:
                    total_market_value_unsold += float(held_val)
                    total_est_profit_unsold += float(held_val) - (acq + grd + shp)
                    unsold_with_mv_cost += (acq + grd + shp)

                # Unsold held slab profit uses current market_value first (so edits reflect immediately), falling back to initial_graded_value
                init_val = r.get("market_value") if r.get("market_value") is not None else r.get("initial_graded_value")
                if is_graded_card and init_val is not None:
                    card_cost = acq + grd + shp
                    card_profit = float(init_val) - card_cost
                    if best_profit is None or card_profit > best_profit:
                        best_profit = card_profit
                        roi_pct = round((card_profit / card_cost) * 100, 1) if card_cost > 0 else 0.0
                        top_card = {
                            "id": r["id"],
                            "submission_id": r["submission_id"],
                            "card_name": r["card_name"],
                            "submission_company": r["submission_company"],
                            "submission_title": r["submission_title"],
                            "actual_grade": r["actual_grade"],
                            "cert_number": r["cert_number"],
                            "total_cost": round(card_cost, 2),
                            "sold_price": round(float(init_val), 2),
                            "profit": round(card_profit, 2),
                            "roi_pct": roi_pct,
                            "is_sold": False,
                            "image": r["cert_front_image"] or r["raw_front_image"] or "",
                            "has_cert_scan": bool(r["cert_front_image"]),
                        }

            if status == "Sold" and r["sold_price"] is not None:
                sold_count += 1
                sp = float(r["sold_price"])
                total_sold_revenue += sp
                total_selling_fees += fees
                card_cost = acq + grd + shp + fees
                sold_cards_cost += card_cost
                card_profit = sp - card_cost

                if best_profit is None or card_profit > best_profit:
                    best_profit = card_profit
                    roi_pct = round((card_profit / card_cost) * 100, 1) if card_cost > 0 else 0.0
                    top_card = {
                        "id": r["id"],
                        "submission_id": r["submission_id"],
                        "card_name": r["card_name"],
                        "submission_company": r["submission_company"],
                        "submission_title": r["submission_title"],
                        "actual_grade": r["actual_grade"],
                        "cert_number": r["cert_number"],
                        "total_cost": round(card_cost, 2),
                        "sold_price": round(sp, 2),
                        "profit": round(card_profit, 2),
                        "roi_pct": roi_pct,
                        "is_sold": True,
                        "image": r["cert_front_image"] or r["raw_front_image"] or "",
                        "has_cert_scan": bool(r["cert_front_image"]),
                    }

        total_collective_cost = total_acq + total_grading + total_shipping
        realized_profit = total_sold_revenue - sold_cards_cost
        net_overall = total_sold_revenue - total_collective_cost - total_selling_fees
        realized_roi_pct = round((realized_profit / sold_cards_cost) * 100, 1) if sold_cards_cost > 0 else 0.0
        unsold_est_roi_pct = round((total_est_profit_unsold / unsold_with_mv_cost) * 100, 1) if unsold_with_mv_cost > 0 else 0.0
        portfolio_value = (total_sold_revenue - total_selling_fees) + total_market_value_unsold
        overall_roi_pct = round(((portfolio_value - total_collective_cost) / total_collective_cost) * 100, 1) if total_collective_cost > 0 else 0.0
        gem_metrics = compute_grade_metrics(grading_rows)

        return {
            "total_submissions": sub_count,
            "total_cards": total_cards,
            "completed_grading": completed_count,
            "still_grading": grading_count,
            "not_submitted_cards": not_submitted_count,
            "not_shipped_subs": not_shipped_subs,
            "sold_cards": sold_count,
            "unsold_est_roi_pct": unsold_est_roi_pct,
            "total_acquisition_cost": round(total_acq, 2),
            "total_grading_cost": round(total_grading, 2),
            "total_shipping_cost": round(total_shipping, 2),
            "total_collective_cost": round(total_collective_cost, 2),
            "total_sold_revenue": round(total_sold_revenue, 2),
            "total_market_value_unsold": round(total_market_value_unsold, 2),
            "total_card_values": round(total_card_values, 2),
            "total_est_profit_unsold": round(total_est_profit_unsold, 2),
            "realized_roi_pct": realized_roi_pct,
            "overall_roi_pct": overall_roi_pct,
            "realized_profit": round(realized_profit, 2),
            "net_overall": round(net_overall, 2),
            "top_profitable_card": top_card,
            **gem_metrics,
        }
    finally:
        conn.close()


def _import_submission_bundle_bytes(raw_zip: bytes, source_name: str, conn) -> dict | None:
    import zipfile as _zf
    with _zf.ZipFile(io.BytesIO(raw_zip)) as zf:
        if "submission.json" not in zf.namelist():
            return None
        meta = json.loads(zf.read("submission.json").decode("utf-8"))
        return _insert_bundle_meta(meta, source_name, conn, zf=zf, folder_path=None)


def _import_submission_bundle_folder(folder: Path, conn) -> dict | None:
    sub_json = folder / "submission.json"
    if not sub_json.exists():
        return None
    meta = json.loads(sub_json.read_text("utf-8"))
    return _insert_bundle_meta(meta, folder.name, conn, zf=None, folder_path=folder)


def _insert_bundle_meta(meta: dict, source_name: str, conn, zf=None, folder_path: Path | None = None) -> dict | None:
    sub_obj = meta.get("submission") or {}
    cards_arr = meta.get("cards") or []
    bundle_uid = (meta.get("bundle_uid") or "").strip()
    if not bundle_uid:
        bundle_uid = f"{sub_obj.get('title','')}_{sub_obj.get('submitted_date','')}_{len(cards_arr)}"
    already = conn.execute("SELECT submission_id FROM imported_bundles WHERE bundle_uid = ?", (bundle_uid,)).fetchone()
    if already:
        return None

    ts = now_iso()
    cur = conn.execute(
        """
        INSERT INTO submissions (title, company, submission_number, submitted_date, grading_started_date, grading_finished_date, status, submit_channel, notes, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            sub_obj.get("title") or source_name or "Imported Submission",
            sub_obj.get("company") or "PSA",
            sub_obj.get("submission_number") or "",
            sub_obj.get("submitted_date") or datetime.now().strftime("%Y-%m-%d"),
            sub_obj.get("grading_started_date") or "",
            sub_obj.get("grading_finished_date") or "",
            sub_obj.get("status") or "In Grading",
            sub_obj.get("submit_channel") or "",
            sub_obj.get("notes") or f"Imported from bundle ({source_name})",
            ts,
            ts,
        ),
    )
    new_sub_id = cur.lastrowid

    def _copy_img(rel_path: str) -> str:
        rel = (rel_path or "").strip()
        if not rel or rel.startswith("http"):
            return rel
        src_rel = f"uploads/{rel}"
        img_bytes = None
        if zf is not None and src_rel in zf.namelist():
            img_bytes = zf.read(src_rel)
        elif folder_path is not None and (folder_path / src_rel).exists():
            img_bytes = (folder_path / src_rel).read_bytes()
        if img_bytes is None:
            return ""
        dest = UPLOADS_DIR / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            stem = dest.stem
            ext = dest.suffix
            new_name = f"{stem}_{uuid.uuid4().hex[:6]}{ext}"
            dest = dest.parent / new_name
            rel = str(Path(rel).parent / new_name).replace("\\", "/")
        dest.write_bytes(img_bytes)
        return rel

    for c in cards_arr:
        conn.execute(
            """
            INSERT INTO cards (
                submission_id, card_name, card_year, set_name, card_number,
                fanatics_url, acquisition_cost, grading_cost, shipping_cost,
                pred_overall, pred_corners, pred_edges, pred_centering, pred_surface,
                raw_front_image, raw_back_image, cert_number, cert_lookup_url,
                cert_front_image, cert_back_image, actual_grade, status,
                sold_price, selling_fees, sold_date, initial_graded_value,
                market_value, market_value_source, pricecharting_url,
                psa_images_zip_url, curated_date, notes, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_sub_id,
                c.get("card_name") or "Card",
                c.get("card_year") or "",
                c.get("set_name") or "",
                c.get("card_number") or "",
                c.get("fanatics_url") or "",
                float(c.get("acquisition_cost") or 0),
                float(c.get("grading_cost") or 0),
                float(c.get("shipping_cost") or 0),
                c.get("pred_overall"),
                c.get("pred_corners"),
                c.get("pred_edges"),
                c.get("pred_centering"),
                c.get("pred_surface"),
                _copy_img(c.get("raw_front_image") or ""),
                _copy_img(c.get("raw_back_image") or ""),
                c.get("cert_number") or "",
                c.get("cert_lookup_url") or "",
                _copy_img(c.get("cert_front_image") or ""),
                _copy_img(c.get("cert_back_image") or ""),
                c.get("actual_grade") or "",
                c.get("status") or "In Grading",
                c.get("sold_price"),
                float(c.get("selling_fees") or 0),
                c.get("sold_date") or "",
                c.get("initial_graded_value"),
                c.get("market_value"),
                c.get("market_value_source") or "",
                c.get("pricecharting_url") or "",
                c.get("psa_images_zip_url") or "",
                c.get("curated_date") or "",
                c.get("notes") or "",
                ts,
                ts,
            ),
        )

    conn.execute(
        "INSERT OR IGNORE INTO imported_bundles (bundle_uid, source_name, submission_id, imported_at) VALUES (?, ?, ?, ?)",
        (bundle_uid, source_name, new_sub_id, ts),
    )
    conn.commit()
    return {"submission_id": new_sub_id, "title": sub_obj.get("title") or source_name, "cards_count": len(cards_arr)}


def sync_shared_submissions_folder(conn) -> list[dict]:
    SHARED_SUBS_DIR.mkdir(parents=True, exist_ok=True)
    imported = []
    for entry in sorted(SHARED_SUBS_DIR.iterdir()):
        try:
            if entry.is_file() and entry.suffix.lower() == ".zip":
                res = _import_submission_bundle_bytes(entry.read_bytes(), entry.name, conn)
                if res:
                    imported.append(res)
            elif entry.is_dir() and (entry / "submission.json").exists():
                res = _import_submission_bundle_folder(entry, conn)
                if res:
                    imported.append(res)
        except Exception:
            continue
    return imported


@app.get("/api/submissions/{sub_id}/export-bundle")
def export_submission_bundle(sub_id: int, save_to_shared: bool = False):
    import zipfile as _zf
    sub = get_submission(sub_id)
    cards = sub.get("cards", [])
    bundle_uid = f"sub_{sub_id}_{uuid.uuid4().hex[:10]}"
    meta = {
        "bundle_uid": bundle_uid,
        "exported_at": now_iso(),
        "submission": {
            "title": sub.get("title") or "",
            "company": sub.get("company") or "PSA",
            "submission_number": sub.get("submission_number") or "",
            "submitted_date": sub.get("submitted_date") or "",
            "grading_started_date": sub.get("grading_started_date") or "",
            "grading_finished_date": sub.get("grading_finished_date") or "",
            "status": sub.get("status") or "In Grading",
            "submit_channel": sub.get("submit_channel") or "",
            "notes": sub.get("notes") or "",
        },
        "cards": cards,
    }
    buf = io.BytesIO()
    with _zf.ZipFile(buf, "w", _zf.ZIP_DEFLATED) as zf:
        zf.writestr("submission.json", json.dumps(meta, indent=2))
        seen_files = set()
        for c in cards:
            for col in ("raw_front_image", "raw_back_image", "cert_front_image", "cert_back_image"):
                rel = (c.get(col) or "").strip()
                if rel and not rel.startswith("http") and rel not in seen_files:
                    fp = UPLOADS_DIR / rel
                    if fp.exists() and fp.is_file():
                        zf.write(fp, f"uploads/{rel}")
                        seen_files.add(rel)
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", sub.get("title") or f"sub_{sub_id}").strip("_") or f"sub_{sub_id}"
    filename = f"{slug}_sub.zip"
    zip_bytes = buf.getvalue()
    if save_to_shared:
        SHARED_SUBS_DIR.mkdir(parents=True, exist_ok=True)
        (SHARED_SUBS_DIR / filename).write_bytes(zip_bytes)
        conn = get_db()
        try:
            conn.execute(
                "INSERT OR IGNORE INTO imported_bundles (bundle_uid, source_name, submission_id, imported_at) VALUES (?, ?, ?, ?)",
                (bundle_uid, filename, sub_id, now_iso()),
            )
            conn.commit()
        finally:
            conn.close()
        return {"saved": True, "filename": filename, "path": str(SHARED_SUBS_DIR / filename)}
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )



@app.post("/api/submissions/sync-shared")
def sync_shared_folder_endpoint():
    SHARED_SUBS_DIR.mkdir(parents=True, exist_ok=True)
    conn = get_db()
    try:
        imported = sync_shared_submissions_folder(conn)
        non_bundle_files = []
        for entry in sorted(SHARED_SUBS_DIR.iterdir()):
            if entry.name.startswith(".") or entry.name == "imported":
                continue
            if entry.is_file() and not entry.name.lower().endswith(".zip"):
                non_bundle_files.append(entry.name)
        return {
            "imported_count": len(imported),
            "imported": imported,
            "non_bundle_files": non_bundle_files,
        }
    finally:
        conn.close()


@app.get("/api/shared-submissions")
def list_shared_submissions():
    SHARED_SUBS_DIR.mkdir(parents=True, exist_ok=True)
    items = []
    for entry in sorted(SHARED_SUBS_DIR.iterdir()):
        if entry.is_file() and entry.suffix.lower() == ".zip":
            items.append({"name": entry.name, "type": "zip"})
        elif entry.is_dir() and (entry / "submission.json").exists():
            items.append({"name": entry.name, "type": "folder"})
    return {"folder": str(SHARED_SUBS_DIR), "items": items}


@app.post("/api/submissions/import-bundle")
async def import_submission_bundle(files: list[UploadFile] = File(...)):
    SHARED_SUBS_DIR.mkdir(parents=True, exist_ok=True)
    conn = get_db()
    imported = []
    skipped = 0
    try:
        for f in files:
            raw = await f.read()
            fn = f.filename or f"sub_{uuid.uuid4().hex[:6]}.zip"
            dest = SHARED_SUBS_DIR / fn
            if not dest.exists():
                dest.write_bytes(raw)
            res = _import_submission_bundle_bytes(raw, fn, conn)
            if res:
                imported.append(res)
            else:
                skipped += 1
        return {
            "imported_count": len(imported),
            "skipped_count": skipped,
            "imported": imported,
            "message": f"Imported {len(imported)} submission(s)" + (f" ({skipped} already in database or invalid)." if skipped else "!"),
        }
    finally:
        conn.close()


@app.get("/api/submissions")
def list_submissions(sort: str = "newest", company: str = "ALL", status: str = "ALL"):
    conn = get_db()
    try:
        sync_shared_submissions_folder(conn)
        subs = conn.execute("SELECT * FROM submissions").fetchall()
        cards = conn.execute("SELECT * FROM cards").fetchall()

        cards_by_sub = {}
        for c in cards:
            cards_by_sub.setdefault(c["submission_id"], []).append(dict(c))

        result = []
        for s in subs:
            s_dict = dict(s)
            if company != "ALL" and s_dict["company"] != company:
                continue
            if status not in ("ALL", "has_unsold", "almost_closed") and s_dict["status"] != status:
                continue

            sub_cards = cards_by_sub.get(s_dict["id"], [])
            card_count = len(sub_cards)
            not_submitted = sum(1 for c in sub_cards if c["status"] == "Not Submitted")
            completed = sum(1 for c in sub_cards if c["status"] not in ("In Grading", "Not Submitted"))
            grading = sum(1 for c in sub_cards if c["status"] == "In Grading")
            sold = sum(1 for c in sub_cards if c["status"] == "Sold")
            remaining_to_sell = sum(1 for c in sub_cards if c["status"] != "Sold")
            remaining_value = round(sum(float(c.get("market_value") or c.get("raw_market_value") or 0) for c in sub_cards if c["status"] != "Sold"), 2)
            if status == "has_unsold" and remaining_to_sell == 0:
                continue
            if status == "almost_closed" and not (1 <= remaining_to_sell <= 5 and sold > 0):
                continue

            total_cost = sum(
                float(c["acquisition_cost"] or 0) + float(c["grading_cost"] or 0) + float(c["shipping_cost"] or 0)
                for c in sub_cards
            )
            total_sold = sum(
                float(c["sold_price"]) for c in sub_cards if c["status"] == "Sold" and c["sold_price"] is not None
            )
            sold_cost = sum(
                float(c["acquisition_cost"] or 0)
                + float(c["grading_cost"] or 0)
                + float(c["shipping_cost"] or 0)
                + float(c["selling_fees"] or 0)
                for c in sub_cards
                if c["status"] == "Sold" and c["sold_price"] is not None
            )
            realized_profit = total_sold - sold_cost
            gem_metrics = compute_grade_metrics(sub_cards)

            def _thumb_val_key(c_item: dict) -> float:
                for k in ("market_value", "sold_price", "initial_graded_value"):
                    if c_item.get(k) is not None:
                        try:
                            return float(c_item[k])
                        except (TypeError, ValueError):
                            pass
                return -1.0

            preview_images = []
            for c in sorted(sub_cards, key=_thumb_val_key, reverse=True):
                img = c.get("cert_front_image") or c.get("raw_front_image")
                if img:
                    preview_images.append(img)
                if len(preview_images) >= 35:
                    break

            s_dict.update(
                {
                    "card_count": card_count,
                    "completed_count": completed,
                    "grading_count": grading,
                    "not_submitted_count": not_submitted,
                    "sold_count": sold,
                    "remaining_to_sell": remaining_to_sell,
                    "remaining_value": remaining_value,
                    "total_cost": round(total_cost, 2),
                    "total_sold": round(total_sold, 2),
                    "realized_profit": round(realized_profit, 2),
                    "preview_images": preview_images,
                    "gem_rate": gem_metrics["gem_rate"],
                    "gem_10_count": gem_metrics["gem_10_count"],
                    "graded_with_grade_count": gem_metrics["graded_with_grade_count"],
                }
            )
            result.append(s_dict)

        if sort == "oldest":
            result.sort(key=lambda x: (x["submitted_date"] or "9999-99-99", x["id"]))
        elif sort == "company":
            result.sort(key=lambda x: (x["company"], x["submitted_date"] or "0000-00-00"))
        elif sort == "cost_desc":
            result.sort(key=lambda x: x["total_cost"], reverse=True)
        elif sort == "profit_desc":
            result.sort(key=lambda x: x["realized_profit"], reverse=True)
        elif sort == "cards_desc":
            result.sort(key=lambda x: x["card_count"], reverse=True)
        elif sort == "gem_desc":
            result.sort(key=lambda x: x["gem_rate"], reverse=True)
        else:
            result.sort(key=lambda x: (x["submitted_date"] or "0000-00-00", x["id"]), reverse=True)

        return result
    finally:
        conn.close()


@app.post("/api/submissions")
def create_submission(payload: SubmissionCreate):
    if payload.company not in ("PSA", "CGC", "Beckett", "TAG"):
        raise HTTPException(status_code=400, detail="Company must be PSA, CGC, or Beckett.")
    title = payload.title.strip() or f"{payload.company} Submission"
    ts = now_iso()
    conn = get_db()
    try:
        cur = conn.execute(
            """
            INSERT INTO submissions (title, company, submission_number, submitted_date, grading_started_date, grading_finished_date, status, submit_channel, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                title,
                payload.company,
                payload.submission_number.strip(),
                payload.submitted_date.strip() or datetime.now().strftime("%Y-%m-%d"),
                payload.grading_started_date.strip(),
                payload.grading_finished_date.strip(),
                payload.status.strip() or "In Grading",
                (payload.submit_channel or "").strip(),
                payload.notes.strip(),
                ts,
                ts,
            ),
        )
        conn.commit()
        sub_id = cur.lastrowid
        row = conn.execute("SELECT * FROM submissions WHERE id = ?", (sub_id,)).fetchone()
        return dict(row)
    finally:
        conn.close()


@app.get("/api/submissions/{sub_id}")
def get_submission(sub_id: int):
    conn = get_db()
    try:
        sub = conn.execute("SELECT * FROM submissions WHERE id = ?", (sub_id,)).fetchone()
        if not sub:
            raise HTTPException(status_code=404, detail="Submission not found.")
        cards = conn.execute(
            "SELECT * FROM cards WHERE submission_id = ? ORDER BY id ASC", (sub_id,)
        ).fetchall()

        sub_cards = [dict(c) for c in cards]
        market_val_total = 0.0
        est_profit_unsold_total = 0.0
        for c in sub_cards:
            cost = float(c["acquisition_cost"] or 0) + float(c["grading_cost"] or 0) + float(c["shipping_cost"] or 0)
            c["total_cost"] = round(cost, 2)
            if c["status"] != "Sold" and c.get("market_value") is not None:
                market_val_total += float(c["market_value"])
            if c["status"] == "Sold" and c["sold_price"] is not None:
                c["profit"] = round(float(c["sold_price"]) - cost - float(c["selling_fees"] or 0), 2)
                c["est_profit"] = None
            else:
                c["profit"] = None
                est_val = c.get("market_value") if c.get("market_value") is not None else c.get("initial_graded_value")
                if est_val is not None:
                    c["est_profit"] = round(float(est_val) - cost, 2)
                    est_profit_unsold_total += c["est_profit"]
                else:
                    c["est_profit"] = None

        sold_cost_sub = sum(
            (c["total_cost"] + float(c.get("selling_fees") or 0))
            for c in sub_cards if c["status"] == "Sold" and c.get("sold_price") is not None
        )
        sold_profit_sub = sum(float(c["profit"]) for c in sub_cards if c.get("profit") is not None)
        unsold_with_est_cost = sum(
            c["total_cost"] for c in sub_cards if c["status"] != "Sold" and c.get("est_profit") is not None
        )
        total_sub_cost = sum(c["total_cost"] for c in sub_cards)
        total_sub_sold_net = sum(
            (float(c["sold_price"]) - float(c.get("selling_fees") or 0))
            for c in sub_cards if c["status"] == "Sold" and c.get("sold_price") is not None
        )
        realized_roi_pct = round((sold_profit_sub / sold_cost_sub) * 100, 1) if sold_cost_sub > 0 else None
        est_roi_pct = round((est_profit_unsold_total / unsold_with_est_cost) * 100, 1) if unsold_with_est_cost > 0 else None
        overall_roi_pct = round(((total_sub_sold_net + market_val_total - total_sub_cost) / total_sub_cost) * 100, 1) if total_sub_cost > 0 else None

        s_dict = dict(sub)
        s_dict["cards"] = sub_cards
        s_dict["total_market_value_unsold"] = round(market_val_total, 2)
        s_dict["total_est_profit_unsold"] = round(est_profit_unsold_total, 2)
        s_dict["realized_roi_pct"] = realized_roi_pct
        s_dict["est_roi_pct"] = est_roi_pct
        s_dict["overall_roi_pct"] = overall_roi_pct
        s_dict.update(compute_grade_metrics(sub_cards))
        return s_dict
    finally:
        conn.close()


@app.put("/api/submissions/{sub_id}")
def update_submission(sub_id: int, payload: SubmissionUpdate):
    conn = get_db()
    try:
        existing = conn.execute("SELECT * FROM submissions WHERE id = ?", (sub_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Submission not found.")

        company = payload.company if payload.company is not None else existing["company"]
        if company not in ("PSA", "CGC", "Beckett", "TAG"):
            raise HTTPException(status_code=400, detail="Company must be PSA, CGC, or Beckett.")

        conn.execute(
            """
            UPDATE submissions
            SET title = ?, company = ?, submission_number = ?, submitted_date = ?, grading_started_date = ?, grading_finished_date = ?, status = ?, submit_channel = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                payload.title.strip() if payload.title is not None else existing["title"],
                company,
                payload.submission_number.strip() if payload.submission_number is not None else existing["submission_number"],
                payload.submitted_date.strip() if payload.submitted_date is not None else existing["submitted_date"],
                payload.grading_started_date.strip() if payload.grading_started_date is not None else (existing["grading_started_date"] if "grading_started_date" in existing.keys() else ""),
                payload.grading_finished_date.strip() if payload.grading_finished_date is not None else (existing["grading_finished_date"] if "grading_finished_date" in existing.keys() else ""),
                payload.status.strip() if payload.status is not None else existing["status"],
                payload.submit_channel.strip() if payload.submit_channel is not None else (existing["submit_channel"] if "submit_channel" in existing.keys() else ""),
                payload.notes.strip() if payload.notes is not None else existing["notes"],
                now_iso(),
                sub_id,
            ),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM submissions WHERE id = ?", (sub_id,)).fetchone()
        return dict(updated)
    finally:
        conn.close()


@app.delete("/api/submissions/{sub_id}")
def delete_submission(sub_id: int):
    conn = get_db()
    try:
        cards = conn.execute("SELECT raw_front_image, raw_back_image, cert_front_image, cert_back_image FROM cards WHERE submission_id = ?", (sub_id,)).fetchall()
        for c in cards:
            for col in ("raw_front_image", "raw_back_image", "cert_front_image", "cert_back_image"):
                delete_upload_if_local(c[col])
        conn.execute("DELETE FROM submissions WHERE id = ?", (sub_id,))
        conn.commit()
        cleanup_orphan_uploads()
        return {"deleted": True}
    finally:
        conn.close()


@app.post("/api/submissions/{sub_id}/cards")
def add_card_to_submission(
    sub_id: int,
    card_name: str = Form(""),
    card_year: str = Form(""),
    set_name: str = Form(""),
    card_number: str = Form(""),
    language: str = Form(""),
    acquisition_cost: str = Form("0"),
    grading_cost: str = Form("0"),
    shipping_cost: str = Form("0"),
    pred_corners: str = Form(""),
    pred_edges: str = Form(""),
    pred_centering: str = Form(""),
    pred_surface: str = Form(""),
    cert_number: str = Form(""),
    pop_report: str = Form(""),
    fanatics_url: str = Form(""),
    pred_overall: str = Form(""),
    notes: str = Form(""),
    quantity: int = Form(1),
    photo_target: str = Form("raw"),
    raw_front: Optional[UploadFile] = File(None),
    raw_back: Optional[UploadFile] = File(None),
):
    conn = get_db()
    try:
        sub = conn.execute("SELECT * FROM submissions WHERE id = ?", (sub_id,)).fetchone()
        if not sub:
            raise HTTPException(status_code=404, detail="Submission not found.")

        if (photo_target or "").strip().lower() == "slab":
            raw_front_path = ""
            raw_back_path = ""
            cert_front_path = save_upload_file(raw_front, CERT_UPLOADS_DIR)
            cert_back_path = save_upload_file(raw_back, CERT_UPLOADS_DIR)
        else:
            raw_front_path = save_upload_file(raw_front, RAW_UPLOADS_DIR)
            raw_back_path = save_upload_file(raw_back, RAW_UPLOADS_DIR)
            cert_front_path = ""
            cert_back_path = ""
        use_name = card_name.strip()
        use_year = card_year.strip()
        use_set = set_name.strip()
        use_num = clean_card_number(card_number)
        use_grade = ""
        cert_clean = extract_cert_number(cert_number)
        link_clean = fanatics_url.strip()

        if not use_name and not link_clean and not cert_clean:
            raise HTTPException(status_code=400, detail="Enter a Card Name, Graded Card Link, or Cert #.")

        if link_clean and (not use_name or not cert_clean):
            try:
                ext = extract_info_from_graded_url(link_clean, sub["company"])
                if not use_name and ext.get("card_name"):
                    use_name = ext["card_name"].strip()
                if not use_year and ext.get("card_year"):
                    use_year = ext["card_year"].strip()
                if not use_set and ext.get("set_name"):
                    use_set = ext["set_name"].strip()
                if not use_num and ext.get("card_number"):
                    use_num = clean_card_number(ext["card_number"])
                if not cert_clean and ext.get("cert_number"):
                    cert_clean = extract_cert_number(ext["cert_number"])
                if ext.get("actual_grade"):
                    use_grade = ext["actual_grade"].strip()
                if ext.get("front_img_url"):
                    cert_front_path = download_remote_image(ext["front_img_url"], CERT_UPLOADS_DIR)
                if ext.get("back_img_url"):
                    cert_back_path = download_remote_image(ext["back_img_url"], CERT_UPLOADS_DIR)
            except Exception:
                pass

        if cert_clean and (not card_name.strip() or not use_name):
            try:
                c_res = fetch_cert_scans_from_web(sub["company"], cert_clean)
                if not use_name and c_res.get("official_name"):
                    use_name = c_res["official_name"].strip()
                if not use_year and c_res.get("official_year"):
                    use_year = c_res["official_year"].strip()
                if not use_set and c_res.get("official_set"):
                    use_set = c_res["official_set"].strip()
                if not use_num and c_res.get("official_number"):
                    use_num = c_res["official_number"].strip()
                if not use_grade and c_res.get("detected_grade"):
                    use_grade = c_res["detected_grade"].strip()
                if not cert_front_path and c_res.get("front_image"):
                    cert_front_path = c_res["front_image"]
                if not cert_back_path and c_res.get("back_image"):
                    cert_back_path = c_res["back_image"]
            except Exception:
                pass

        if not use_name:
            use_name = f"{sub['company']} Cert #{cert_clean}" if cert_clean else "Graded Card"

        cert_url = build_cert_url(sub["company"], cert_clean) if cert_clean else ""
        default_st = "Not Submitted" if (sub["status"] or "") == "Not Shipped" else "In Grading"
        card_status = resolve_card_status(default_st, None, cert_clean, use_grade, link_clean)
        ts = now_iso()

        qty = max(1, min(200, int(quantity or 1)))
        first_card_id = None
        for idx in range(qty):
            rf = raw_front_path if idx == 0 else copy_local_upload(raw_front_path)
            rb = raw_back_path if idx == 0 else copy_local_upload(raw_back_path)
            cf = cert_front_path if idx == 0 else copy_local_upload(cert_front_path)
            cb = cert_back_path if idx == 0 else copy_local_upload(cert_back_path)
            cur = conn.execute(
                """
                INSERT INTO cards (
                    submission_id, card_name, card_year, set_name, card_number, language, language_locked,
                    acquisition_cost, grading_cost, shipping_cost,
                    pred_corners, pred_edges, pred_centering, pred_surface, pred_overall,
                    raw_front_image, raw_back_image,
                    cert_number, cert_front_image, cert_back_image, cert_lookup_url,
                    actual_grade, status, fanatics_url, pop_report, notes,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sub_id,
                    use_name,
                    use_year,
                    use_set,
                    use_num,
                    language.strip(),
                    1 if language.strip() else 0,
                    parse_float(acquisition_cost, 0.0),
                    parse_float(grading_cost, 0.0),
                    parse_float(shipping_cost, 0.0),
                    parse_opt_float(pred_corners),
                    parse_opt_float(pred_edges),
                    parse_opt_float(pred_centering),
                    parse_opt_float(pred_surface),
                    pred_overall.strip(),
                    rf,
                    rb,
                    cert_clean,
                    cf,
                    cb,
                    cert_url,
                    use_grade,
                    card_status,
                    link_clean,
                    pop_report.strip(),
                    notes.strip(),
                    ts,
                    ts,
                ),
            )
            if first_card_id is None:
                first_card_id = cur.lastrowid
        conn.commit()
        row = conn.execute("SELECT * FROM cards WHERE id = ?", (first_card_id,)).fetchone()
        res = dict(row)
        res["added_count"] = qty
        return res
    finally:
        conn.close()


@app.get("/api/cards")
def list_all_cards(q: str = ""):
    conn = get_db()
    try:
        rows = conn.execute(
            """
            SELECT c.*, s.company AS submission_company, s.title AS submission_title, s.submitted_date AS submission_date
            FROM cards c
            JOIN submissions s ON s.id = c.submission_id
            ORDER BY c.id DESC
            """
        ).fetchall()
        out = []
        q_low = (q or "").strip().lower()
        for r in rows:
            c = dict(r)
            cost = float(c["acquisition_cost"] or 0) + float(c["grading_cost"] or 0) + float(c["shipping_cost"] or 0)
            c["total_cost"] = round(cost, 2)
            if c["status"] == "Sold" and c["sold_price"] is not None:
                c["profit"] = round(float(c["sold_price"]) - cost - float(c["selling_fees"] or 0), 2)
                c["est_profit"] = None
            else:
                c["profit"] = None
                est_val = c.get("market_value") if c.get("market_value") is not None else c.get("initial_graded_value")
                c["est_profit"] = round(float(est_val) - cost, 2) if est_val is not None else None
            if q_low:
                m_pop = re.fullmatch(r"pop\s*:?\s*(\d+)", q_low)
                if m_pop:
                    target_pop = int(m_pop.group(1))
                    card_pop = _parse_pop_number(c.get("pop_report") or "")
                    if card_pop != target_pop:
                        continue
                elif q_low == "pop":
                    if not (c.get("pop_report") or "").strip():
                        continue
                else:
                    hay = " ".join(str(c.get(k) or "") for k in (
                        "card_name", "set_name", "card_number", "card_year", "language", "actual_grade",
                        "cert_number", "pop_report", "status", "submission_title", "submission_company", "curated_date", "notes"
                    )).lower()
                    q_norm = q_low.lstrip("#").strip()
                    if q_low not in hay and (not q_norm or q_norm not in hay):
                        continue
            out.append(c)
        return out
    finally:
        conn.close()


@app.get("/api/cards/{card_id}")
def get_card(card_id: int):
    conn = get_db()
    try:
        card = conn.execute(
            """
            SELECT c.*, s.company AS submission_company, s.title AS submission_title
            FROM cards c
            JOIN submissions s ON s.id = c.submission_id
            WHERE c.id = ?
            """,
            (card_id,),
        ).fetchone()
        if not card:
            raise HTTPException(status_code=404, detail="Card not found.")
        c_dict = dict(card)
        cost = float(c_dict["acquisition_cost"] or 0) + float(c_dict["grading_cost"] or 0) + float(c_dict["shipping_cost"] or 0)
        c_dict["total_cost"] = round(cost, 2)
        if c_dict["status"] == "Sold" and c_dict["sold_price"] is not None:
            c_dict["profit"] = round(float(c_dict["sold_price"]) - cost - float(c_dict["selling_fees"] or 0), 2)
            c_dict["est_profit"] = None
        else:
            c_dict["profit"] = None
            est_val = c_dict.get("market_value") if c_dict.get("market_value") is not None else c_dict.get("initial_graded_value")
            c_dict["est_profit"] = round(float(est_val) - cost, 2) if est_val is not None else None
        return c_dict
    finally:
        conn.close()


@app.put("/api/cards/{card_id}")
def update_card(
    card_id: int,
    card_name: str = Form(...),
    card_year: str = Form(""),
    set_name: str = Form(""),
    card_number: str = Form(""),
    language: str = Form(""),
    acquisition_cost: str = Form("0"),
    grading_cost: str = Form("0"),
    shipping_cost: str = Form("0"),
    pred_corners: str = Form(""),
    pred_edges: str = Form(""),
    pred_centering: str = Form(""),
    pred_surface: str = Form(""),
    cert_number: str = Form(""),
    pop_report: str = Form(""),
    actual_grade: str = Form(""),
    actual_subgrades: str = Form(""),
    status: str = Form("In Grading"),
    fanatics_url: str = Form(""),
    sold_price: str = Form(""),
    selling_fees: str = Form("0"),
    sold_date: str = Form(""),
    sale_source: str = Form(""),
    initial_graded_value: str = Form(""),
    market_value: str = Form(""),
    raw_market_value: str = Form(""),
    pred_overall: str = Form(""),
    curated_date: str = Form(""),
    notes: str = Form(""),
    pricecharting_url: str = Form(""),
    cert_front_url_manual: str = Form(""),
    cert_back_url_manual: str = Form(""),
    raw_front: Optional[UploadFile] = File(None),
    raw_back: Optional[UploadFile] = File(None),
    cert_front: Optional[UploadFile] = File(None),
    cert_back: Optional[UploadFile] = File(None),
):
    conn = get_db()
    try:
        existing = conn.execute(
            """
            SELECT c.*, s.company AS submission_company
            FROM cards c JOIN submissions s ON s.id = c.submission_id
            WHERE c.id = ?
            """,
            (card_id,),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Card not found.")

        raw_front_path = existing["raw_front_image"]
        if raw_front and raw_front.filename:
            delete_upload_if_local(raw_front_path)
            raw_front_path = save_upload_file(raw_front, RAW_UPLOADS_DIR)

        raw_back_path = existing["raw_back_image"]
        if raw_back and raw_back.filename:
            delete_upload_if_local(raw_back_path)
            raw_back_path = save_upload_file(raw_back, RAW_UPLOADS_DIR)

        cert_front_path = existing["cert_front_image"]
        if cert_front and cert_front.filename:
            delete_upload_if_local(cert_front_path)
            cert_front_path = save_upload_file(cert_front, CERT_UPLOADS_DIR)
        elif cert_front_url_manual.strip():
            cert_front_path = cert_front_url_manual.strip()

        cert_back_path = existing["cert_back_image"]
        if cert_back and cert_back.filename:
            delete_upload_if_local(cert_back_path)
            cert_back_path = save_upload_file(cert_back, CERT_UPLOADS_DIR)
        elif cert_back_url_manual.strip():
            cert_back_path = cert_back_url_manual.strip()

        cert_num_clean = extract_cert_number(cert_number)
        cert_changed = bool(cert_num_clean) and cert_num_clean != (existing["cert_number"] or "").strip()
        cert_url = build_cert_url(existing["submission_company"], cert_number) if cert_num_clean else ""
        parsed_sold = parse_opt_float(sold_price)
        parsed_init_val = parse_opt_float(initial_graded_value)
        parsed_mkt = parse_opt_float(market_value) if cert_num_clean else None
        parsed_raw_mkt = parse_opt_float(raw_market_value)
        mkt_source = existing["market_value_source"]
        mkt_updated = existing["market_value_updated_at"]

        use_name = card_name.strip()
        use_year = card_year.strip()
        use_set = set_name.strip()
        use_num = clean_card_number(card_number)
        use_grade = actual_grade.strip()

        # Only auto-pull market value (no browser popup) when cert_number is newly updated and market_value is empty
        if cert_changed and parsed_mkt is None:
            val_res = fetch_graded_market_value(use_name, use_set, use_num, use_grade, existing["submission_company"])
            if val_res.get("success") and val_res.get("price") is not None:
                parsed_mkt = val_res["price"]
                if parsed_raw_mkt is None and val_res.get("raw_price") is not None:
                    parsed_raw_mkt = val_res["raw_price"]
                mkt_source = "PriceCharting"
                mkt_updated = now_iso()

        final_status = resolve_card_status(status, parsed_sold, cert_num_clean, use_grade, fanatics_url, explicit_save=True)
        if final_status != "Sold" and status.strip() != "Sold":
            parsed_sold = None

        _new_lang = language.strip()
        _old_lang = (existing["language"] if "language" in existing.keys() else "") or ""
        _old_locked = bool(existing["language_locked"]) if "language_locked" in existing.keys() else False
        if _new_lang == "":
            _new_lang_locked = 0
        elif _new_lang != _old_lang or _old_locked:
            _new_lang_locked = 1
        else:
            _new_lang_locked = 0

        conn.execute(
            """
            UPDATE cards
            SET card_name = ?, card_year = ?, set_name = ?, card_number = ?, language = ?, language_locked = ?,
                acquisition_cost = ?, grading_cost = ?, shipping_cost = ?,
                pred_corners = ?, pred_edges = ?, pred_centering = ?, pred_surface = ?, pred_overall = ?,
                raw_front_image = ?, raw_back_image = ?,
                cert_number = ?, cert_front_image = ?, cert_back_image = ?, cert_lookup_url = ?,
                actual_grade = ?, actual_subgrades = ?, status = ?,
                fanatics_url = ?, sold_price = ?, selling_fees = ?, sold_date = ?, sale_source = ?,
                initial_graded_value = ?, market_value = ?, raw_market_value = ?, market_value_source = ?, market_value_updated_at = ?,
                pricecharting_url = ?, curated_date = ?, pop_report = ?, notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                use_name,
                use_year,
                use_set,
                use_num,
                _new_lang,
                _new_lang_locked,
                parse_float(acquisition_cost, 0.0),
                parse_float(grading_cost, 0.0),
                parse_float(shipping_cost, 0.0),
                parse_opt_float(pred_corners),
                parse_opt_float(pred_edges),
                parse_opt_float(pred_centering),
                parse_opt_float(pred_surface),
                pred_overall.strip(),
                raw_front_path,
                raw_back_path,
                cert_num_clean,
                cert_front_path,
                cert_back_path,
                cert_url,
                use_grade,
                actual_subgrades.strip(),
                final_status,
                fanatics_url.strip(),
                parsed_sold,
                parse_float(selling_fees, 0.0),
                sold_date.strip(),
                sale_source.strip(),
                parsed_init_val,
                parsed_mkt,
                parsed_raw_mkt,
                mkt_source,
                mkt_updated,
                pricecharting_url.strip(),
                curated_date.strip(),
                pop_report.strip(),
                notes.strip(),
                now_iso(),
                card_id,
            ),
        )
        conn.commit()
        return get_card(card_id)
    finally:
        conn.close()


class PullFromLinkRequest(BaseModel):
    url: str
    win_x: Optional[int] = None
    win_y: Optional[int] = None
    win_w: Optional[int] = None
    win_h: Optional[int] = None
    force_replace: bool = False


@app.post("/api/open-browser-session")
def open_browser_session(req: PullFromLinkRequest):
    url = (req.url or "").strip() or "https://www.fanaticscollect.com/"
    pw_profile = str((DATA_DIR / "pw_profile").resolve())
    pop_w, pop_h, pop_x, pop_y = 1000, 780, None, None
    if req.win_w and req.win_h:
        wx, wy, ww, wh = int(req.win_x or 0), int(req.win_y or 0), int(req.win_w), int(req.win_h)
        pop_w = min(1020, max(700, ww - 60))
        pop_h = min(800, max(580, wh - 80))
        pop_x = wx + max(20, (ww - pop_w) // 2)
        pop_y = wy + max(20, (wh - pop_h) // 2)
    extra_args = ["--disable-blink-features=AutomationControlled", f"--window-size={pop_w},{pop_h}"]
    if pop_x is not None and pop_y is not None:
        extra_args.append(f"--window-position={pop_x},{pop_y}")
    helper = f"""
import time
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    ctx = None
    for ch in ("msedge", "chrome", None):
        try:
            kw = {{"headless": False, "args": {json.dumps(extra_args)}, "viewport": {{"width": {pop_w - 24}, "height": {pop_h - 90}}}}}
            if ch: kw["channel"] = ch
            ctx = p.chromium.launch_persistent_context({json.dumps(pw_profile)}, **kw)
            break
        except Exception:
            pass
    if ctx:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto({json.dumps(url)}, wait_until="domcontentloaded", timeout=25000)
        while len(ctx.pages) > 0:
            try:
                if ctx.pages[0].is_closed():
                    break
            except Exception:
                break
            time.sleep(0.5)
        try:
            ctx.close()
        except Exception:
            pass
"""
    try:
        subprocess.Popen([sys.executable, "-c", helper])
        return {"opened": True, "message": "Opened local Vault browser! Sign into Fanatics Collect, then close that window when finished."}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not open browser session: {exc}")


def download_psa_zip_scans(zip_url: str, cert_number: str) -> tuple[str, str]:
    u = (zip_url or "").strip()
    if not u or not (u.startswith("http://") or u.startswith("https://")):
        return "", ""
    import zipfile as _zf
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0.0.0 Safari/537.36"
        )
    }
    resp = requests.get(u, headers=headers, timeout=15)
    resp.raise_for_status()
    img_entries: list[tuple[str, bytes]] = []
    with _zf.ZipFile(io.BytesIO(resp.content)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            fn = info.filename
            if "__MACOSX" in fn or Path(fn).name.startswith("."):
                continue
            ext = Path(fn).suffix.lower()
            if ext in (".jpg", ".jpeg", ".png", ".webp"):
                img_entries.append((fn, zf.read(info)))
    if not img_entries:
        return "", ""

    front_bytes = None
    front_ext = ".jpg"
    back_bytes = None
    back_ext = ".jpg"

    if len(img_entries) == 1:
        front_bytes = img_entries[0][1]
        front_ext = Path(img_entries[0][0]).suffix.lower() or ".jpg"
    else:
        # Check explicit front/back filenames first
        front_cands = [e for e in img_entries if any(k in e[0].lower() for k in ("front", "_f.", "-f.", "obverse"))]
        back_cands = [e for e in img_entries if any(k in e[0].lower() for k in ("back", "_b.", "-b.", "reverse", "rear"))]
        if front_cands and back_cands:
            front_bytes = front_cands[0][1]
            front_ext = Path(front_cands[0][0]).suffix.lower() or ".jpg"
            back_bytes = back_cands[0][1]
            back_ext = Path(back_cands[0][0]).suffix.lower() or ".jpg"
        else:
            # Sort by name so _01 / _1 is usually front, _02 / _2 is back, or score back
            img_entries.sort(key=lambda x: x[0].lower())
            s0 = score_pokemon_card_back(img_entries[0][1], img_entries[0][0])
            s1 = score_pokemon_card_back(img_entries[1][1], img_entries[1][0])
            if s0 > s1 + 8.0:
                back_bytes, front_bytes = img_entries[0][1], img_entries[1][1]
                back_ext = Path(img_entries[0][0]).suffix.lower() or ".jpg"
                front_ext = Path(img_entries[1][0]).suffix.lower() or ".jpg"
            else:
                front_bytes, back_bytes = img_entries[0][1], img_entries[1][1]
                front_ext = Path(img_entries[0][0]).suffix.lower() or ".jpg"
                back_ext = Path(img_entries[1][0]).suffix.lower() or ".jpg"

    safe_cert = re.sub(r"[^a-zA-Z0-9_-]", "", cert_number or "cert")[:32] or "cert"
    saved_front = ""
    saved_back = ""
    if front_bytes:
        fn_f = f"{safe_cert}_front_{uuid.uuid4().hex[:8]}{front_ext}"
        (CERT_UPLOADS_DIR / fn_f).write_bytes(front_bytes)
        saved_front = f"certs/{fn_f}"
    if back_bytes:
        fn_b = f"{safe_cert}_back_{uuid.uuid4().hex[:8]}{back_ext}"
        (CERT_UPLOADS_DIR / fn_b).write_bytes(back_bytes)
        saved_back = f"certs/{fn_b}"
    return saved_front, saved_back


def _ocr_cert_number_from_image(rel_path: str) -> str:
    if not rel_path or rel_path.startswith("http"):
        return ""
    target = UPLOADS_DIR / rel_path
    if not target.exists() or not target.is_file():
        return ""
    try:
        with Image.open(target) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            w, h = im.size
            top_crop = im.crop((0, 0, w, max(60, int(h * 0.34))))
            txt = ""
            if TESSERACT_AVAILABLE and pytesseract:
                txt = pytesseract.image_to_string(top_crop, config="--psm 6") or ""
                if not re.search(r"\b\d{7,12}\b", txt):
                    txt += " " + (pytesseract.image_to_string(im, config="--psm 6") or "")
            m = re.search(r"(?:Cert\s*#?\s*:?\s*|#\s*)?(\d{7,12})\b", txt, re.I)
            return m.group(1) if m else ""
    except Exception:
        return ""


@app.post("/api/cards/{card_id}/fetch-cert")
def fetch_card_cert(card_id: int, payload: CertFetchRequest):
    conn = get_db()
    try:
        card = conn.execute(
            """
            SELECT c.*, s.company AS submission_company
            FROM cards c JOIN submissions s ON s.id = c.submission_id
            WHERE c.id = ?
            """,
            (card_id,),
        ).fetchone()
        if not card:
            raise HTTPException(status_code=404, detail="Card not found.")

        raw_input_cert = (payload.cert_number if payload.cert_number is not None else card["cert_number"] or "").strip()
        if raw_input_cert.startswith("http://") or raw_input_cert.startswith("https://"):
            if not any(d in raw_input_cert.lower() for d in ("psacard.com", "cgc", "beckett.com", "taggrading.com")):
                return pull_card_from_link(
                    card_id,
                    PullFromLinkRequest(
                        url=raw_input_cert,
                        win_x=payload.win_x,
                        win_y=payload.win_y,
                        win_w=payload.win_w,
                        win_h=payload.win_h,
                    ),
                )
        cert_num = extract_cert_number(raw_input_cert)
        if not cert_num:
            for cand_img in (card["cert_front_image"], card["raw_front_image"]):
                if cand_img:
                    cert_num = _ocr_cert_number_from_image(cand_img)
                    if cert_num:
                        break
        cert_changed = bool(cert_num) and cert_num != (card["cert_number"] or "").strip()
        company = payload.company or card["submission_company"]

        # Fast-path: if card has a direct PSA CloudFront Images zip URL, download & extract directly (no Playwright)
        zip_url = (card["psa_images_zip_url"] or "").strip() if "psa_images_zip_url" in card.keys() else ""
        if zip_url and not cert_changed:
            try:
                zf_front, zf_back = download_psa_zip_scans(zip_url, cert_num)
                if zf_front or zf_back:
                    new_front = zf_front or card["cert_front_image"]
                    new_back = zf_back or card["cert_back_image"]
                    conn.execute(
                        "UPDATE cards SET cert_front_image = ?, cert_back_image = ?, updated_at = ? WHERE id = ?",
                        (new_front, new_back, now_iso(), card_id),
                    )
                    conn.commit()
                    return {
                        "success": True,
                        "message": "Pulled HQ slab scans from PSA order zip!",
                        "lookup_url": card["cert_lookup_url"] or build_cert_url(company, cert_num),
                        "front_image": new_front,
                        "back_image": new_back,
                        "card": get_card(card_id),
                    }
            except Exception:
                pass

        bounds = (payload.win_x, payload.win_y, payload.win_w, payload.win_h) if payload.win_w and payload.win_h else None
        res = fetch_cert_scans_from_web(company, cert_num, window_bounds=bounds, headless_only=bool(payload.background))

        new_front = res["front_image"] or card["cert_front_image"]
        new_back = res["back_image"] or card["cert_back_image"]
        new_name = res.get("official_name") or card["card_name"]
        new_year = res.get("official_year") or card["card_year"] or ""
        new_set = res.get("official_set") or card["set_name"] or ""
        new_num = res.get("official_number") or card["card_number"] or ""
        new_grade = res.get("detected_grade") or card["actual_grade"] or ""
        new_subgrades = res.get("detected_subgrades") or card["actual_subgrades"] or ""
        new_status = resolve_card_status(card["status"], card["sold_price"], cert_num, new_grade, card["fanatics_url"])
        link_to_check = (payload.fanatics_url or card["fanatics_url"] or "").strip()
        new_pop = res.get("pop_report") or (card["pop_report"] if "pop_report" in card.keys() else "") or ""
        if not new_pop and link_to_check:
            try:
                f_info = extract_info_from_graded_url(link_to_check, company)
                if f_info.get("pop_report"):
                    new_pop = f_info["pop_report"]
                elif "fanaticscollect.com" in link_to_check.lower() and not payload.background:
                    pw_url, pw_html, _ = fetch_html_with_playwright(link_to_check, visible=True, max_wait_s=60, window_bounds=bounds, wait_for_login=True)
                    if pw_html and "just a moment" not in pw_html.lower():
                        parsed_pw = parse_marketplace_html(pw_html, pw_url, company)
                        if parsed_pw.get("pop_report"):
                            new_pop = parsed_pw["pop_report"]
            except Exception:
                pass

        new_mkt = card["market_value"]
        new_mkt_src = card["market_value_source"]
        new_mkt_at = card["market_value_updated_at"]
        if cert_changed and new_mkt is None:
            val_res = fetch_graded_market_value(new_name, new_set, new_num, new_grade, company)
            if val_res.get("success") and val_res.get("price") is not None:
                new_mkt = val_res["price"]
                new_mkt_src = "PriceCharting"
                new_mkt_at = now_iso()

        conn.execute(
            """
            UPDATE cards
            SET card_name = ?, card_year = ?, set_name = ?, card_number = ?,
                cert_number = ?, cert_lookup_url = ?, cert_front_image = ?, cert_back_image = ?,
                actual_grade = ?, actual_subgrades = ?, status = ?, pop_report = ?, market_value = ?, market_value_source = ?,
                market_value_updated_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_name,
                new_year,
                new_set,
                new_num,
                cert_num,
                res["lookup_url"],
                new_front,
                new_back,
                new_grade,
                new_subgrades,
                new_status,
                new_pop,
                new_mkt,
                new_mkt_src,
                new_mkt_at,
                now_iso(),
                card_id,
            ),
        )
        conn.commit()
        res["card"] = get_card(card_id)
        return res
    finally:
        conn.close()


@app.post("/api/cards/{card_id}/upload-scan")
def upload_single_scan(
    card_id: int,
    side: str = Form("front"),
    file: UploadFile = File(...),
):
    conn = get_db()
    try:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if not card:
            raise HTTPException(status_code=404, detail="Card not found.")
        col_map = {
            "raw_front": ("raw_front_image", RAW_UPLOADS_DIR),
            "raw_back": ("raw_back_image", RAW_UPLOADS_DIR),
            "front": ("cert_front_image", CERT_UPLOADS_DIR),
            "cert_front": ("cert_front_image", CERT_UPLOADS_DIR),
            "back": ("cert_back_image", CERT_UPLOADS_DIR),
            "cert_back": ("cert_back_image", CERT_UPLOADS_DIR),
        }
        col, target_dir = col_map.get(side, ("cert_front_image", CERT_UPLOADS_DIR))
        delete_upload_if_local(card[col])
        saved = save_upload_file(file, target_dir)
        conn.execute(f"UPDATE cards SET {col} = ?, updated_at = ? WHERE id = ?", (saved, now_iso(), card_id))
        conn.commit()
        return {"card": get_card(card_id)}
    finally:
        conn.close()


@app.post("/api/cards/{card_id}/upload-scan-url")
def upload_scan_from_url(card_id: int, req: ScanUrlUploadRequest):
    img_url = (req.image_url or "").strip()
    if not img_url:
        raise HTTPException(status_code=400, detail="No image URL provided.")

    conn = get_db()
    try:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if not card:
            raise HTTPException(status_code=404, detail="Card not found.")

        col_map = {
            "raw_front": ("raw_front_image", RAW_UPLOADS_DIR),
            "raw_back": ("raw_back_image", RAW_UPLOADS_DIR),
            "front": ("cert_front_image", CERT_UPLOADS_DIR),
            "cert_front": ("cert_front_image", CERT_UPLOADS_DIR),
            "back": ("cert_back_image", CERT_UPLOADS_DIR),
            "cert_back": ("cert_back_image", CERT_UPLOADS_DIR),
        }
        col, target_dir = col_map.get(req.side, ("cert_front_image", CERT_UPLOADS_DIR))

        raw_bytes = None
        ext = ".jpg"
        if img_url.startswith("data:image/"):
            import base64
            header, b64 = img_url.split(",", 1)
            raw_bytes = base64.b64decode(b64)
            if "png" in header:
                ext = ".png"
            elif "webp" in header:
                ext = ".webp"
        elif img_url.startswith("http://") or img_url.startswith("https://"):
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/126.0.0.0 Safari/537.36"
                ),
                "Referer": img_url,
            }
            resp = requests.get(img_url, headers=headers, timeout=12)
            resp.raise_for_status()
            raw_bytes = resp.content
            ctype = resp.headers.get("Content-Type", "").lower()
            if "png" in ctype or img_url.lower().endswith(".png"):
                ext = ".png"
            elif "webp" in ctype or img_url.lower().endswith(".webp"):
                ext = ".webp"
        else:
            raise HTTPException(status_code=400, detail="Unsupported image URL format.")

        delete_upload_if_local(card[col])
        if target_dir == RAW_UPLOADS_DIR:
            filename = f"{uuid.uuid4().hex}.webp"
            dest = target_dir / filename
            try:
                with Image.open(io.BytesIO(raw_bytes)) as im:
                    im = ImageOps.exif_transpose(im)
                    if im.mode not in ("RGB", "RGBA"):
                        im = im.convert("RGB")
                    im.save(dest, format="WEBP", quality=85, method=6)
                saved = f"raw/{filename}"
            except Exception:
                fallback_name = f"{uuid.uuid4().hex}{ext}"
                (target_dir / fallback_name).write_bytes(raw_bytes)
                saved = f"raw/{fallback_name}"
        else:
            filename = f"{uuid.uuid4().hex}{ext}"
            (target_dir / filename).write_bytes(raw_bytes)
            saved = f"certs/{filename}"

        conn.execute(f"UPDATE cards SET {col} = ?, updated_at = ? WHERE id = ?", (saved, now_iso(), card_id))
        conn.commit()
        return {"card": get_card(card_id)}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not download dragged image: {exc}")
    finally:
        conn.close()



def _parse_pop_number(val: str) -> Optional[int]:
    m = re.search(r"(\d{1,7})", str(val or "").replace(",", ""))
    if not m:
        return None
    try:
        return int(m.group(1))
    except ValueError:
        return None


def _extract_pop_report_from_html(html: str, text: str = "") -> str:
    """Extract Population Report count (and optional higher count) from PSA, BGS, CGC, or Fanatics Collect HTML/text."""
    pop_num = None
    pop_higher = None

    if html:
        for pat in [
            r'"(?:psaPopulation|gradePopulation|TotalPopulation|totalPopulation|population|popCount|pop)"\s*:\s*(\d{1,7})',
            r'"(?:psaPopulation|gradePopulation|TotalPopulation|totalPopulation|population|popCount|pop)"\s*:\s*"([\d,]{1,9})"',
        ]:
            m = re.search(pat, html, re.I)
            if m:
                pop_num = m.group(1).replace(",", "")
                break
        mh = re.search(r'"(?:populationHigher|PopulationHigher|popHigher|higherPop)"\s*:\s*"?([\d,]{1,9})"?', html, re.I)
        if mh:
            pop_higher = mh.group(1).replace(",", "")

    if pop_num is None and text:
        # Look for text like "Pop 12", "PSA Population: 12", "Population: 12", "Pop 12 (3 higher)", "Population: 12"
        m_txt = re.search(
            r"\b(?:PSA\s+Population|Total\s+Population|Population|Pop\.?\s*Report|Pop)\s*[:#]?\s*([\d,]{1,9})(?:\s*(?:\(|/|•|,|\s)\s*([\d,]{1,9})\s*(?:higher|\+))?",
            text,
            re.I,
        )
        if m_txt:
            pop_num = m_txt.group(1).replace(",", "")
            if m_txt.group(2):
                pop_higher = m_txt.group(2).replace(",", "")
        if pop_higher is None:
            mh_txt = re.search(r"\b(?:Pop(?:ulation)?\s*Higher|Higher)\s*[:#]?\s*([\d,]{1,9})\b", text, re.I)
            if mh_txt:
                pop_higher = mh_txt.group(1).replace(",", "")

    if pop_num is None:
        return ""
    if pop_higher is not None:
        return f"{pop_num} ({pop_higher} higher)"
    return f"{pop_num}"


def extract_info_from_graded_url(url: str, company_hint: str = "") -> dict:
    u = (url or "").strip()
    out = {
        "cert_number": "",
        "detected_company": company_hint,
        "actual_grade": "",
        "card_name": "",
        "card_year": "",
        "set_name": "",
        "card_number": "",
        "pop_report": "",
        "source": "url",
    }
    if not u:
        return out

    low = u.lower()
    if "psacard.com" in low:
        out["detected_company"] = "PSA"
        m = re.search(r"/cert/(\d{5,12})", u, re.I)
        if m:
            out["cert_number"] = m.group(1)
    elif "cgc" in low:
        out["detected_company"] = "CGC"
        m = re.search(r"/(\d{7,12})(?:[/?#]|$)", u)
        if m:
            out["cert_number"] = m.group(1)
    elif "beckett.com" in low:
        out["detected_company"] = "Beckett"
        m = re.search(r"item_id=(\d{5,12})", u, re.I)
        if m:
            out["cert_number"] = m.group(1)
    elif "taggrading.com" in low:
        out["detected_company"] = "TAG"
        m = re.search(r"/card/([A-Za-z0-9]{5,16})", u, re.I)
        if m:
            out["cert_number"] = m.group(1)

    if not out["cert_number"]:
        m_cert = re.search(r"(?:cert(?:ificate)?[-_#/=]?|item_id=)(\d{6,12})", u, re.I)
        if m_cert:
            out["cert_number"] = m_cert.group(1)

    # Fetch page HTML silently (no popup) to extract cert #, grade, year, set, or card title
    if u.startswith("http://") or u.startswith("https://"):
        try:
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/126.0.0.0 Safari/537.36"
                ),
                "Accept-Language": "en-US,en;q=0.9",
            }
            resp = requests.get(u, headers=headers, timeout=8, allow_redirects=True)
            if resp.status_code == 200 and "just a moment" not in resp.text.lower():
                soup = BeautifulSoup(resp.text, "html.parser")
                title_txt = soup.title.get_text(" ", strip=True) if soup.title else ""
                meta_desc = ""
                md = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", attrs={"property": "og:description"})
                if md and md.get("content"):
                    meta_desc = md["content"].strip()
                page_txt = soup.get_text(" ", strip=True)
                combined_txt = f"{title_txt} {meta_desc} {page_txt[:4000]}"

                if not out["cert_number"]:
                    m_pcert = re.search(r"(?:Cert(?:ificate)?\s*(?:#|No\.?|Number)?\s*[:#]?\s*)(\d{6,12})", combined_txt, re.I)
                    if m_pcert:
                        out["cert_number"] = m_pcert.group(1)

                if not out["actual_grade"]:
                    m_g = re.search(r"(PSA|CGC|BGS|Beckett)\s*(Pristine\s*10|Black\s*Label\s*10|Gem\s*Mint\s*10|10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)", combined_txt, re.I)
                    if m_g:
                        if not out["detected_company"]:
                            out["detected_company"] = "Beckett" if m_g.group(1).lower() in ("bgs", "beckett") else m_g.group(1).upper()
                        g_raw = m_g.group(2).strip()
                        if "pristine" in g_raw.lower() or (re.search(r"\bpristine\b", combined_txt[:1500], re.I) and "10" in g_raw):
                            out["actual_grade"] = "Pristine 10"
                        elif "black" in g_raw.lower() or (re.search(r"\bblack\s*label\b", combined_txt[:1500], re.I) and "10" in g_raw):
                            out["actual_grade"] = "Black Label 10"
                        else:
                            m_num = re.search(r"(10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)", g_raw)
                            out["actual_grade"] = m_num.group(1) if m_num else g_raw

                if not out["card_year"]:
                    m_yr = re.search(r"(199\d|20[0-3]\d)", title_txt or meta_desc)
                    if m_yr:
                        out["card_year"] = m_yr.group(1)

                if not out["card_number"]:
                    m_cn = re.search(r"#(\d{1,4}(?:/\d{1,4})?)", title_txt or meta_desc)
                    if m_cn:
                        out["card_number"] = m_cn.group(1)

                if out["detected_company"] in ("PSA", "CGC", "Beckett", "TAG") and out["cert_number"]:
                    parsed = parse_cert_details_from_html(resp.text, out["detected_company"], resp.url, out["cert_number"])
                    out["card_name"] = parsed.get("official_name") or out["card_name"]
                    out["card_year"] = parsed.get("official_year") or out["card_year"]
                    out["set_name"] = parsed.get("official_set") or out["set_name"]
                    out["card_number"] = parsed.get("official_number") or out["card_number"]
                    out["actual_grade"] = parsed.get("detected_grade") or out["actual_grade"]
                pop_found = _extract_pop_report_from_html(resp.text, page_txt)
                if pop_found:
                    out["pop_report"] = pop_found
                out["source"] = "page"
        except Exception:
            pass
    return out


@app.post("/api/extract-link-info")
def extract_link_info(req: ExtractLinkRequest):
    return extract_info_from_graded_url(req.url, req.company)


def parse_marketplace_html(html: str, page_url: str, company_hint: str = "") -> dict:
    soup = BeautifulSoup(html, "html.parser")
    og_title_tag = soup.find("meta", attrs={"property": "og:title"})
    h1_tag = soup.find("h1")
    title_txt = (
        (og_title_tag.get("content") if og_title_tag else "")
        or (h1_tag.get_text(" ", strip=True) if h1_tag else "")
        or (soup.title.get_text(" ", strip=True) if soup.title else "")
    ).strip()
    page_txt = soup.get_text(" ", strip=True)
    combined = f"{title_txt} {page_txt[:6000]}"

    out = {
        "cert_number": "",
        "detected_company": company_hint,
        "actual_grade": "",
        "card_name": "",
        "card_year": "",
        "set_name": "",
        "card_number": "",
        "front_img_url": "",
        "back_img_url": "",
        "pop_report": "",
    }

    for pat in [
        r'"(?:certNumber|certificationNumber|cert_number|certificateNumber|psaCert|cgcCert)"\s*:\s*"?(\d{6,12})"?',
        r"(?:Cert(?:ification|ificate)?\s*(?:#|No\.?|Number)?\s*[:#]?\s*)(\d{6,12})",
        r"(?:Serial\s*(?:#|No\.?)?\s*[:#]?\s*)(\d{6,12})",
    ]:
        m = re.search(pat, html if pat.startswith('"') else combined, re.I)
        if m:
            out["cert_number"] = m.group(1)
            break

    m_g = re.search(
        r"\b(PSA|CGC|BGS|Beckett|TAG)\s*(Pristine\s*10|Black\s*Label\s*10|Gem\s*Mint\s*10|10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)\b",
        combined,
        re.I,
    )
    if m_g:
        comp_raw = m_g.group(1).upper()
        out["detected_company"] = "Beckett" if comp_raw in ("BGS", "BECKETT") else comp_raw
        g_raw = m_g.group(2).strip()
        if "pristine" in g_raw.lower() or (re.search(r"\bpristine\b", combined[:1500], re.I) and "10" in g_raw):
            out["actual_grade"] = "Pristine 10"
        elif "black" in g_raw.lower() or (re.search(r"\bblack\s*label\b", combined[:1500], re.I) and "10" in g_raw):
            out["actual_grade"] = "Black Label 10"
        else:
            m_num = re.search(r"(10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)", g_raw)
            out["actual_grade"] = m_num.group(1) if m_num else g_raw

    if title_txt:
        m_yr = re.search(r"\b(199\d|20[0-3]\d)\b", title_txt)
        if m_yr:
            out["card_year"] = m_yr.group(1)
        m_cn = re.search(r"#([A-Za-z0-9/\-]+)", title_txt)
        if m_cn:
            out["card_number"] = m_cn.group(1)
        clean_title = re.sub(r"\s*\|\s*.*$", "", title_txt)
        clean_title = re.sub(r"\b(?:PSA|CGC|BGS|Beckett)\s*(?:Pristine|Gem\s*Mint|Black\s*Label)?\s*(?:10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)\b", "", clean_title, flags=re.I)
        clean_title = re.sub(r"\s+", " ", clean_title).strip(" -|•")
        if clean_title and len(clean_title) <= 120:
            out["card_name"] = clean_title
            out["set_name"] = expand_set_name("", clean_title)

    cert_parsed = parse_cert_details_from_html(html, out["detected_company"] or company_hint, page_url, out["cert_number"] or "slab")
    out["front_img_url"] = cert_parsed.get("front_img_url") or ""
    out["back_img_url"] = cert_parsed.get("back_img_url") or ""
    out["card_name"] = cert_parsed.get("official_name") or out["card_name"]
    out["card_year"] = cert_parsed.get("official_year") or out["card_year"]
    out["set_name"] = cert_parsed.get("official_set") or out["set_name"]
    out["card_number"] = cert_parsed.get("official_number") or out["card_number"]
    out["actual_grade"] = cert_parsed.get("detected_grade") or out["actual_grade"]
    out["pop_report"] = _extract_pop_report_from_html(html, combined)
    return out


@app.post("/api/cards/{card_id}/pull-from-link")
def pull_card_from_link(card_id: int, req: PullFromLinkRequest):
    url = (req.url or "").strip()
    if not url or not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(status_code=400, detail="Please enter a valid http(s) link.")

    conn = get_db()
    try:
        card = conn.execute(
            """
            SELECT c.*, s.company AS submission_company
            FROM cards c JOIN submissions s ON s.id = c.submission_id
            WHERE c.id = ?
            """,
            (card_id,),
        ).fetchone()
        if not card:
            raise HTTPException(status_code=404, detail="Card not found.")

        bounds = (req.win_x, req.win_y, req.win_w, req.win_h) if req.win_w and req.win_h else None
        info = extract_info_from_graded_url(url, card["submission_company"])
        front_url = ""
        back_url = ""

        is_fanatics_link = "fanaticscollect.com" in url.lower()
        if not info.get("cert_number") or not info.get("card_name") or (is_fanatics_link and not info.get("pop_report")):
            pw_url, pw_html, _ = fetch_html_with_playwright(url, visible=True, max_wait_s=90, window_bounds=bounds, wait_for_login=True)
            if pw_html and "just a moment" not in pw_html.lower():
                parsed_pw = parse_marketplace_html(pw_html, pw_url, info.get("detected_company") or card["submission_company"])
                for k in ("cert_number", "detected_company", "actual_grade", "card_name", "card_year", "set_name", "card_number", "pop_report"):
                    if parsed_pw.get(k) and not info.get(k):
                        info[k] = parsed_pw[k]
                front_url = parsed_pw.get("front_img_url") or ""
                back_url = parsed_pw.get("back_img_url") or ""

        cert_num = info.get("cert_number") or card["cert_number"] or ""
        company = info.get("detected_company") or card["submission_company"]

        def _cert_sha256(rel_p: str) -> str:
            if not rel_p:
                return ""
            try:
                fp = UPLOADS_DIR / rel_p
                if fp.exists():
                    import hashlib
                    return hashlib.sha256(fp.read_bytes()).hexdigest()
            except Exception:
                pass
            return ""

        saved_front = ""
        saved_back = ""
        if front_url:
            try:
                saved_front = download_image_to_certs(front_url, cert_num or f"link_{card_id}", "front")
            except Exception:
                saved_front = ""
        if back_url and back_url.split("?")[0].rstrip("/").lower() != (front_url or "").split("?")[0].rstrip("/").lower():
            try:
                saved_back = download_image_to_certs(back_url, cert_num or f"link_{card_id}", "back")
            except Exception:
                saved_back = ""
        if saved_front and saved_back and _cert_sha256(saved_front) == _cert_sha256(saved_back):
            delete_upload_if_local(saved_back)
            saved_back = ""

        cert_res = {}
        if cert_num and (not saved_front or not info.get("card_name")):
            cert_res = fetch_cert_scans_from_web(company, cert_num, window_bounds=bounds)

        new_front = cert_res.get("front_image") or saved_front or card["cert_front_image"]
        new_back = cert_res.get("back_image") or saved_back or card["cert_back_image"]
        if new_front and new_back and _cert_sha256(new_front) and _cert_sha256(new_front) == _cert_sha256(new_back):
            if saved_back and new_back == saved_back:
                delete_upload_if_local(saved_back)
            new_back = ""
        new_name = cert_res.get("official_name") or info.get("card_name") or card["card_name"]
        new_year = cert_res.get("official_year") or info.get("card_year") or card["card_year"] or ""
        new_set = cert_res.get("official_set") or info.get("set_name") or card["set_name"] or ""
        new_num = clean_card_number(cert_res.get("official_number") or info.get("card_number") or card["card_number"] or "")
        new_grade = cert_res.get("detected_grade") or info.get("actual_grade") or card["actual_grade"] or ""
        lookup_url = cert_res.get("lookup_url") or (build_cert_url(company, cert_num) if cert_num else card["cert_lookup_url"])
        new_status = resolve_card_status(card["status"], card["sold_price"], cert_num, new_grade, url)
        new_pop = info.get("pop_report") or (card["pop_report"] if "pop_report" in card.keys() else "") or ""

        conn.execute(
            """
            UPDATE cards
            SET card_name = ?, card_year = ?, set_name = ?, card_number = ?,
                cert_number = ?, cert_lookup_url = ?, cert_front_image = ?, cert_back_image = ?,
                actual_grade = ?, actual_subgrades = ?, status = ?, fanatics_url = ?, pop_report = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_name,
                new_year,
                new_set,
                new_num,
                cert_num,
                lookup_url,
                new_front,
                new_back,
                new_grade,
                cert_res.get("detected_subgrades") or card["actual_subgrades"] or "",
                new_status,
                url,
                new_pop,
                now_iso(),
                card_id,
            ),
        )
        conn.commit()
        updated = get_card(card_id)
        got_anything = bool(saved_front or cert_res.get("success") or info.get("card_name") or info.get("actual_grade") or cert_num)
        msg = cert_res.get("message") if cert_res.get("success") else (
            "Pulled card data & images from link!" if got_anything else "Saved link, but could not auto-read details from that page."
        )
        return {"success": got_anything, "message": msg, "card": updated}
    finally:
        conn.close()


def score_pokemon_card_back(img_bytes: bytes, filename: str = "") -> float:
    """
    Scores how likely an image is the BACK of a Pokémon card (vs the front artwork).
    English backs have a royal blue border/swirl + central red/white Pokéball.
    Japanese backs have deep navy/indigo + warm gold border/emblem.
    """
    score = 0.0
    fn = (filename or "").lower()
    if any(k in fn for k in ("back", "_b.", "-b.", "rear")):
        score += 15.0
    elif any(k in fn for k in ("front", "_f.", "-f.")):
        score -= 15.0

    try:
        with Image.open(io.BytesIO(img_bytes)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im = im.resize((96, 134), Image.Resampling.BILINEAR)
            px = im.load()
            w, h = im.size
            total = w * h
            blue_px = 0
            border_blue = 0
            border_total = 0
            gold_px = 0
            center_red = 0
            center_white = 0
            center_total = 0

            for y in range(h):
                in_border_y = y < 18 or y >= h - 18
                in_center_y = 42 <= y <= 92
                for x in range(w):
                    r, g, b = px[x, y]
                    is_border = in_border_y or x < 14 or x >= w - 14
                    is_blue = (b > r + 10 and b > g + 2 and b > 50)
                    is_navy = (b > r + 6 and b >= g - 2 and 28 <= b <= 155)
                    is_gold = (r > 135 and g > 100 and b < 95 and r > b + 40)
                    if is_blue:
                        blue_px += 1
                    if is_gold:
                        gold_px += 1
                    if is_border:
                        border_total += 1
                        if is_blue or is_navy:
                            border_blue += 1
                    if in_center_y and 26 <= x <= 70:
                        center_total += 1
                        if r > 145 and g < 95 and b < 95:
                            center_red += 1
                        elif r > 195 and g > 195 and b > 195:
                            center_white += 1

            blue_ratio = blue_px / max(1, total)
            border_blue_ratio = border_blue / max(1, border_total)
            gold_ratio = gold_px / max(1, total)
            center_ball_ratio = (center_red + center_white) / max(1, center_total)

            score += blue_ratio * 100.0
            score += border_blue_ratio * 80.0
            if center_red > 15 and center_white > 15:
                score += center_ball_ratio * 35.0
            if border_blue_ratio > 0.35 and gold_ratio > 0.08:
                score += 20.0
    except Exception:
        pass
    return score


def classify_raw_pair(bytes_a: bytes, name_a: str, bytes_b: bytes, name_b: str) -> tuple:
    score_a = score_pokemon_card_back(bytes_a, name_a)
    score_b = score_pokemon_card_back(bytes_b, name_b)
    if score_b >= score_a:
        return (0, 1)  # 0=front, 1=back
    return (1, 0)      # 1=front, 0=back


@app.post("/api/classify-raw-pair")
async def classify_raw_pair_endpoint(files: list[UploadFile] = File(...)):
    if len(files) != 2:
        raise HTTPException(status_code=400, detail="Please drop exactly 2 images (front & back).")
    b0 = await files[0].read()
    b1 = await files[1].read()
    front_idx, back_idx = classify_raw_pair(b0, files[0].filename or "", b1, files[1].filename or "")
    return {"front_index": front_idx, "back_index": back_idx}


def _is_slab_image(img_bytes: bytes, filename: str = "") -> bool:
    fn = (filename or "").lower()
    if any(k in fn for k in ("slab", "psa", "cgc", "bgs", "beckett", "tag", "cert")):
        return True
    try:
        with Image.open(io.BytesIO(img_bytes)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB").resize((96, 144), Image.Resampling.BILINEAR)
            px = im.load()
            w, h = im.size
            top_red = 0
            top_white = 0
            top_dark = 0
            top_total = w * 32
            for y in range(32):
                for x in range(w):
                    r, g, b = px[x, y]
                    if r > 150 and g < 85 and b < 85:
                        top_red += 1
                    elif r > 205 and g > 205 and b > 205:
                        top_white += 1
                    elif r < 55 and g < 55 and b < 65:
                        top_dark += 1
            if (top_red / max(1, top_total)) > 0.08 and (top_white / max(1, top_total)) > 0.18:
                return True
            if (top_dark / max(1, top_total)) > 0.25 and (top_white / max(1, top_total)) > 0.12:
                return True
    except Exception:
        pass
    return False


@app.post("/api/classify-photo-sequence")
async def classify_photo_sequence_endpoint(
    files: list[UploadFile] = File(...),
    mode: str = Form("pair"),
    card_type: str = Form("auto"),
):
    """
    Classifies a sequence of uploaded card photos into Front/Back pairs or Front-Only cards.
    - If mode == 'front_only': every photo becomes its own Front-Only card.
    - If mode == 'pair': inspects back-likeness scores so:
        * (Front, Back) -> 1 card (front=i, back=i+1)
        * (Back, Front) -> 1 card (front=i+1, back=i) (auto-swapped)
        * (Front, Front) -> 2 separate Front-Only cards (neither is a back!)
    """
    BACK_THRESHOLD = 25.0
    scores = []
    slab_flags = []
    for f in files:
        b = await f.read()
        scores.append(round(score_pokemon_card_back(b, f.filename or ""), 2))
        is_sl = (card_type == "slab") or (card_type == "auto" and _is_slab_image(b, f.filename or ""))
        slab_flags.append(is_sl)

    n = len(scores)
    pairs = []
    if mode == "front_only":
        for i in range(n):
            pairs.append({"front_index": i, "back_index": None, "is_slab": slab_flags[i]})
        return {"pairs": pairs, "scores": scores, "slab_flags": slab_flags}

    i = 0
    while i < n:
        if i + 1 < n:
            s0, s1 = scores[i], scores[i + 1]
            b0, b1 = s0 >= BACK_THRESHOLD, s1 >= BACK_THRESHOLD
            if not b0 and b1:
                pairs.append({"front_index": i, "back_index": i + 1, "is_slab": slab_flags[i]})
                i += 2
            elif b0 and not b1:
                pairs.append({"front_index": i + 1, "back_index": i, "is_slab": slab_flags[i + 1]})
                i += 2
            elif not b0 and not b1:
                # If one is noticeably more back-like than the other, pair them; otherwise both are Front-Only!
                if not (slab_flags[i] and slab_flags[i + 1]) and abs(s1 - s0) >= 12.0 and max(s0, s1) >= 18.0:
                    if s1 >= s0:
                        pairs.append({"front_index": i, "back_index": i + 1, "is_slab": slab_flags[i]})
                    else:
                        pairs.append({"front_index": i + 1, "back_index": i, "is_slab": slab_flags[i + 1]})
                    i += 2
                else:
                    pairs.append({"front_index": i, "back_index": None, "is_slab": slab_flags[i]})
                    i += 1
            else:
                if s1 >= s0:
                    pairs.append({"front_index": i, "back_index": i + 1, "is_slab": slab_flags[i]})
                else:
                    pairs.append({"front_index": i + 1, "back_index": i, "is_slab": slab_flags[i + 1]})
                i += 2
        else:
            pairs.append({"front_index": i, "back_index": None, "is_slab": slab_flags[i]})
            i += 1
    return {"pairs": pairs, "scores": scores}


@app.post("/api/cards/{card_id}/upload-raw-pair")
async def upload_raw_pair(card_id: int, files: list[UploadFile] = File(...)):
    if len(files) != 2:
        raise HTTPException(status_code=400, detail="Please drop exactly 2 images (front & back).")
    b0 = await files[0].read()
    b1 = await files[1].read()
    front_idx, back_idx = classify_raw_pair(b0, files[0].filename or "", b1, files[1].filename or "")
    raw_items = [(b0, files[0].filename or "img1.png"), (b1, files[1].filename or "img2.png")]
    front_bytes, front_name = raw_items[front_idx]
    back_bytes, back_name = raw_items[back_idx]

    def _save_raw_bytes(raw_bytes: bytes) -> str:
        filename = f"{uuid.uuid4().hex}.webp"
        dest = RAW_UPLOADS_DIR / filename
        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                img = ImageOps.exif_transpose(img)
                if img.mode not in ("RGB", "RGBA"):
                    img = img.convert("RGB")
                img.save(dest, format="WEBP", quality=85, method=6)
            return f"raw/{filename}"
        except Exception:
            fallback_name = f"{uuid.uuid4().hex}.png"
            (RAW_UPLOADS_DIR / fallback_name).write_bytes(raw_bytes)
            return f"raw/{fallback_name}"

    conn = get_db()
    try:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if not card:
            raise HTTPException(status_code=404, detail="Card not found.")
        delete_upload_if_local(card["raw_front_image"])
        delete_upload_if_local(card["raw_back_image"])
        saved_front = _save_raw_bytes(front_bytes)
        saved_back = _save_raw_bytes(back_bytes)
        conn.execute(
            "UPDATE cards SET raw_front_image = ?, raw_back_image = ?, updated_at = ? WHERE id = ?",
            (saved_front, saved_back, now_iso(), card_id),
        )
        conn.commit()
        return {
            "card": get_card(card_id),
            "front_filename": front_name,
            "back_filename": back_name,
        }
    finally:
        conn.close()


@app.post("/api/cards/{card_id}/swap-raw")
def swap_raw_images(card_id: int):
    conn = get_db()
    try:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if not card:
            raise HTTPException(status_code=404, detail="Card not found.")
        conn.execute(
            "UPDATE cards SET raw_front_image = ?, raw_back_image = ?, updated_at = ? WHERE id = ?",
            (card["raw_back_image"], card["raw_front_image"], now_iso(), card_id),
        )
        conn.commit()
        return {"card": get_card(card_id)}
    finally:
        conn.close()


@app.post("/api/open-local-path")
def open_local_path(req: OpenLocalPathRequest):
    rel = (req.path or "").strip().lstrip("/")
    if not rel or rel.startswith("http://") or rel.startswith("https://"):
        raise HTTPException(status_code=400, detail="Not a local file path.")
    base_dir = UPLOADS_DIR.resolve()
    target = (base_dir / rel).resolve()
    if base_dir not in target.parents or not target.exists():
        raise HTTPException(status_code=404, detail="Local file not found.")
    try:
        if sys.platform.startswith("win"):
            if req.mode == "folder":
                subprocess.Popen(f'explorer.exe /select,"{str(target)}"', shell=True)
            else:
                try:
                    os.startfile(str(target))
                except Exception:
                    try:
                        subprocess.Popen(["cmd", "/c", "start", "", str(target)])
                    except Exception:
                        subprocess.Popen(["explorer", str(target)])
        elif sys.platform == "darwin":
            if req.mode == "folder":
                subprocess.Popen(["open", "-R", str(target)])
            else:
                subprocess.Popen(["open", str(target)])
        else:
            open_target = target.parent if req.mode == "folder" else target
            subprocess.Popen(["xdg-open", str(open_target)])
        return {"opened": True, "path": str(target)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Could not open local path: {exc}")


@app.post("/api/cards/{card_id}/fetch-value")
def fetch_card_value(card_id: int, preview: bool = False, q: str = ""):
    conn = get_db()
    try:
        card = conn.execute(
            """
            SELECT c.*, s.company AS submission_company
            FROM cards c JOIN submissions s ON s.id = c.submission_id
            WHERE c.id = ?
            """,
            (card_id,),
        ).fetchone()
        if not card:
            raise HTTPException(status_code=404, detail="Card not found.")

        has_cert = bool((card["cert_number"] or "").strip())
        is_not_submitted = (card["status"] or "").strip().lower() == "not submitted"
        has_grade = has_cert and (not is_not_submitted) and bool((card["actual_grade"] or "").strip())
        q_override = (q or "").strip()
        if has_grade:
            with ThreadPoolExecutor(max_workers=3) as pool:
                fut_raw = pool.submit(
                    fetch_tcgplayer_raw_price,
                    q_override or card["card_name"],
                    "" if q_override else card["set_name"],
                    "" if q_override else card["card_number"],
                )
                fut_ebay = pool.submit(
                    fetch_ebay_sold_graded_value,
                    card["card_name"],
                    card["set_name"],
                    card["card_number"],
                    card["actual_grade"],
                    card["submission_company"],
                )
                fut_pc = pool.submit(
                    fetch_graded_market_value,
                    card["card_name"],
                    card["set_name"],
                    card["card_number"],
                    card["actual_grade"],
                    card["submission_company"],
                )
                raw_res = fut_raw.result()
                ebay_res = fut_ebay.result()
                pc_res = fut_pc.result()
        else:
            raw_res = fetch_tcgplayer_raw_price(q_override or card["card_name"], "" if q_override else card["set_name"], "" if q_override else card["card_number"], card["language"] if "language" in card.keys() else "")
            ebay_res = {"success": False, "price": None}
            pc_res = {"success": False, "price": None, "raw_price": None}

        raw_price = raw_res.get("raw_price") if raw_res.get("success") else None
        if raw_price is None:
            raw_price = pc_res.get("raw_price")
        if raw_price is None:
            # Final fallback: eBay Sold ungraded median (excluding graded slabs)
            try:
                c_name = re.sub(r"\s*\([^)]*\)", "", card["card_name"] or "").strip()
                c_num = re.sub(r"^#", "", (card["card_number"] or "").strip()).split("/")[0].strip()
                raw_q = " ".join(p for p in [c_name, c_num, "-PSA -CGC -BGS -TAG -Beckett -slab -graded"] if p)
                raw_u = f"https://www.ebay.com/sch/i.html?_nkw={quote_plus(raw_q)}&LH_Sold=1&LH_Complete=1&_sop=13"
                er = _HTTP_SESSION.get(raw_u, headers={"User-Agent": "Mozilla/5.0"}, timeout=5)
                ehtml = er.text if er.status_code == 200 else ""
                if ehtml:
                    esoup = BeautifulSoup(ehtml, "html.parser")
                    r_prices = []
                    for li in esoup.select("li.s-item, li.s-card"):
                        te = li.select_one(".s-item__title, .s-card__title")
                        pe = li.select_one(".s-item__price, .s-card__price")
                        if not te or not pe:
                            continue
                        tt = te.get_text(" ", strip=True).lower()
                        if any(b in tt for b in ("psa", "cgc", "bgs", "beckett", "tag ", "slab", "lot ", "bundle", "proxy")):
                            continue
                        mp = re.search(r"\$([\d,]+(?:\.\d{2})?)", pe.get_text(" ", strip=True))
                        if mp:
                            v = float(mp.group(1).replace(",", ""))
                            if 0.5 <= v <= 100000.0:
                                r_prices.append(v)
                        if len(r_prices) >= 5:
                            break
                    if r_prices:
                        r_prices.sort()
                        raw_price = round(r_prices[len(r_prices) // 2], 2)
            except Exception:
                pass
        # has_grade already computed above (Not Submitted forces raw-only)

        if has_grade:
            if ebay_res.get("success") and ebay_res.get("price") is not None:
                chosen_mkt = ebay_res["price"]
                chosen_src = ebay_res["source"]
                chosen_url = ebay_res.get("source_url") or pc_res.get("source_url") or ""
                msg = ebay_res["message"]
            elif pc_res.get("success") and pc_res.get("price") is not None:
                chosen_mkt = pc_res["price"]
                chosen_src = "PriceCharting"
                chosen_url = pc_res.get("source_url") or ""
                msg = pc_res["message"]
            else:
                chosen_mkt = None
                chosen_src = ""
                chosen_url = pc_res.get("source_url") or ""
                msg = pc_res.get("message") or "Could not find graded market comps."
        else:
            chosen_mkt = None
            if raw_res.get("success") and raw_res.get("raw_price") is not None:
                raw_price = raw_res["raw_price"]
                chosen_src = raw_res["source"]
                chosen_url = raw_res.get("source_url") or pc_res.get("source_url") or ""
                msg = f"Pulled TCGplayer Raw Market: ${raw_price:,.2f}"
            elif raw_price is not None:
                chosen_src = "PriceCharting (Ungraded)"
                chosen_url = pc_res.get("source_url") or ""
                msg = f"Pulled Raw Value: ${raw_price:,.2f}"
            else:
                chosen_src = ""
                chosen_url = pc_res.get("source_url") or ""
                msg = pc_res.get("message") or "Could not find raw market price."

        _clean_q_name = re.sub(r"\s*\([^)]*\)", "", card["card_name"] or "").strip()
        _clean_q_num = re.sub(r"^#", "", (card["card_number"] or "").strip()).split("/")[0].strip()
        _tcg_fallback_search = f"https://www.tcgplayer.com/search/pokemon/product?Language=English&productLineName=pokemon&q={quote_plus(' '.join(p for p in [_clean_q_name, _clean_q_num] if p))}&view=grid&ProductTypeName=Cards&page=1"
        _ebay_fallback_search = f"https://www.ebay.com/sch/i.html?_nkw={quote_plus(' '.join(p for p in [_clean_q_name, _clean_q_num, card['submission_company'] or '', card['actual_grade'] or ''] if p))}&LH_Sold=1&LH_Complete=1&_sop=13"
        search_url = raw_res.get("search_url") or (_ebay_fallback_search if has_grade else _tcg_fallback_search)

        new_set = card["set_name"] or ""
        if pc_res.get("pricecharting_set") and (not new_set.strip() or len(new_set.strip()) <= 5):
            new_set = pc_res["pricecharting_set"]
        elif raw_res.get("matched_set") and (not new_set.strip() or len(new_set.strip()) <= 5):
            new_set = raw_res["matched_set"]
        new_num = card["card_number"] or ""
        if pc_res.get("pricecharting_number") and not new_num.strip():
            new_num = pc_res["pricecharting_number"]
        elif raw_res.get("matched_number") and not new_num.strip():
            new_num = raw_res["matched_number"]

        res = {
            "success": bool(chosen_mkt is not None or raw_price is not None),
            "preview": preview,
            "card_id": card_id,
            "card_name": card["card_name"],
            "card_set": card["set_name"] or "",
            "card_number": card["card_number"] or "",
            "card_status": card["status"] or "",
            "is_raw_only": not has_grade,
            "price": chosen_mkt,
            "raw_price": raw_price,
            "source": chosen_src,
            "source_url": chosen_url,
            "search_url": search_url,
            "matched_name": raw_res.get("matched_name") or card["card_name"] or "",
            "matched_set": raw_res.get("matched_set") or pc_res.get("pricecharting_set") or "",
            "matched_number": raw_res.get("matched_number") or pc_res.get("pricecharting_number") or "",
            "matched_language": (card["language"] or "") if (bool(card["language_locked"]) if "language_locked" in card.keys() else False) else (raw_res.get("matched_language") or card["language"] or ""),
            "matched_image": raw_res.get("matched_image") or "",
            "candidates": raw_res.get("candidates") or [],
            "suggested_set": new_set,
            "suggested_number": new_num,
            "message": msg,
        }
        if not preview and (chosen_mkt is not None or raw_price is not None):
            _is_lang_locked = bool(card["language_locked"]) if "language_locked" in card.keys() else False
            _matched_lang = "" if _is_lang_locked else (raw_res.get("matched_language") or "").strip()
            conn.execute(
                """
                UPDATE cards
                SET set_name = ?, card_number = ?,
                    language = COALESCE(NULLIF(?, ''), language),
                    market_value = CASE WHEN COALESCE(TRIM(cert_number), '') = '' THEN NULL ELSE COALESCE(?, market_value) END,
                    raw_market_value = COALESCE(?, raw_market_value),
                    market_value_source = COALESCE(NULLIF(?, ''), market_value_source),
                    market_value_updated_at = ?,
                    pricecharting_url = COALESCE(NULLIF(?, ''), pricecharting_url),
                    updated_at = ?
                WHERE id = ?
                """,
                (new_set, new_num, _matched_lang, chosen_mkt, raw_price, chosen_src, now_iso(), chosen_url or pc_res.get("source_url") or "", now_iso(), card_id),
            )
            _download_front_image_if_missing(conn, card, raw_res.get("matched_image") or "")
            conn.commit()
        if not preview:
            res["card"] = get_card(card_id)
        return res
    finally:
        conn.close()


class PriceChartingUrlRequest(BaseModel):
    url: str
    preview: bool = False


class ApplyValueRequest(BaseModel):
    price: Optional[float] = None
    raw_price: Optional[float] = None
    source: str = ""
    source_url: str = ""
    card_name: Optional[str] = None
    set_name: Optional[str] = None
    card_number: Optional[str] = None
    language: Optional[str] = None
    matched_image: Optional[str] = None


def _download_front_image_if_missing(conn, card_row, image_url: str) -> str:
    if (card_row["raw_front_image"] or "").strip():
        return ""
    u = (image_url or "").strip()
    if not u.startswith("http"):
        return ""
    cands = [u]
    if "tcgplayer-cdn.tcgplayer.com/product/" in u:
        m_id = re.search(r"/product/(\d+)_", u)
        if m_id:
            pid = m_id.group(1)
            cands = [
                f"https://tcgplayer-cdn.tcgplayer.com/product/{pid}_in_1000x1000.jpg",
                f"https://tcgplayer-cdn.tcgplayer.com/product/{pid}_in_400x400.jpg",
                f"https://tcgplayer-cdn.tcgplayer.com/product/{pid}_200w.jpg",
            ]
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0.0.0 Safari/537.36"}
    for cand in cands:
        try:
            resp = requests.get(cand, headers=headers, timeout=8)
            if resp.status_code == 200 and len(resp.content) > 800:
                im = Image.open(io.BytesIO(resp.content)).convert("RGB")
                fname = f"card_{card_row['id']}_raw_front_{uuid.uuid4().hex[:8]}.jpg"
                out_path = UPLOADS_DIR / fname
                im.save(out_path, format="JPEG", quality=92)
                conn.execute("UPDATE cards SET raw_front_image = ? WHERE id = ?", (fname, card_row["id"]))
                return fname
        except Exception:
            continue
    return ""


def fetch_tcgplayer_product_data(tcg_url: str) -> dict:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/html, */*",
    }
    m_pid = re.search(r"tcgplayer\.com/product/(\d+)", tcg_url, re.I)
    price = None
    name = ""
    set_name = ""
    card_num = ""
    card_lang = "English"
    image_url = f"https://tcgplayer-cdn.tcgplayer.com/product/{m_pid.group(1)}_in_400x400.jpg" if m_pid else ""
    if m_pid:
        pid = m_pid.group(1)
        try:
            rp = requests.get(f"https://mpapi.tcgplayer.com/v2/product/{pid}/pricepoints", headers=headers, timeout=10)
            if rp.status_code == 200:
                pts = rp.json()
                if isinstance(pts, list) and pts:
                    normal = next((p for p in pts if (p.get("printingType") or "").lower() == "normal" and p.get("marketPrice") is not None), None)
                    best = normal or next((p for p in pts if p.get("marketPrice") is not None), None) or next((p for p in pts if p.get("listedMedianPrice") is not None), None)
                    if best:
                        raw_p = best.get("marketPrice") if best.get("marketPrice") is not None else best.get("listedMedianPrice")
                        if raw_p is not None:
                            price = round(float(raw_p), 2)
        except Exception:
            pass
        try:
            rd = requests.get(f"https://mpapi.tcgplayer.com/v2/product/{pid}/details", headers=headers, timeout=10)
            if rd.status_code == 200:
                det = rd.json()
                raw_name = (det.get("productName") or "").strip()
                custom = det.get("customAttributes") or {}
                card_num = str(custom.get("number") or "").strip()
                if not card_num:
                    m_cn = re.search(r"\b(\d{1,4})/\d{1,4}\b", raw_name)
                    if m_cn:
                        card_num = m_cn.group(1).lstrip("0") or m_cn.group(1)
                elif "/" in card_num:
                    card_num = card_num.split("/")[0].lstrip("0") or card_num.split("/")[0]
                name = re.sub(r"\s*\([^)]*\)", "", raw_name)
                name = re.sub(r"\s*#?\b\d{1,4}/\d{1,4}\b", "", name)
                name = re.sub(r"\s*#[A-Za-z0-9/\-]+", "", name).strip(" -•")
                set_name = (det.get("setName") or "").strip()
                set_name = re.sub(r"^(?:ME|SV|SWSH|SM|XY|BW)\s*:\s*", "", set_name, flags=re.I).strip()
                card_lang = str(custom.get("language") or det.get("language") or "English").strip() or "English"
                if det.get("imageUrl"):
                    image_url = str(det["imageUrl"]).strip()
        except Exception:
            pass

    if price is None:
        html = ""
        try:
            r = requests.get(tcg_url, headers=headers, timeout=12, allow_redirects=True)
            if r.status_code == 200:
                html = r.text
        except requests.RequestException:
            pass
        if not html or ("marketprice" not in html.lower() and "price-points" not in html.lower()):
            try:
                _, pw_html, _ = fetch_html_with_playwright(tcg_url, visible=False, max_wait_s=12)
                if pw_html:
                    html = pw_html
            except Exception:
                pass
        if html:
            m_mp = re.search(r'"marketPrice"\s*:\s*([\d.]+)', html)
            if not m_mp:
                m_mp = re.search(r'Market\s+Price[^\$]{0,80}\$([\d,]+(?:\.\d{2})?)', html, re.I)
            if m_mp:
                price = round(float(m_mp.group(1).replace(",", "")), 2)
            if not name:
                soup = BeautifulSoup(html, "html.parser")
                h1 = soup.find("h1")
                if h1:
                    name = h1.get_text(" ", strip=True)
    if not name:
        m_slug = re.search(r"tcgplayer\.com/product/\d+/([^?/#]+)", tcg_url, re.I)
        if m_slug:
            slug = m_slug.group(1).replace("-", " ").strip()
            m_cn = re.search(r"\b(\d{1,4}\s+\d{1,4})$", slug)
            if m_cn:
                if not card_num:
                    card_num = m_cn.group(1).split()[0].lstrip("0") or m_cn.group(1).split()[0]
                slug = slug[:m_cn.start()].strip()
            name = slug.title()
    return {"price": price, "name": name, "set_name": set_name, "card_number": card_num, "image_url": image_url}





_RAPID_OCR_ENGINE = None


def _get_rapid_ocr():
    global _RAPID_OCR_ENGINE
    if _RAPID_OCR_ENGINE is False:
        return None
    if _RAPID_OCR_ENGINE is not None:
        return _RAPID_OCR_ENGINE
    try:
        from rapidocr_onnxruntime import RapidOCR
        _RAPID_OCR_ENGINE = RapidOCR()
        return _RAPID_OCR_ENGINE
    except Exception:
        _RAPID_OCR_ENGINE = False
        return None


def _ocr_pil_image(im: Image.Image) -> str:
    rgb_im = im.convert("RGB")
    engine = _get_rapid_ocr()
    if engine is not None:
        try:
            import numpy as np
            arr = np.array(rgb_im)
            res, _ = engine(arr)
            if res:
                lines = [str(item[1]).strip() for item in res if len(item) >= 2 and str(item[1]).strip()]
                if lines:
                    return "\n".join(lines)
        except Exception as exc:
            print(f"[TCG Vault] RapidOCR error: {exc}", file=sys.stderr)
    try:
        import pytesseract
        for cand in (
            None,
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        ):
            try:
                if cand and os.path.exists(cand):
                    pytesseract.pytesseract.tesseract_cmd = cand
                txt = (pytesseract.image_to_string(rgb_im, config="--psm 6") or "").strip()
                if txt:
                    return txt
            except Exception:
                continue
    except Exception:
        pass
    if os.name == "nt":
        tmp_path = ""
        try:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                tmp_path = tf.name
            rgb_im.save(tmp_path, format="PNG")
            safe_p = tmp_path.replace("'", "''")
            ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]
$methods = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethodDefinition }}
$asTask = $methods | Where-Object {{ $_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation*' }} | Select-Object -First 1
if (-not $asTask) {{ $asTask = $methods | Select-Object -First 1 }}
function Await($op, $type) {{
    $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
    $t.Wait()
    return $t.Result
}}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{safe_p}')) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$dec = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bmp = Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
if ($bmp.BitmapPixelFormat -ne [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8) {{
    $bmp = [Windows.Graphics.Imaging.SoftwareBitmap]::Convert($bmp, [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8, [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied)
}}
$ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $ocr) {{
    $ocr = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('en-US'))
}}
if ($ocr) {{
    $res = Await ($ocr.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    if ($res.Lines -and $res.Lines.Count -gt 0) {{
        $res.Lines | ForEach-Object {{ $_.Text }}
    }} else {{
        Write-Output $res.Text
    }}
}}
"""
            proc = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script], capture_output=True, text=True, timeout=20)
            if proc.returncode == 0 and (proc.stdout or "").strip():
                return proc.stdout.strip()
            if (proc.stderr or "").strip():
                print(f"[TCG Vault] WinRT OCR stderr: {proc.stderr.strip()}", file=sys.stderr)
        except Exception as exc:
            print(f"[TCG Vault] WinRT OCR exc: {exc}", file=sys.stderr)
        finally:
            if tmp_path:
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
    return ""


def _parse_ocr_card_fields(text: str) -> tuple[str, str]:
    card_num = ""
    m_num = (
        re.search(r"\b((?:TG|GG|SV|SWSH|SM|XY|BW|PR)?\s*\d{1,4}\s*/\s*(?:TG|GG)?\d{1,4})\b", text, re.I)
        or re.search(r"\b((?:SVP|SWSH|SM|XY|BW|PROMO)\s*[-#]?\s*\d{1,4})\b", text, re.I)
        or re.search(r"#\s*(\d{1,4})\b", text)
    )
    if m_num:
        card_num = re.sub(r"\s+", "", m_num.group(1)).upper()

    card_name = ""
    skip_words = {
        "basic", "basig", "bas1c", "baslc", "basiq", "basc", "asic", "sasic", "gasit",
        "stage", "stace", "stage 1", "stage 2", "vmax", "vstar", "gx", "ex",
        "trainer", "supporter", "item", "stadium", "energy", "pokemon", "pokémon",
        "evolves from", "psa", "cgc", "bgs", "sgc", "gem mint", "pristine",
        "mint", "nm-mt", "certified", "guaranty", "company", "authenticity",
    }
    for line in text.splitlines():
        ln = re.sub(r"\bHP\s*\d+\b", "", line, flags=re.I)
        ln = re.sub(r"\b\d{2,3}\s*HP\b", "", ln, flags=re.I)
        ln = re.sub(r"^\s*(?:basic|basig|bas1c|baslc|basiq|basc|asic|sasic|gasit|stage\s*[12]?|stace\s*[12]?|trainer|supporter|item|stadium|energy)\b[:\s)\]-]*", "", ln, flags=re.I)
        ln = re.sub(r"[^A-Za-z0-9\s'\-\.]", " ", ln)
        ln = re.sub(r"\s+(?:w?[O0]{2,3}|\d{2,3})\s*$", "", ln, flags=re.I)
        ln = re.sub(r"\s+", " ", ln).strip()
        if not ln or len(ln) < 2:
            continue
        low = ln.lower()
        if low in skip_words:
            continue
        if re.fullmatch(r"[\d\.\-]+", ln):
            continue
        if re.fullmatch(r"(?:19|20)\d{2}", ln):
            continue
        if not re.search(r"[A-Za-z]{3,}", ln):
            continue
        card_name = ln
        break
    return card_name, card_num


def _scan_card_image_info(img_bytes: bytes) -> dict:
    from PIL import ImageEnhance
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(img_bytes))).convert("RGB")
    w, h = im.size

    def _prep(c: Image.Image, target_h: int = 1200) -> Image.Image:
        cw, ch = c.size
        if ch < target_h:
            scale = max(2, int(target_h / max(1, ch)))
            c = c.resize((cw * scale, ch * scale), Image.Resampling.LANCZOS)
        elif ch > 2200:
            scale = 1800 / ch
            c = c.resize((max(1, int(cw * scale)), 1800), Image.Resampling.LANCZOS)
        return ImageEnhance.Contrast(c).enhance(1.25)

    # 1. Tight top header strip first (cleanest for card name)
    top_crop = im.crop((int(w * 0.12), int(h * 0.03), int(w * 0.90), int(h * 0.18)))
    top_txt = _ocr_pil_image(_prep(top_crop, target_h=600))
    card_name, card_num = _parse_ocr_card_fields(top_txt)

    # 2. Tight bottom-left collector number strip (raw upscaled first, then contrast-enhanced)
    bot_crop = im.crop((int(w * 0.14), int(h * 0.84), int(w * 0.56), int(h * 0.97)))
    bw, bh = bot_crop.size
    bot_up = bot_crop.resize((bw * 3, bh * 3), Image.Resampling.LANCZOS)
    bot_txt = _ocr_pil_image(bot_up)
    n_bot, num_bot = _parse_ocr_card_fields(bot_txt)
    if not num_bot:
        bot_txt2 = _ocr_pil_image(_prep(bot_crop, target_h=600))
        n_bot2, num_bot2 = _parse_ocr_card_fields(bot_txt2)
        if num_bot2:
            num_bot = num_bot2
            bot_txt = bot_txt2
    if num_bot:
        card_num = num_bot
    if not card_name and n_bot:
        card_name = n_bot

    # 3. Full image fallback if either name or number is still missing
    full_txt = ""
    if not card_name or not card_num:
        full_txt = _ocr_pil_image(_prep(im))
        n_full, num_full = _parse_ocr_card_fields(full_txt)
        if not card_name and n_full:
            card_name = n_full
        if not card_num and num_full:
            card_num = num_full

    return {
        "card_name": card_name,
        "card_number": card_num,
        "top_text": top_txt or full_txt,
        "bottom_text": bot_txt or full_txt,
    }


@app.post("/api/cards/{card_id}/scan-image")
def scan_card_image(card_id: int):
    conn = get_db()
    try:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if not card:
            raise HTTPException(status_code=404, detail="Card not found.")
        rel_path = (card["raw_front_image"] or card["cert_front_image"] or "").strip()
        if not rel_path:
            raise HTTPException(status_code=400, detail="No card front image loaded to scan.")
        img_path = (UPLOADS_DIR / rel_path.lstrip("/")).resolve()
        if not img_path.exists():
            raise HTTPException(status_code=404, detail="Card image file not found on disk.")
        info = _scan_card_image_info(img_path.read_bytes())
        new_name = info["card_name"] or card["card_name"]
        new_num = info["card_number"] or card["card_number"] or ""
        if info["card_name"] or info["card_number"]:
            conn.execute(
                "UPDATE cards SET card_name = ?, card_number = ?, updated_at = ? WHERE id = ?",
                (new_name, new_num, now_iso(), card_id),
            )
            conn.commit()
        return {
            "success": bool(info["card_name"] or info["card_number"]),
            "scanned_name": info["card_name"],
            "scanned_number": info["card_number"],
            "card": get_card(card_id),
            "message": (
                f"Scanned: {info['card_name'] or '(no name)'} {('#' + info['card_number']) if info['card_number'] else ''}".strip()
                if (info["card_name"] or info["card_number"])
                else "Could not read text from image (ensure image is clear and upright)."
            ),
        }
    finally:
        conn.close()

@app.post("/api/cards/{card_id}/apply-value")
def apply_card_value(card_id: int, req: ApplyValueRequest):
    conn = get_db()
    try:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if not card:
            raise HTTPException(status_code=404, detail="Card not found.")
        new_name = (req.card_name or "").strip() or card["card_name"]
        new_set = (req.set_name or "").strip() or card["set_name"] or ""
        new_num = (req.card_number or "").strip() or card["card_number"] or ""
        _is_lang_locked = bool(card["language_locked"]) if "language_locked" in card.keys() else False
        new_lang = (card["language"] or "") if _is_lang_locked else ((req.language or "").strip() or (card["language"] if "language" in card.keys() else "") or "")
        ts = now_iso()
        has_cert = bool((card["cert_number"] or "").strip())
        applied_mkt = req.price if has_cert else None
        conn.execute(
            """
            UPDATE cards
            SET card_name = ?, set_name = ?, card_number = ?, language = COALESCE(NULLIF(?, ''), language),
                market_value = CASE WHEN ? = 0 THEN NULL ELSE COALESCE(?, market_value) END,
                raw_market_value = COALESCE(?, raw_market_value),
                market_value_source = COALESCE(NULLIF(?, ''), market_value_source),
                market_value_updated_at = ?,
                pricecharting_url = COALESCE(NULLIF(?, ''), pricecharting_url),
                updated_at = ?
            WHERE id = ?
            """,
            (
                new_name,
                new_set,
                new_num,
                new_lang,
                1 if has_cert else 0,
                applied_mkt,
                req.raw_price,
                (req.source or "").strip(),
                ts,
                (req.source_url or "").strip(),
                ts,
                card_id,
            ),
        )
        _download_front_image_if_missing(conn, card, req.matched_image or "")
        conn.commit()
        return {"success": True, "card": get_card(card_id)}
    finally:
        conn.close()

@app.post("/api/cards/{card_id}/fetch-value-url")
def fetch_card_value_from_url(card_id: int, req: PriceChartingUrlRequest):
    pc_url = (req.url or "").strip()
    if not pc_url or not (pc_url.startswith("http://") or pc_url.startswith("https://")):
        raise HTTPException(status_code=400, detail="Please enter a valid PriceCharting or TCGplayer URL.")

    conn = get_db()
    try:
        card = conn.execute(
            """
            SELECT c.*, s.company AS submission_company
            FROM cards c JOIN submissions s ON s.id = c.submission_id
            WHERE c.id = ?
            """,
            (card_id,),
        ).fetchone()
        if not card:
            raise HTTPException(status_code=404, detail="Card not found.")

        if "tcgplayer.com" in pc_url.lower():
            tcg_data = fetch_tcgplayer_product_data(pc_url)
            chosen_price = tcg_data.get("price")
            tcg_name = tcg_data.get("name") or card["card_name"]
            tcg_set = tcg_data.get("set_name") or card["set_name"] or ""
            tcg_num = tcg_data.get("card_number") or card["card_number"] or ""
            _is_lang_locked = bool(card["language_locked"]) if "language_locked" in card.keys() else False
            tcg_lang = (card["language"] or "") if _is_lang_locked else (tcg_data.get("language") or (card["language"] if "language" in card.keys() else "") or "English")
            new_raw = round(chosen_price, 2) if chosen_price is not None else card["raw_market_value"]
            new_src = "TCGplayer" if chosen_price is not None else card["market_value_source"]
            new_at = now_iso() if chosen_price is not None else card["market_value_updated_at"]
            _m_pid = re.search(r"/product/(\d+)", pc_url)
            _pimg = tcg_data.get("image_url") or (f"https://tcgplayer-cdn.tcgplayer.com/product/{_m_pid.group(1)}_in_400x400.jpg" if _m_pid else "")
            if not req.preview:
                _download_front_image_if_missing(conn, card, _pimg)
                conn.execute(
                    """
                    UPDATE cards
                    SET card_name = ?, card_number = ?, set_name = ?, language = COALESCE(NULLIF(?, ''), language),
                        raw_market_value = ?, market_value_source = ?, market_value_updated_at = ?, pricecharting_url = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (tcg_name, tcg_num, tcg_set, tcg_lang, new_raw, new_src, new_at, pc_url, now_iso(), card_id),
                )
                conn.commit()
            msg = (
                f"Found Raw Value & card info on TCGplayer: ${chosen_price:,.2f}"
                if chosen_price is not None
                else "Found card info on TCGplayer (could not auto-read Market Price)."
            )
            return {
                "success": bool(chosen_price is not None or tcg_data.get("name") or tcg_data.get("set_name") or tcg_data.get("card_number")),
                "preview": req.preview,
                "price": None,
                "raw_price": round(chosen_price, 2) if chosen_price is not None else None,
                "source": "TCGplayer",
                "source_url": pc_url,
                "matched_name": tcg_name,
                "matched_set": tcg_set,
                "matched_number": tcg_num,
                "matched_language": tcg_lang,
                "matched_image": _pimg,
                "message": msg,
                "card": None if req.preview else get_card(card_id),
            }

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/126.0.0.0 Safari/537.36"
            )
        }
        html = ""
        final_url = pc_url
        try:
            r = requests.get(pc_url, headers=headers, timeout=12, allow_redirects=True)
            if r.status_code == 200:
                html = r.text
                final_url = r.url
            elif r.status_code in (403, 429):
                final_url, html, _ = fetch_html_with_playwright(pc_url, visible=False, max_wait_s=12)
        except requests.RequestException:
            pass

        if not html:
            return {"success": False, "source_url": pc_url, "message": "Could not reach that PriceCharting link.", "card": get_card(card_id)}

        soup = BeautifulSoup(html, "html.parser")
        exact_prices = {}
        for tr in soup.find_all("tr"):
            cells = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
            if len(cells) == 2:
                key = cells[0].strip().lower()
                m_price = re.search(r"^\s*\$([\d,]+(?:\.\d{2})?)", cells[1])
                if m_price:
                    exact_prices[key] = float(m_price.group(1).replace(",", ""))

        g_low = (card["actual_grade"] or "").strip().lower()
        comp_low = (card["submission_company"] or "").strip().lower()
        priority_keys = ["ungraded"]
        if "black" in g_low and "10" in g_low:
            priority_keys = ["bgs 10 black", "bgs 10", "psa 10"]
        elif "pristine" in g_low and "10" in g_low:
            priority_keys = ["cgc 10 pristine", "cgc 10", "psa 10"] if "cgc" in comp_low else ["bgs 10", "cgc 10 pristine", "psa 10"]
        elif "10" in g_low:
            if "cgc" in comp_low:
                priority_keys = ["cgc 10", "psa 10"]
            elif "beckett" in comp_low or "bgs" in comp_low:
                priority_keys = ["bgs 10", "psa 10"]
            else:
                priority_keys = ["psa 10", "cgc 10", "bgs 10"]
        elif "9.5" in g_low:
            priority_keys = ["grade 9.5", "bgs 9.5", "cgc 9.5"]
        elif "9" in g_low:
            priority_keys = ["grade 9", "psa 9"]
        elif "8.5" in g_low or "8" in g_low:
            priority_keys = ["grade 8", "psa 8"]
        elif "7.5" in g_low or "7" in g_low:
            priority_keys = ["grade 7", "psa 7"]

        chosen_price = None
        matched_label = ""
        for pk in priority_keys:
            if pk in exact_prices:
                chosen_price = exact_prices[pk]
                matched_label = pk.upper()
                break

        pc_name = card["card_name"]
        pc_num = card["card_number"] or ""
        pc_set = card["set_name"] or ""
        title_tag = soup.find("title")
        if title_tag and "|" in title_tag.get_text():
            parts = [pt.strip() for pt in title_tag.get_text().split("|")]
            part0 = parts[0]
            m_num = re.search(r"#([A-Za-z0-9/\-]+)", part0)
            if m_num:
                pc_num = m_num.group(1).strip()
            clean_p0 = re.sub(r"\s*#[A-Za-z0-9/\-]+.*$", "", part0)
            clean_p0 = re.sub(r"\s+Prices\s*$", "", clean_p0, flags=re.I).strip()
            if clean_p0:
                pc_name = clean_p0
            if len(parts) >= 2 and "pokemon" in parts[1].lower():
                pc_set = re.sub(r"^Pokemon\s+", "", parts[1], flags=re.I).strip()

        has_cert_pc = bool((card["cert_number"] or "").strip())
        new_mkt = (round(chosen_price, 2) if chosen_price is not None else card["market_value"]) if has_cert_pc else None
        new_raw_mkt = round(exact_prices["ungraded"], 2) if "ungraded" in exact_prices else card["raw_market_value"]
        new_src = "PriceCharting" if (chosen_price is not None or "ungraded" in exact_prices) else card["market_value_source"]
        new_at = now_iso() if (chosen_price is not None or "ungraded" in exact_prices) else card["market_value_updated_at"]

        if not req.preview:
            conn.execute(
                """
                UPDATE cards
                SET card_name = ?, card_number = ?, set_name = ?,
                    market_value = ?, raw_market_value = ?, market_value_source = ?, market_value_updated_at = ?, pricecharting_url = ?, updated_at = ?
                WHERE id = ?
                """,
                (pc_name, pc_num, pc_set, new_mkt, new_raw_mkt, new_src, new_at, final_url, now_iso(), card_id),
            )
            conn.commit()
        msg = (
            f"Found PriceCharting ({matched_label}): ${chosen_price:,.2f}"
            if (has_cert_pc and chosen_price is not None)
            else (f"Found PriceCharting Ungraded: ${new_raw_mkt:,.2f}" if new_raw_mkt is not None else "Found card info on PriceCharting.")
        )
        return {
            "success": True,
            "preview": req.preview,
            "price": (round(chosen_price, 2) if (has_cert_pc and chosen_price is not None) else None),
            "raw_price": (round(exact_prices["ungraded"], 2) if "ungraded" in exact_prices else None),
            "source": "PriceCharting",
            "source_url": final_url,
            "matched_name": pc_name,
            "matched_set": pc_set,
            "matched_number": pc_num,
            "message": msg,
            "card": None if req.preview else get_card(card_id),
        }
    finally:
        conn.close()


@app.get("/api/brand")
def get_brand_settings():
    conn = get_db()
    try:
        rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
        kv = {r["key"]: r["value"] for r in rows}
        return {
            "brand_name": kv.get("brand_name") or "TCG Grading Vault",
            "brand_subtitle": kv.get("brand_subtitle") or "100% Local Storage • TCG Slab & Profit Tracker",
            "brand_icon": kv.get("brand_icon") or "",
        }
    finally:
        conn.close()


@app.post("/api/brand")
def update_brand_settings(
    brand_name: str = Form("TCG Grading Vault"),
    brand_subtitle: str = Form("100% Local Storage • TCG Slab & Profit Tracker"),
    reset_icon: str = Form("false"),
    icon: Optional[UploadFile] = File(None),
):
    conn = get_db()
    try:
        cur_icon_row = conn.execute("SELECT value FROM app_settings WHERE key = 'brand_icon'").fetchone()
        cur_icon = cur_icon_row["value"] if cur_icon_row else ""

        if reset_icon.lower() == "true":
            delete_upload_if_local(cur_icon)
            cur_icon = ""
        elif icon and icon.filename:
            raw_bytes = icon.file.read()
            if raw_bytes:
                delete_upload_if_local(cur_icon)
                filename = f"brand_icon_{uuid.uuid4().hex[:8]}.webp"
                dest = BRAND_UPLOADS_DIR / filename
                try:
                    with Image.open(io.BytesIO(raw_bytes)) as im:
                        im = ImageOps.exif_transpose(im)
                        if im.mode not in ("RGB", "RGBA"):
                            im = im.convert("RGBA")
                        im.thumbnail((256, 256), Image.Resampling.LANCZOS)
                        im.save(dest, format="WEBP", quality=90)
                    cur_icon = f"brand/{filename}"
                except Exception:
                    ext = Path(icon.filename).suffix.lower() or ".png"
                    fb_name = f"brand_icon_{uuid.uuid4().hex[:8]}{ext}"
                    (BRAND_UPLOADS_DIR / fb_name).write_bytes(raw_bytes)
                    cur_icon = f"brand/{fb_name}"

        for k, v in [
            ("brand_name", brand_name.strip() or "TCG Grading Vault"),
            ("brand_subtitle", brand_subtitle.strip() or "100% Local Storage • TCG Slab & Profit Tracker"),
            ("brand_icon", cur_icon),
        ]:
            conn.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (k, v),
            )
        conn.commit()
        return get_brand_settings()
    finally:
        conn.close()


KNOWN_FULL_SETS = [
    "Prismatic Evolutions", "Surging Sparks", "Stellar Crown", "Shrouded Fable",
    "Twilight Masquerade", "Temporal Forces", "Paldean Fates", "Paradox Rift",
    "Obsidian Flames", "Paldea Evolved", "Scarlet & Violet", "Journey Together",
    "Destined Rivals", "Perfect Order", "Crown Zenith", "Silver Tempest",
    "Lost Origin", "Astral Radiance", "Brilliant Stars", "Fusion Strike",
    "Evolving Skies", "Chilling Reign", "Battle Styles", "Sword & Shield",
    "Hidden Fates", "Shining Fates", "Celebrations", "Pokemon 151", "151",
    "Terastal Festival ex", "Terastal Festival", "VSTAR Universe", "Shiny Treasure ex",
    "Shiny Treasure", "VMAX Climax", "Eevee Heroes", "Base Set", "Jungle", "Fossil",
    "Team Rocket", "Neo Genesis", "Mega Evolution Promo", "Black Star Promo",
    "Ascended Heroes", "Phantasmal Flames", "30th Celebration",
    "Gem Pack Vol. 4", "Gem Pack Vol.4", "Gem Pack Volume 4", "Gem Pack Vol4",
    "Islands Await You", "Scarlet & Violet 151",
]


def _normalize_csv_language(lang_raw: str, set_name: str = "", variant: str = "") -> str:
    l = re.sub(r"\s+", " ", (lang_raw or "").strip())
    low = l.lower()
    ctx = f"{set_name} {variant}".lower()
    if not low:
        return ""
    if "traditional" in low or ("chinese" in low and "traditional" in ctx):
        return "Chinese (Traditional)"
    if "simplified" in low or low == "chinese":
        return "Chinese (Simplified)"
    for canon in ("English", "Japanese", "Korean", "Indonesian", "Thai", "German", "French", "Spanish", "Italian", "Portuguese"):
        if canon.lower() == low:
            return canon
    return l


def _parse_fanatics_collectr_row(row: dict) -> dict:
    """Parse a row from Fanatics / Collectr export CSV (Card Name, Set Name, Collector Number, Language, Grading Company, Grade, Cert Number). Purchase Price is intentionally ignored."""
    card_name = (row.get("card name") or row.get("cardname") or "").strip()
    set_name = (row.get("set name") or row.get("setname") or "").strip()
    card_number = (row.get("collector number") or row.get("collectornumber") or row.get("card number") or row.get("cardnumber") or "").strip()
    lang_raw = (row.get("language") or "").strip()
    language = _normalize_csv_language(lang_raw, set_name, row.get("variant") or "")
    grader_raw = (row.get("grading company") or row.get("gradingcompany") or "").strip().upper()
    grader = "Beckett" if grader_raw in ("BGS", "BECKETT") else grader_raw
    grade_raw = (row.get("grade") or "").strip()
    if "pristine" in grade_raw.lower():
        grade = "Pristine 10"
    elif "black" in grade_raw.lower():
        grade = "Black Label 10"
    else:
        mg = re.search(r"(10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)", grade_raw)
        grade = mg.group(1) if mg else grade_raw
    cert = extract_cert_number(row.get("cert number") or row.get("certnumber") or "")
    qty_raw = (row.get("quantity") or "1").strip()
    try:
        qty = max(1, min(100, int(float(qty_raw))))
    except ValueError:
        qty = 1
    return {
        "card_name": card_name,
        "year": "",
        "set_name": set_name,
        "card_number": card_number,
        "language": language,
        "grader": grader,
        "grade": grade,
        "cert_number": cert,
        "quantity": qty,
    }


def parse_fanatics_csv_title(title: str) -> dict:
    t = re.sub(r"\s+", " ", (title or "")).strip()
    out = {"year": "", "language": "", "set_name": "", "card_name": t, "card_number": "", "grader": "", "grade": ""}
    if not t:
        return out

    m_yr = re.search(r"\b(199\d|20[0-3]\d)\b", t)
    if m_yr:
        out["year"] = m_yr.group(1)

    for pat, label in (
        (r"\bTraditional\s+Chinese\b", "Chinese (Traditional)"),
        (r"\bSimplified\s+Chinese\b", "Chinese (Simplified)"),
        (r"\bJapanese\b", "Japanese"),
        (r"\bEnglish\b", "English"),
        (r"\bKorean\b", "Korean"),
        (r"\bIndonesian\b", "Indonesian"),
        (r"\bThai\b", "Thai"),
        (r"\bGerman\b", "German"),
        (r"\bFrench\b", "French"),
        (r"\bSpanish\b", "Spanish"),
        (r"\bItalian\b", "Italian"),
        (r"\bPortuguese\b", "Portuguese"),
    ):
        if re.search(pat, t, re.I):
            out["language"] = label
            break

    m_cn = re.search(r"#([A-Za-z0-9/\-]+)", t)
    if m_cn:
        out["card_number"] = m_cn.group(1)
    else:
        m_cn2 = re.search(r"\b(\d{1,3}/\d{1,3}|(?:TG|GG|SV|SWSH|SM|XY|BW)\d{1,4})\b", t, re.I)
        if m_cn2:
            out["card_number"] = m_cn2.group(1)

    m_g = re.search(r"\b(PSA|CGC|BGS|Beckett|TAG)\s*(Pristine\s*10|Black\s*Label\s*10|Gem\s*Mint\s*10|10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)\b", t, re.I)
    if m_g:
        g_comp = m_g.group(1).upper()
        out["grader"] = "Beckett" if g_comp in ("BGS", "BECKETT") else g_comp
        g_raw = m_g.group(2).strip()
        if "pristine" in g_raw.lower():
            out["grade"] = "Pristine 10"
        elif "black" in g_raw.lower():
            out["grade"] = "Black Label 10"
        else:
            m_n = re.search(r"(10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)", g_raw)
            out["grade"] = m_n.group(1) if m_n else g_raw

    out["set_name"] = expand_set_name("", t)
    if not out["set_name"]:
        t_low = t.lower()
        for full_set in sorted(set(KNOWN_FULL_SETS + list(SET_ABBREVIATIONS.values())), key=len, reverse=True):
            if full_set.lower() in t_low:
                out["set_name"] = full_set
                break

    clean = t
    if out["year"]:
        clean = re.sub(rf"^\s*{re.escape(out['year'])}\s+", "", clean)
    clean = re.sub(r"\b(?:Pokemon|TCG|Japanese|English|Chinese|Korean|German|French|Spanish|Italian|Portuguese)\b", "", clean, flags=re.I)
    clean = re.sub(r"\b(?:PSA|CGC|BGS|Beckett)\s*(?:Pristine|Black\s*Label|Gem\s*Mint)?\s*(?:10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)\b.*$", "", clean, flags=re.I)
    clean = re.sub(r"\s+", " ", clean).strip(" -|•")
    if out["language"] and out["language"].lower() != "english" and out["language"].lower() not in clean.lower():
        clean = f"{clean} ({out['language']})"
    if clean:
        out["card_name"] = clean
    return out


@app.post("/api/submissions/{sub_id}/import-fanatics-csv")
async def import_fanatics_csv(sub_id: int, file: UploadFile = File(...)):
    import csv as py_csv
    conn = get_db()
    try:
        sub = conn.execute("SELECT * FROM submissions WHERE id = ?", (sub_id,)).fetchone()
        if not sub:
            raise HTTPException(status_code=404, detail="Submission not found.")

        raw_bytes = await file.read()
        text = raw_bytes.decode("utf-8-sig", errors="replace")
        reader = py_csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise HTTPException(status_code=400, detail="CSV file appears empty.")

        existing_cards = [dict(r) for r in conn.execute("SELECT * FROM cards WHERE submission_id = ?", (sub_id,)).fetchall()]
        matched_ids = set()
        updated_count = 0
        created_count = 0
        total_rows = 0

        hdrs_low = {(h or "").strip().lower() for h in (reader.fieldnames or [])}
        is_collectr_csv = ("card name" in hdrs_low and ("collector number" in hdrs_low or "set name" in hdrs_low))

        for raw_row in reader:
            row_lc = {(k or "").strip().lower(): (v or "").strip() for k, v in raw_row.items() if k is not None}
            row = {re.sub(r"[^a-z0-9]", "", (k or "").lower()): (v or "").strip() for k, v in raw_row.items() if k is not None}
            if is_collectr_csv:
                c_parsed = _parse_fanatics_collectr_row(row_lc)
                title = c_parsed["card_name"]
                grade_col = c_parsed["grade"]
                cert_col = c_parsed["cert_number"]
                curated_col = ""
                mkt_raw = ""
                link_col = ""
                pop_col = ""
                if not any([title, grade_col, cert_col]):
                    continue
                total_rows += 1
                parsed = {
                    "year": "",
                    "language": c_parsed["language"],
                    "set_name": c_parsed["set_name"],
                    "card_name": c_parsed["card_name"],
                    "card_number": c_parsed["card_number"],
                    "grader": c_parsed["grader"],
                    "grade": c_parsed["grade"],
                }
                final_grade = c_parsed["grade"]
            else:
                title = row.get("title", "") or row.get("card", "") or row.get("name", "") or row.get("cardname", "")
                grade_col = row.get("grade", "") or row.get("finalgrade", "")
                cert_raw = (
                    row.get("certnumber", "") or row.get("certno", "") or row.get("cert", "")
                    or row.get("certificatenumber", "") or row.get("certificationnumber", "") or row.get("certid", "")
                )
                cert_col = extract_cert_number(cert_raw)
                curated_col = row.get("curateddate", "") or row.get("datecurated", "") or row.get("curated", "")
                mkt_raw = row.get("marketvalue", "") or row.get("estimatedvalue", "") or row.get("value", "")
                link_col = row.get("url", "") or row.get("link", "") or row.get("itemurl", "") or row.get("listingurl", "") or row.get("fanaticsurl", "")
                pop_col = re.sub(r"^pop\s*", "", (row.get("pop", "") or row.get("population", "") or row.get("popreport", "")), flags=re.I).strip()
                if not any([title, grade_col, cert_col, curated_col, mkt_raw]):
                    continue
                total_rows += 1

                parsed = parse_fanatics_csv_title(title)
                final_grade = grade_col or parsed["grade"]
            if "pristine" in title.lower() and "10" in (final_grade or title):
                final_grade = "Pristine 10"
            elif "black label" in title.lower() and "10" in (final_grade or title):
                final_grade = "Black Label 10"
            elif final_grade and "pristine" in final_grade.lower() and "10" in final_grade:
                final_grade = "Pristine 10"
            elif final_grade:
                mg = re.search(r"(10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)", final_grade)
                if mg and "black" not in final_grade.lower():
                    final_grade = mg.group(1)

            mkt_val = None
            if mkt_raw:
                cleaned_m = re.sub(r"[^0-9.]", "", mkt_raw)
                if cleaned_m:
                    try:
                        mkt_val = round(float(cleaned_m), 2)
                    except ValueError:
                        mkt_val = None

            curated_norm = curated_col
            if curated_col:
                for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%Y/%m/%d", "%b %d, %Y"):
                    try:
                        curated_norm = datetime.strptime(curated_col.strip(), fmt).strftime("%Y-%m-%d")
                        break
                    except ValueError:
                        pass

            best_card = None
            best_score = -1
            row_tokens = set(re.findall(r"[a-z0-9]{3,}", title.lower()))
            for c in existing_cards:
                if c["id"] in matched_ids:
                    continue
                if cert_col and (c.get("cert_number") or "").strip() == cert_col:
                    best_card = c
                    best_score = 1000
                    break
                sc = 0
                c_num = (c.get("card_number") or "").split("/")[0].lstrip("0").lower()
                p_num = (parsed["card_number"] or "").split("/")[0].lstrip("0").lower()
                if c_num and p_num and c_num == p_num:
                    sc += 40
                c_tokens = set(re.findall(r"[a-z0-9]{3,}", f"{c.get('card_name','')} {c.get('set_name','')}".lower()))
                sc += len(row_tokens & c_tokens) * 15
                c_name_low = (c.get("card_name") or "").strip().lower()
                if len(c_name_low) >= 4 and c_name_low in title.lower():
                    sc += 25
                if cert_col and not (c.get("cert_number") or "").strip():
                    sc += 15
                if sc > best_score and sc >= 20:
                    best_score = sc
                    best_card = c

            company = parsed["grader"] or sub["company"]
            cert_url = build_cert_url(company, cert_col) if cert_col else ""

            if best_card:
                matched_ids.add(best_card["id"])
                new_status = resolve_card_status(
                    best_card["status"], best_card["sold_price"], cert_col or best_card["cert_number"], final_grade or best_card["actual_grade"], best_card["fanatics_url"]
                )
                conn.execute(
                    """
                    UPDATE cards
                    SET card_name = ?, card_year = ?, set_name = ?, card_number = ?,
                        language = CASE WHEN COALESCE(language_locked, 0) = 0 AND NULLIF(?, '') IS NOT NULL THEN ? ELSE language END,
                        actual_grade = ?, cert_number = ?, cert_lookup_url = ?,
                        fanatics_url = COALESCE(NULLIF(?, ''), fanatics_url),
                        pop_report = COALESCE(NULLIF(?, ''), pop_report),
                        curated_date = ?, market_value = COALESCE(?, market_value),
                        market_value_source = CASE WHEN ? IS NOT NULL THEN 'Fanatics CSV' ELSE market_value_source END,
                        market_value_updated_at = CASE WHEN ? IS NOT NULL THEN ? ELSE market_value_updated_at END,
                        status = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        parsed["card_name"] or best_card["card_name"],
                        parsed["year"] or best_card["card_year"] or "",
                        parsed["set_name"] or best_card["set_name"] or "",
                        parsed["card_number"] or best_card["card_number"] or "",
                        parsed.get("language") or "",
                        parsed.get("language") or "",
                        final_grade or best_card["actual_grade"] or "",
                        cert_col or best_card["cert_number"] or "",
                        cert_url or best_card["cert_lookup_url"] or "",
                        link_col,
                        pop_col,
                        curated_norm or best_card.get("curated_date") or "",
                        mkt_val,
                        mkt_val,
                        mkt_val,
                        now_iso(),
                        new_status,
                        now_iso(),
                        best_card["id"],
                    ),
                )
                updated_count += 1
            else:
                ts = now_iso()
                new_status = resolve_card_status("In Grading", None, cert_col, final_grade, "")
                conn.execute(
                    """
                    INSERT INTO cards (
                        submission_id, card_name, card_year, set_name, card_number, language,
                        cert_number, cert_lookup_url, fanatics_url, actual_grade, curated_date,
                        market_value, market_value_source, market_value_updated_at,
                        status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sub_id,
                        parsed["card_name"] or title or "Imported Card",
                        parsed["year"],
                        parsed["set_name"],
                        parsed["card_number"],
                        parsed.get("language") or "",
                        cert_col,
                        cert_url,
                        link_col,
                        final_grade,
                        curated_norm,
                        mkt_val,
                        "Fanatics CSV" if mkt_val is not None else "",
                        ts if mkt_val is not None else "",
                        new_status,
                        ts,
                        ts,
                    ),
                )
                created_count += 1

        conn.commit()
        return {
            "updated_count": updated_count,
            "created_count": created_count,
            "total_rows": total_rows,
            "message": f"Fanatics CSV imported: {updated_count} cards updated, {created_count} added.",
        }
    finally:
        conn.close()


def _extract_text_from_any_doc(raw_bytes: bytes, filename: str) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext == ".pdf":
        pdf_text = ""
        had_reader = False
        try:
            from pypdf import PdfReader
            had_reader = True
            reader = PdfReader(io.BytesIO(raw_bytes))
            pdf_text = "\n".join((page.extract_text() or "") for page in reader.pages)
        except ImportError:
            pass
        except Exception:
            pass
        if not pdf_text.strip():
            try:
                import pdfplumber
                had_reader = True
                with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
                    pdf_text = "\n".join((p.extract_text() or "") for p in pdf.pages)
            except ImportError:
                pass
            except Exception:
                pass
        if not had_reader:
            raise HTTPException(status_code=400, detail="PDF support requires pypdf or pdfplumber. Run: pip install pypdf pdfplumber")
        if not pdf_text.strip():
            raise HTTPException(status_code=400, detail="No readable text found in that PDF (it may be a scanned image PDF).")
        return pdf_text
    if ext in (".xlsx", ".xlsm") and openpyxl is not None:
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
        lines = []
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                vals = [str(c).strip() for c in row if c is not None and str(c).strip()]
                if vals:
                    lines.append(" | ".join(vals))
        return "\n".join(lines)
    if ext == ".docx":
        try:
            import zipfile as _zf, xml.etree.ElementTree as _ET
            with _zf.ZipFile(io.BytesIO(raw_bytes)) as z:
                xml_bytes = z.read("word/document.xml")
            root = _ET.fromstring(xml_bytes)
            return "\n".join(el.text.strip() for el in root.iter() if el.text and el.text.strip())
        except Exception:
            pass
    if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff"):
        try:
            import pytesseract
            im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw_bytes)))
            im = ImageOps.grayscale(im)
            return pytesseract.image_to_string(im) or ""
        except Exception:
            return ""
    return raw_bytes.decode("utf-8-sig", errors="ignore")


def _normalize_psa_grade_text(grade_str: str) -> str:
    g = (grade_str or "").strip()
    if not g:
        return ""
    m = re.search(r"(\d+(?:\.\d+)?)", g)
    return m.group(1) if m else g


def _parse_card_description_line(desc: str) -> dict:
    raw = re.sub(r"\s+", " ", (desc or "").strip())
    raw = re.sub(r"^\$?\d+\.\d{2}\s+", "", raw).strip()
    grade = ""
    m_gr = re.search(r"[-–]\s*(PSA|BGS|CGC|TAG)\s+(\d+(?:\.\d+)?(?:\s+PRISTINE|\s+BLACK\s+LABEL)?)\s*$", raw, re.I)
    if m_gr:
        grade = m_gr.group(2).strip()
        raw = raw[:m_gr.start()].strip()
    year = ""
    m_yr = re.match(r"^(19\d{2}|20\d{2})\s+(.+)$", raw)
    if m_yr:
        year = m_yr.group(1)
        raw = m_yr.group(2).strip()
    card_num = ""
    set_name = ""
    card_name = raw
    # Split around card number token (e.g., "#160 Pikachu SEC" or "038 CHARMANDER FIRST PARTNER...")
    m_split = re.search(r"^(.*?)\s+(?:#)?(\d{1,4}(?:/\d{1,4})?)\s+(.+)$", raw)
    if m_split:
        prefix, card_num, suffix = m_split.group(1).strip(), m_split.group(2).strip(), m_split.group(3).strip()
        set_name = re.sub(r"^(?:POKEMON|ONE PIECE|LORCANA|MTG|DRAGON BALL)\s+(?:TCG\s+)?", "", prefix, flags=re.I).strip()
        # Clean GameStop trailing collection noise if all-caps
        clean_suf = re.sub(r"\b(?:FIRST PARTNER ILLUSTRATION COLLECTION SERIES \d+|ILLUSTRATION RARE|SPECIAL ILLUSTRATION RARE|CELEBRATIONS ELITE TRAINER BOX|FULL ART/)\b", "", suffix, flags=re.I).strip(" -/")
        if clean_suf:
            card_name = clean_suf.title() if suffix.isupper() else clean_suf
        else:
            card_name = suffix.title() if suffix.isupper() else suffix
    return {"card_name": card_name, "card_year": year, "set_name": set_name, "card_number": card_num, "actual_grade": grade}


def _parse_psa_submission_form_pdf(text: str, raw_bytes: bytes = b"") -> dict | None:
    """
    Parses a mailed-in PSA Submission Form PDF (e.g., psasub_copy.pdf).
    - Deduplicates PSA Copy #1 vs PSA Copy #2 / Customer Copy.
    - Extracts Submission #, Service Level / Grading Fee, and Insured Return Shipping.
    - Handles optional SPEC # and "TCG CARDS" columns between LN#/QTY and YEAR/DESCRIPTION.
    - Extracts clean Pokemon card_name and card_number (when present), expanding Qty > 1.
    """
    low_all = text.lower()
    is_psa_sub = (
        ("psa copy" in low_all or "psa submission form" in low_all or "submission" in low_all)
        and any(k in low_all for k in ("declared value", "max ins. value", "service level fee", "grading fee", "insured return shipping", "return shipping", "psa copy #"))
    )
    if not is_psa_sub:
        return None

    # Truncate ONLY at explicit Copy #2 / Customer Copy (after Copy #1)
    lines_raw = [ln.strip() for ln in text.splitlines() if ln.strip()]
    dedup_lines: list[str] = []
    seen_copy1 = False
    for ln in lines_raw:
        low_ln = ln.lower()
        if re.search(r"\bpsa\s*copy\s*#?\s*1\b", low_ln):
            seen_copy1 = True
        if re.search(r"\bpsa\s*copy\s*#?\s*2\b|\bcopy\s*#\s*2\b", low_ln):
            break
        if seen_copy1 and re.search(r"\bcustomer\s*copy\b", low_ln):
            break
        dedup_lines.append(ln)

    sub_num = ""
    total_grading = 0.0
    total_shipping = 0.0
    for i, ln in enumerate(dedup_lines):
        low_ln = ln.lower()
        if not sub_num:
            m_sub = re.search(r"submission\s*(?:#|no\.?|number)?\s*[:#]?\s*(\d{6,12})", ln, re.I)
            if m_sub:
                sub_num = m_sub.group(1)
            elif low_ln in ("submission #", "submission#") and i + 1 < len(dedup_lines) and re.fullmatch(r"\d{6,12}", dedup_lines[i + 1]):
                sub_num = dedup_lines[i + 1]
        m_money = re.findall(r"\$\s*(\d+(?:,\d{3})*(?:\.\d{2})?)", ln)
        if not m_money:
            continue
        amt = float(m_money[-1].replace(",", ""))
        if any(k in low_ln for k in ("service level fee", "grading fee", "grading fees", "total grading", "service fee", "grading subtotal")):
            if amt > total_grading:
                total_grading = amt
        elif any(k in low_ln for k in ("insured return shipping", "return shipping", "shipping & handling", "shipping and handling", "shipping fee", "shipping cost", "postage", "shipping")):
            if "free" not in low_ln and "carrier" not in low_ln and amt > total_shipping:
                total_shipping = amt

    def _clean_psa_row_to_cards(desc_text: str, qty: int = 1) -> list[dict]:
        # Strip trailing "$1" / "$1.00" max ins / declared value
        clean_desc = re.sub(r"\s+\$\s*\d+(?:,\d{3})*(?:\.\d{2})?\s*$", "", desc_text).strip()
        # Fix PDF wrap concatenation like "024ALOMOMOLA" or "FLARE065" -> "024 ALOMOMOLA", "FLARE 065"
        clean_desc = re.sub(r"(\d{2,4})([A-Z]{2,})", r"\1 \2", clean_desc)
        clean_desc = re.sub(r"([A-Z]{3,})(\d{2,4})\b", r"\1 \2", clean_desc)
        clean_desc = re.sub(r"\s+", " ", clean_desc).strip()
        if len(clean_desc) < 5:
            return []

        # Extract year
        c_yr = ""
        m_yr = re.match(r"^(19\d{2}|20\d{2})\s+(.+)$", clean_desc)
        body = clean_desc
        if m_yr:
            c_yr = m_yr.group(1)
            body = m_yr.group(2).strip()

        c_num = ""
        c_set = ""
        c_lang = ""
        if re.search(r"\b(?:EN-|ENGLISH)\b", body, re.I):
            c_lang = "English"
        elif re.search(r"\b(?:JP-|JPN|JAPANESE)\b", body, re.I):
            c_lang = "Japanese"
        c_name = body
        # Match card number token (e.g., "036", "GG05", "GG30", "TG01", "SV012", "123/198") followed by Pokemon name
        m_split = re.search(r"^(.*?)\s+(?:#)?((?:GG|TG|SV|SWSH|SM|XY|BW)?\d{1,4}(?:/\d{1,4})?)\s+(.+)$", body, re.I)
        if m_split:
            raw_set = m_split.group(1).strip()
            raw_set = re.sub(r"^POKEMON\s+", "", raw_set, flags=re.I).strip()
            raw_set = re.sub(r"^(?:[A-Z0-9]{2,5}\s+)?(?:EN|JP|JPN|CN|KR|ID|TH|FR|DE|ES|IT|PT)-\s*", "", raw_set, flags=re.I).strip()
            raw_set = re.sub(r"^SWORD AND SHIELD(?=CROWN|EVOLVING|BRILLIANT|LOST|SILVER|FUSION|CHILLING|ASTRAL|BATTLE|SHINING|CELEBRATIONS)", "Sword & Shield ", raw_set, flags=re.I).strip()
            raw_set = re.sub(r"\s+", " ", raw_set).strip(" -/")
            if raw_set and len(raw_set) >= 3:
                c_set = raw_set.title() if raw_set.isupper() else raw_set
            c_num = m_split.group(2).strip().upper()
            raw_after = m_split.group(3).strip()
            # Clean "FULL ART/LAPRAS" -> "Lapras", and GameStop/box noise
            raw_after = re.sub(r"^FULL\s+ART/", "", raw_after, flags=re.I).strip()
            raw_after = re.sub(r"\b(?:FIRST PARTNER ILLUSTRATION COLLECTION SERIES \d+|TECH STICKER COLLECTION|MEGA KANGASKHAN EX BOX|TEAM ROCKET'S MEWTWO EX BOX|CROWN ZENITH TIN)\b", "", raw_after, flags=re.I).strip(" -/")
            c_name = raw_after.title() if raw_after.isupper() else raw_after
        else:
            # No card number (e.g., "POKEMON MY FIRST BATTLE-BULBASAUR DECK BASIC GRASS ENERGY")
            if "MY FIRST BATTLE" in body.upper():
                c_set = "My First Battle"
            m_deck = re.search(r"\bDECK\s+(.+)$", body, re.I)
            if m_deck:
                nm = m_deck.group(1).strip()
                c_name = nm.title() if nm.isupper() else nm
            else:
                parsed = _parse_card_description_line(clean_desc)
                c_name = parsed["card_name"] or body
                c_num = parsed["card_number"]

        out = []
        for _ in range(max(1, min(50, qty))):
            out.append({
                "card_name": c_name,
                "card_year": c_yr,
                "set_name": c_set,
                "card_number": c_num,
                "language": c_lang,
                "actual_grade": "",
                "cert_number": "",
                "psa_images_zip_url": "",
                "market_value": None,
                "curated_date": "",
            })
        return out

    # Parse text rows: "<LN#> <QTY> [<SPEC#>] [TCG CARDS] <YEAR> <DESCRIPTION...>"
    # Multi-line descriptions wrap onto next lines until "$<num>" or next "<LN#> <QTY> ..."
    skip_prefixes = (
        "psa submission", "psa copy", "psa item list", "customer #", "submission #",
        "form expires", "ln#", "grand total", "i have read", "form. if items",
        "authentication, grading", "system.", "return shipping", "payment details",
        "order details", "submission summary", "psa use only",
    )
    row_start_re = re.compile(
        r"^(\d{1,3})\s+(\d{1,2})\s+(?:[A-Z0-9]{6,14}\s+)?(?:TCG\s+CARDS\s+)?((?:19|20)\d{2}\b.*)$",
        re.I,
    )
    merged_rows: list[tuple[int, int, str]] = []
    cur_ln = 0
    cur_qty = 1
    cur_buf: list[str] = []
    seen_ln_nums: set[int] = set()

    for ln in dedup_lines:
        low_ln = ln.lower()
        if any(low_ln.startswith(sp) for sp in skip_prefixes):
            if cur_buf:
                merged_rows.append((cur_ln, cur_qty, " ".join(cur_buf)))
                cur_buf = []
            continue
        m_row = row_start_re.match(ln)
        if m_row:
            ln_num = int(m_row.group(1))
            if ln_num == 1 and len(seen_ln_nums) >= 3:
                break
            seen_ln_nums.add(ln_num)
            if cur_buf:
                merged_rows.append((cur_ln, cur_qty, " ".join(cur_buf)))
            cur_ln = ln_num
            cur_qty = int(m_row.group(2))
            cur_buf = [m_row.group(3).strip()]
            if re.search(r"\$\s*\d+(?:,\d{3})*(?:\.\d{2})?\s*$", ln):
                merged_rows.append((cur_ln, cur_qty, " ".join(cur_buf)))
                cur_buf = []
        elif cur_buf:
            cur_buf.append(ln)
            if re.search(r"\$\s*\d+(?:,\d{3})*(?:\.\d{2})?\s*$", ln):
                merged_rows.append((cur_ln, cur_qty, " ".join(cur_buf)))
                cur_buf = []

    if cur_buf:
        merged_rows.append((cur_ln, cur_qty, " ".join(cur_buf)))

    cards_out: list[dict] = []
    for _, qty_v, row_txt in merged_rows:
        cards_out.extend(_clean_psa_row_to_cards(row_txt, qty_v))

    if not cards_out:
        return None
    return {
        "format_detected": "PSA Submission Form PDF",
        "cards": cards_out,
        "has_rich_data": True,
        "submission_number": sub_num,
        "total_grading_fee": round(total_grading, 2),
        "total_shipping_cost": round(total_shipping, 2),
    }


def parse_smart_submission_doc(raw_bytes: bytes, filename: str, company: str) -> dict:
    text = _extract_text_from_any_doc(raw_bytes, filename)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    # 0. Guard against eBay Paid & Shipped CSVs
    if any(("Order Number" in ln and "Item Title" in ln and "Sold For" in ln) or ("Listing title" in ln and "eBay item ID" in ln and "Net sales" in ln) for ln in lines[:25]):
        raise HTTPException(
            status_code=400,
            detail="This is an eBay Paid & Shipped CSV — please use the '🧾 eBay Sales' button in the top bar instead.",
        )

    # 0a. Check for Fanatics / Collectr Export CSV ("Card Name", "Set Name", "Collector Number")
    if lines and "card name" in lines[0].lower() and ("collector number" in lines[0].lower() or "set name" in lines[0].lower()):
        reader = csv.DictReader(io.StringIO(text))
        cards_out = []
        for raw_row in reader:
            row_lc = {(k or "").strip().lower(): (v or "").strip() for k, v in raw_row.items() if k is not None}
            c_parsed = _parse_fanatics_collectr_row(row_lc)
            if not any([c_parsed["card_name"], c_parsed["cert_number"], c_parsed["set_name"]]):
                continue
            for _ in range(c_parsed["quantity"]):
                cards_out.append({
                    "card_name": c_parsed["card_name"] or f"{company} Cert #{c_parsed['cert_number']}",
                    "card_year": "",
                    "set_name": c_parsed["set_name"],
                    "card_number": c_parsed["card_number"],
                    "language": c_parsed["language"],
                    "actual_grade": c_parsed["grade"],
                    "cert_number": c_parsed["cert_number"],
                    "psa_images_zip_url": "",
                    "market_value": None,
                    "curated_date": "",
                })
        if cards_out:
            return {"format_detected": "Fanatics Collectr CSV", "cards": cards_out, "has_rich_data": True}

    # 0b. Check for Fanatics Collect CSV ("Title" and "CertNumber")
    if lines and "title" in lines[0].lower() and "certnumber" in lines[0].lower():
        reader = csv.DictReader(io.StringIO(text))
        cards_out = []
        for row in reader:
            cert = extract_cert_number(row.get("CertNumber") or "")
            title = (row.get("Title") or "").strip()
            grade_raw = (row.get("Grade") or "").strip()
            m_gr = re.search(r"(\d+(?:\.\d+)?)", grade_raw)
            grade = m_gr.group(1) if m_gr else grade_raw
            cur_date = (row.get("Curated Date") or "").strip()
            mv_raw = (row.get("Market Value") or "").strip()
            mv = parse_opt_float(mv_raw)
            if not cert and not title:
                continue
            parsed = _parse_card_description_line(title)
            cards_out.append({
                "card_name": parsed["card_name"] or title or f"{company} Cert #{cert}",
                "card_year": parsed["card_year"],
                "set_name": "",
                "card_number": parsed["card_number"],
                "actual_grade": grade or parsed["actual_grade"],
                "cert_number": cert,
                "psa_images_zip_url": "",
                "market_value": mv,
                "curated_date": cur_date,
            })
        if cards_out:
            return {"format_detected": "Fanatics Collect CSV", "cards": cards_out, "has_rich_data": True}

    # 1. Check for PSA Order CSV ("Cert #" and "Description")
    if lines and ("cert #" in lines[0].lower() or "cert#" in lines[0].lower()) and "description" in lines[0].lower():
        reader = csv.DictReader(io.StringIO(text))
        cards_out = []
        for row in reader:
            cert = extract_cert_number(row.get("Cert #") or row.get("Cert#") or "")
            desc = (row.get("Description") or "").strip()
            grade = _normalize_psa_grade_text(row.get("Grade") or "")
            img_zip = (row.get("Images") or "").strip()
            if not cert and not desc:
                continue
            parsed = _parse_card_description_line(desc)
            cards_out.append({
                "card_name": parsed["card_name"] or f"{company} Cert #{cert}",
                "card_year": parsed["card_year"],
                "set_name": "",
                "card_number": parsed["card_number"],
                "actual_grade": grade or parsed["actual_grade"],
                "cert_number": cert,
                "psa_images_zip_url": img_zip,
                "market_value": None,
                "curated_date": "",
            })
        if cards_out:
            return {"format_detected": "PSA Order CSV", "cards": cards_out, "has_rich_data": True}

    # 1a. Check for PSA Submission Form PDF (mailed-in submission with Copy #1/#2 + fees)
    if Path(filename or "").suffix.lower() == ".pdf":
        psa_form = _parse_psa_submission_form_pdf(text, raw_bytes)
        if psa_form:
            return psa_form

    # 1b. Check for Beckett (BGS) single-line OR multi-line PDF Card Listing
    bgs_cards = []
    # First: single-line tab/space-separated ("20644075\t2023 Pokemon ...\t9.5")
    for ln in lines:
        m_bgs = re.match(r"^(\d{6,12})[\t ]+(.{10,}?)[\t ]+(\d+(?:\.\d+)?(?:\s*(?:BLACK|PRISTINE))?)\s*$", ln, re.I)
        if m_bgs:
            cert_b, title_b, grade_b = m_bgs.group(1).strip(), m_bgs.group(2).strip(), m_bgs.group(3).strip()
            parsed = _parse_card_description_line(title_b)
            bgs_cards.append({
                "card_name": parsed["card_name"] or title_b,
                "card_year": parsed["card_year"],
                "set_name": "",
                "card_number": parsed["card_number"],
                "actual_grade": grade_b or parsed["actual_grade"],
                "cert_number": cert_b,
                "psa_images_zip_url": "",
                "market_value": None,
                "curated_date": "",
            })
    if bgs_cards:
        return {"format_detected": "Beckett (BGS) Card Listing", "cards": bgs_cards, "has_rich_data": True}

    # Second: multi-line Beckett PDF ("Card Listing" -> "Graded Serial No. Title Final Grade Actions")
    if any("graded serial no" in ln.lower() for ln in lines):
        in_listing = False
        cur_cert = ""
        cur_desc_parts = []
        for ln in lines:
            low = ln.lower().strip()
            if "graded serial no" in low:
                in_listing = True
                continue
            if not in_listing:
                continue
            if low.startswith(("submit", "logout", "beckett.com", "yes, sign", "sign up")):
                break
            if low in ("view pop report", "actions"):
                continue
            m_start = re.match(r"^(\d{6,12})\s+(.+)$", ln)
            if m_start and not cur_cert:
                cur_cert = m_start.group(1).strip()
                cur_desc_parts = [m_start.group(2).strip()]
                continue
            if cur_cert:
                if re.fullmatch(r"\d+(?:\.\d+)?", ln.strip()):
                    desc_full = " ".join(cur_desc_parts).strip()
                    parsed = _parse_card_description_line(desc_full)
                    bgs_cards.append({
                        "card_name": parsed["card_name"] or desc_full,
                        "card_year": parsed["card_year"],
                        "set_name": "",
                        "card_number": parsed["card_number"],
                        "actual_grade": ln.strip(),
                        "cert_number": cur_cert,
                        "psa_images_zip_url": "",
                        "market_value": None,
                        "curated_date": "",
                    })
                    cur_cert = ""
                    cur_desc_parts = []
                else:
                    cur_desc_parts.append(ln.strip())
        if bgs_cards:
            return {"format_detected": "Beckett (BGS) PDF Order", "cards": bgs_cards, "has_rich_data": True}

    # 2. Check for GameStop pasted text or printed PDF (multi-line Card Name followed by "<cert>" or "<cert> *Up to...")
    gamestop_cards = []
    buf_lines = []
    stop_prefixes = ("card name", "cert.", "cert #", "trade in", "*up to", "*trade estimates", "graded cards", "order:", "order status", "order date", "hi,", "dashboard", "store:", "approved for", "cookie", "sign up")
    for ln in lines:
        low_ln = ln.lower().strip()
        m_gs = re.match(r"^(\d{7,12})(?:\s*\*Up\s*to.*)?$", ln, re.I)
        if m_gs:
            cert_g = m_gs.group(1)
            desc = " ".join(buf_lines).strip()
            buf_lines = []
            if len(desc) > 10:
                parsed = _parse_card_description_line(desc)
                gamestop_cards.append({
                    "card_name": parsed["card_name"],
                    "card_year": parsed["card_year"],
                    "set_name": "",
                    "card_number": parsed["card_number"],
                    "actual_grade": parsed["actual_grade"],
                    "cert_number": cert_g,
                    "psa_images_zip_url": "",
                    "market_value": None,
                    "curated_date": "",
                })
        elif any(low_ln.startswith(p) for p in stop_prefixes) or re.fullmatch(r"\$?\d+\.\d{2}", ln.strip()):
            if any(low_ln.startswith(p) for p in stop_prefixes):
                buf_lines = []
        else:
            buf_lines.append(ln)
            if len(buf_lines) > 6:
                buf_lines = buf_lines[-6:]
    if gamestop_cards:
        return {"format_detected": "GameStop / BGS Text or PDF", "cards": gamestop_cards, "has_rich_data": True}

    # 3. Fallback: Cert-Only List (.txt, .csv, .xlsx, .docx, .pdf)
    certs = extract_certs_from_doc(raw_bytes, filename)
    cards_out = [{
        "card_name": f"{company} Cert #{c}",
        "card_year": "",
        "set_name": "",
        "card_number": "",
        "actual_grade": "",
        "cert_number": c,
        "psa_images_zip_url": "",
        "market_value": None,
        "curated_date": "",
    } for c in certs]
    return {"format_detected": "Cert # List", "cards": cards_out, "has_rich_data": False}


@app.post("/api/submissions/smart-import")
async def smart_import_submission(
    file: UploadFile = File(...),
    title: str = Form(""),
    company: str = Form(""),
    submitted_date: str = Form(""),
    grading_started_date: str = Form(""),
    grading_finished_date: str = Form(""),
    not_shipped: str = Form(""),
    submit_channel: str = Form(""),
    language: str = Form(""),
):
    if company not in ("PSA", "CGC", "Beckett", "TAG"):
        raise HTTPException(status_code=400, detail="Please select a grading company (PSA, CGC, Beckett, or TAG) first.")
    raw_bytes = await file.read()
    parsed = parse_smart_submission_doc(raw_bytes, file.filename or "import.txt", company)
    cards_data = parsed["cards"]
    if not cards_data:
        raise HTTPException(status_code=400, detail="No cards or cert numbers found in that file.")

    sub_title = title.strip() or Path(file.filename or f"{company} Import").stem.replace("_", " ").strip()
    sub_date = submitted_date.strip() or datetime.now().strftime("%Y-%m-%d")
    sub_status = "Not Shipped" if not_shipped.strip().lower() in ("true", "1", "yes") else "Completed"
    if parsed["format_detected"] == "PSA Submission Form PDF" and sub_status == "Completed" and not_shipped.strip() == "":
        sub_status = "In Grading"
    sub_num = (parsed.get("submission_number") or "").strip()
    n_cards = max(1, len(cards_data))
    per_card_grading = round(float(parsed.get("total_grading_fee") or 0.0) / n_cards, 2)
    per_card_shipping = round(float(parsed.get("total_shipping_cost") or 0.0) / n_cards, 2)
    ts = now_iso()

    conn = get_db()
    created_cards = []
    try:
        cur = conn.execute(
            """
            INSERT INTO submissions (title, company, submission_number, submitted_date, grading_started_date, grading_finished_date, status, submit_channel, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (sub_title, company, sub_num, sub_date, grading_started_date.strip(), grading_finished_date.strip(), sub_status, submit_channel.strip(), f"Imported via {parsed['format_detected']}", ts, ts),
        )
        sub_id = cur.lastrowid
        for c in cards_data:
            cert_clean = extract_cert_number(c["cert_number"]) or c["cert_number"]
            c_url = build_cert_url(company, cert_clean) if cert_clean else ""
            c_status = "Not Submitted" if sub_status == "Not Shipped" else ("In Grading" if sub_status == "In Grading" else "Unsold")
            sub_lang_override = language.strip()
            card_lang = sub_lang_override or (c.get("language") or "").strip()
            card_lang_locked = 1 if sub_lang_override else 0
            c_cur = conn.execute(
                """
                INSERT INTO cards (
                    submission_id, card_name, card_year, set_name, card_number, language, language_locked,
                    cert_number, cert_lookup_url, actual_grade, psa_images_zip_url,
                    grading_cost, shipping_cost,
                    market_value, curated_date, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sub_id,
                    c["card_name"],
                    c["card_year"],
                    c["set_name"],
                    c["card_number"],
                    card_lang,
                    card_lang_locked,
                    cert_clean,
                    c_url,
                    c["actual_grade"],
                    c["psa_images_zip_url"],
                    per_card_grading,
                    per_card_shipping,
                    c.get("market_value"),
                    c.get("curated_date") or "",
                    c_status,
                    ts,
                    ts,
                ),
            )
            created_cards.append({
                "id": c_cur.lastrowid,
                "cert_number": cert_clean,
                "psa_images_zip_url": c["psa_images_zip_url"],
            })
        conn.commit()
        return {
            "submission_id": sub_id,
            "format_detected": parsed["format_detected"],
            "has_rich_data": parsed["has_rich_data"],
            "cards": created_cards,
            "total": len(created_cards),
        }
    finally:
        conn.close()




@app.post("/api/submissions/{sub_id}/import-results")
async def import_results_into_submission(sub_id: int, file: UploadFile = File(...)):
    conn = get_db()
    try:
        sub = conn.execute("SELECT * FROM submissions WHERE id = ?", (sub_id,)).fetchone()
        if not sub:
            raise HTTPException(status_code=404, detail="Submission not found.")
        company = sub["company"]
        raw_bytes = await file.read()
        parsed = parse_smart_submission_doc(raw_bytes, file.filename or "results.csv", company)
        cards_data = parsed.get("cards") or []
        if not cards_data:
            raise HTTPException(status_code=400, detail="No cards or cert numbers found in that file.")

        existing_cards = [
            dict(r)
            for r in conn.execute("SELECT * FROM cards WHERE submission_id = ? ORDER BY id ASC", (sub_id,)).fetchall()
        ]
        matched_ids = set()
        updated_count = 0
        created_count = 0
        cards_to_pull = []
        ts = now_iso()

        def _norm_num(v: str) -> str:
            return re.sub(r"^0+", "", (v or "").split("/")[0].strip().lower())

        def _toks(v: str) -> set:
            return {t for t in re.findall(r"[a-z0-9]{2,}", (v or "").lower()) if t not in ("pokemon", "card", "holo", "reverse")}

        unmatched_parsed = []
        for pc in cards_data:
            cert_clean = extract_cert_number(pc.get("cert_number") or "") or (pc.get("cert_number") or "").strip()
            best = None
            best_score = 0

            # Pass 1: exact cert_number match
            if cert_clean:
                for ec in existing_cards:
                    if ec["id"] in matched_ids:
                        continue
                    if (ec.get("cert_number") or "").strip() == cert_clean:
                        best = ec
                        best_score = 999
                        break

            # Pass 2: card number + name token match
            if not best:
                p_num = _norm_num(pc.get("card_number") or "")
                p_toks = _toks(pc.get("card_name") or "")
                for ec in existing_cards:
                    if ec["id"] in matched_ids:
                        continue
                    sc = 0
                    e_num = _norm_num(ec.get("card_number") or "")
                    if p_num and e_num and p_num == e_num:
                        sc += 5
                    e_toks = _toks(ec.get("card_name") or "")
                    overlap = len(p_toks & e_toks)
                    if overlap:
                        sc += overlap * 2
                    if sc > best_score and (overlap >= 1 or (p_num and e_num and p_num == e_num)):
                        best = ec
                        best_score = sc

            if best:
                matched_ids.add(best["id"])
                new_cert = cert_clean or (best.get("cert_number") or "")
                new_url = build_cert_url(company, new_cert) if new_cert else (best.get("cert_lookup_url") or "")
                new_grade = (pc.get("actual_grade") or "").strip() or (best.get("actual_grade") or "")
                new_zip = (pc.get("psa_images_zip_url") or "").strip() or (best.get("psa_images_zip_url") or "")
                new_year = (pc.get("card_year") or "").strip() or (best.get("card_year") or "")
                new_set = (pc.get("set_name") or "").strip() or (best.get("set_name") or "")
                new_num = (pc.get("card_number") or "").strip() or (best.get("card_number") or "")
                new_name = (best.get("card_name") or "").strip()
                if (not new_name or new_name.lower().startswith("card #")) and (pc.get("card_name") or "").strip():
                    new_name = pc["card_name"].strip()
                new_lang = best.get("language") or ""
                if not new_lang and not best.get("language_locked") and (pc.get("language") or "").strip():
                    new_lang = pc["language"].strip()
                new_mkt = best.get("market_value") if best.get("market_value") is not None else pc.get("market_value")
                new_curated = (best.get("curated_date") or "").strip() or (pc.get("curated_date") or "").strip()
                new_status = resolve_card_status(best["status"], best["sold_price"], new_cert, new_grade, best.get("fanatics_url") or "")

                conn.execute(
                    """
                    UPDATE cards
                    SET card_name = ?, card_year = ?, set_name = ?, card_number = ?, language = ?,
                        cert_number = ?, cert_lookup_url = ?, actual_grade = ?, psa_images_zip_url = ?,
                        market_value = ?, curated_date = ?, status = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        new_name, new_year, new_set, new_num, new_lang,
                        new_cert, new_url, new_grade, new_zip,
                        new_mkt, new_curated, new_status, ts, best["id"],
                    ),
                )
                updated_count += 1
                if new_cert and not best.get("cert_front_image"):
                    cards_to_pull.append({
                        "id": best["id"],
                        "card_name": new_name,
                        "cert_number": new_cert,
                        "psa_images_zip_url": new_zip,
                    })
            else:
                unmatched_parsed.append((pc, cert_clean))

        # Pass 3: positional pairing if unmatched counts match (e.g. cert-only list for an existing PDF sub)
        rem_existing = [ec for ec in existing_cards if ec["id"] not in matched_ids]
        if unmatched_parsed and len(unmatched_parsed) == len(rem_existing):
            for (pc, cert_clean), best in zip(unmatched_parsed, rem_existing):
                matched_ids.add(best["id"])
                new_cert = cert_clean or (best.get("cert_number") or "")
                new_url = build_cert_url(company, new_cert) if new_cert else (best.get("cert_lookup_url") or "")
                new_grade = (pc.get("actual_grade") or "").strip() or (best.get("actual_grade") or "")
                new_zip = (pc.get("psa_images_zip_url") or "").strip() or (best.get("psa_images_zip_url") or "")
                new_status = resolve_card_status(best["status"], best["sold_price"], new_cert, new_grade, best.get("fanatics_url") or "")
                conn.execute(
                    """
                    UPDATE cards
                    SET cert_number = ?, cert_lookup_url = ?, actual_grade = ?, psa_images_zip_url = ?,
                        status = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_cert, new_url, new_grade, new_zip, new_status, ts, best["id"]),
                )
                updated_count += 1
                if new_cert and not best.get("cert_front_image"):
                    cards_to_pull.append({
                        "id": best["id"],
                        "card_name": best.get("card_name") or "",
                        "cert_number": new_cert,
                        "psa_images_zip_url": new_zip,
                    })
            unmatched_parsed = []

        # Insert any remaining unmatched rows as new cards in this submission
        for pc, cert_clean in unmatched_parsed:
            c_url = build_cert_url(company, cert_clean) if cert_clean else ""
            c_grade = (pc.get("actual_grade") or "").strip()
            c_status = resolve_card_status("In Grading", None, cert_clean, c_grade, "")
            c_cur = conn.execute(
                """
                INSERT INTO cards (
                    submission_id, card_name, card_year, set_name, card_number, language,
                    cert_number, cert_lookup_url, actual_grade, psa_images_zip_url,
                    market_value, curated_date, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sub_id,
                    pc.get("card_name") or f"{company} Cert #{cert_clean}",
                    pc.get("card_year") or "",
                    pc.get("set_name") or "",
                    pc.get("card_number") or "",
                    pc.get("language") or "",
                    cert_clean,
                    c_url,
                    c_grade,
                    pc.get("psa_images_zip_url") or "",
                    pc.get("market_value"),
                    pc.get("curated_date") or "",
                    c_status,
                    ts,
                    ts,
                ),
            )
            created_count += 1
            if cert_clean:
                cards_to_pull.append({
                    "id": c_cur.lastrowid,
                    "card_name": pc.get("card_name") or "",
                    "cert_number": cert_clean,
                    "psa_images_zip_url": pc.get("psa_images_zip_url") or "",
                })

        # Update submission status/number if applicable
        new_sub_num = (sub["submission_number"] or "").strip() or (parsed.get("submission_number") or "").strip()
        new_sub_status = sub["status"]
        if new_sub_status in ("Not Shipped", "In Grading") and (updated_count > 0 or created_count > 0):
            new_sub_status = "Completed"
        conn.execute(
            "UPDATE submissions SET submission_number = ?, status = ?, updated_at = ? WHERE id = ?",
            (new_sub_num, new_sub_status, ts, sub_id),
        )
        conn.commit()
        return {
            "ok": True,
            "format_detected": parsed.get("format_detected") or "Grading Results",
            "total_rows": len(cards_data),
            "updated_count": updated_count,
            "created_count": created_count,
            "cards_to_pull": cards_to_pull,
        }
    finally:
        conn.close()


def _parse_money_str(val: str) -> float:
    s = re.sub(r"[^\d.\-]", "", (val or "").strip())
    try:
        return round(float(s), 2) if s else 0.0
    except ValueError:
        return 0.0


def _normalize_ebay_date(val: str) -> str:
    s = (val or "").strip()
    if not s:
        return ""
    for fmt in ("%b-%d-%y", "%b-%d-%Y", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return s


def parse_ebay_paid_shipped_csv(raw_bytes: bytes) -> list[dict]:
    text = raw_bytes.decode("utf-8-sig", errors="ignore")
    lines = text.splitlines()

    hdr_idx = -1
    is_listings_report = False
    for i, ln in enumerate(lines):
        if "Order Number" in ln and "Item Title" in ln and "Sold For" in ln:
            hdr_idx = i
            break
        if "Listing title" in ln and "eBay item ID" in ln and "Net sales" in ln:
            hdr_idx = i
            is_listings_report = True
            break
    if hdr_idx == -1:
        return []

    reader = csv.DictReader(io.StringIO("\n".join(lines[hdr_idx:])))
    items = []
    if is_listings_report:
        for row in reader:
            title = (row.get("Listing title") or "").strip()
            item_num = (row.get("eBay item ID") or "").strip()
            if not title or not item_num:
                continue
            qty_raw = int(float(row.get("Quantity sold") or 1) or 1)
            qty = max(1, qty_raw)
            item_sales = _parse_money_str(row.get("Item sales") or "")
            ship_buyer = _parse_money_str(row.get("Shipping and handling paid by buyer to you") or "")
            selling_costs = _parse_money_str(row.get("Total selling costs") or "")
            net_sales_total = _parse_money_str(row.get("Net sales (Net of taxes and selling costs)") or "")
            tax_buyer = _parse_money_str(row.get("Taxes and government fees paid by buyer to eBay") or "") + _parse_money_str(row.get("Taxes and government fees paid by buyer to you") or "")
            gross_ex_tax = round(item_sales + ship_buyer, 2)
            if gross_ex_tax <= 0 and net_sales_total > 0:
                gross_ex_tax = round(net_sales_total + selling_costs, 2)
            unit_sold = round(gross_ex_tax / qty, 2)
            unit_fees = round(selling_costs / qty, 2)
            unit_net = round(net_sales_total / qty, 2) if net_sales_total else round(unit_sold - unit_fees, 2)
            unit_ship = round(ship_buyer / qty, 2)
            unit_tax = round(tax_buyer / qty, 2)
            m_cert = re.search(r"\b(?:PSA|CGC|BGS|TAG)\s*(?:#)?\s*(\d{6,12})\b", title, re.I)
            emit_cnt = min(qty, 50)
            for _ in range(emit_cnt):
                items.append({
                    "order_number": "",
                    "item_number": item_num,
                    "item_title": title,
                    "sold_for": unit_sold,
                    "selling_fees": unit_fees,
                    "net_sales": unit_net,
                    "shipping_collected": unit_ship,
                    "ebay_tax": unit_tax,
                    "sale_date": "",
                    "quantity": 1,
                    "detected_cert": m_cert.group(1) if m_cert else "",
                })
        return items

    for row in reader:
        item_num = (row.get("Item Number") or "").strip()
        title = (row.get("Item Title") or "").strip()
        order_num = (row.get("Order Number") or "").strip()
        if not item_num or not title or not order_num:
            continue
        sold_for = _parse_money_str(row.get("Sold For") or "")
        ship_chg = _parse_money_str(row.get("Shipping And Handling") or "")
        ebay_tax = _parse_money_str(row.get("eBay Collected Tax") or "")
        sale_date = _normalize_ebay_date(row.get("Sale Date") or row.get("Paid On Date") or "")
        qty = int(float(row.get("Quantity") or 1) or 1)
        m_cert = re.search(r"\b(?:PSA|CGC|BGS|TAG)\s*(?:#)?\s*(\d{6,12})\b", title, re.I)
        items.append({
            "order_number": order_num,
            "item_number": item_num,
            "item_title": title,
            "sold_for": sold_for,
            "selling_fees": 0.0,
            "net_sales": sold_for,
            "shipping_collected": ship_chg,
            "ebay_tax": ebay_tax,
            "sale_date": sale_date,
            "quantity": qty,
            "detected_cert": m_cert.group(1) if m_cert else "",
        })
    return items




@app.post("/api/psa/import-collection-csv")
async def import_psa_collection_csv(
    file: UploadFile = File(...),
    submission_id: str = Form(""),
):
    import csv as py_csv
    raw_bytes = await file.read()
    text = raw_bytes.decode("utf-8-sig", errors="replace")
    reader = py_csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="CSV file appears empty.")

    target_sub_id = int(submission_id) if (submission_id or "").strip().isdigit() else None
    ts = now_iso()

    def _clean_dash(v: str) -> str:
        s = (v or "").strip()
        return "" if s in ("-", "--", "N/A", "n/a") else s

    def _clean_money(v: str) -> Optional[float]:
        s = _clean_dash(v)
        if not s:
            return None
        c = re.sub(r"[^0-9.\-]", "", s)
        if not c:
            return None
        try:
            return round(float(c), 2)
        except ValueError:
            return None

    def _norm_date(v: str) -> str:
        s = _clean_dash(v)
        if not s:
            return ""
        for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y", "%Y/%m/%d", "%b %d, %Y"):
            try:
                return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
            except ValueError:
                pass
        return s

    rows_parsed = []
    for raw_row in reader:
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in raw_row.items() if k is not None}
        cert = extract_cert_number(_clean_dash(r.get("cert number", "") or r.get("certnumber", "") or r.get("cert", "")))
        item_title = _clean_dash(r.get("item", "") or r.get("title", ""))
        subject = _clean_dash(r.get("subject", ""))
        variety = _clean_dash(r.get("variety", ""))
        card_name = subject
        if variety and variety.lower() not in subject.lower():
            card_name = f"{subject} ({variety})".strip()
        if not card_name:
            card_name = item_title
        if not cert and not card_name:
            continue

        issuer = _clean_dash(r.get("grade issuer", "")).upper() or "PSA"
        if issuer in ("BGS", "BECKETT"):
            issuer = "Beckett"
        grade_raw = _clean_dash(r.get("grade", ""))
        year = _clean_dash(r.get("year", ""))
        set_name = _clean_dash(r.get("set", ""))
        card_num = clean_card_number(_clean_dash(r.get("card number", "")))
        my_cost = _clean_money(r.get("my cost", ""))
        price_est = _clean_money(r.get("price estimate", ""))
        listing_status = _clean_dash(r.get("listing status", ""))
        sold_status = _clean_dash(r.get("sold status", ""))
        sold_date = _norm_date(r.get("sold date", ""))
        sold_price = _clean_money(r.get("sold price", ""))
        sold_fees = _clean_money(r.get("sold fees", ""))
        sold_proceeds = _clean_money(r.get("sold proceeds", ""))
        if sold_fees is None and sold_price is not None and sold_proceeds is not None and sold_price >= sold_proceeds:
            sold_fees = round(sold_price - sold_proceeds, 2)
        notes = _clean_dash(r.get("my notes", ""))

        is_sold = sold_status.lower() == "sold" or sold_price is not None
        status = "Sold" if is_sold else ("Listed" if listing_status else "Unsold")
        sold_on = _clean_dash(r.get("sold on", ""))
        vault_status = _clean_dash(r.get("vault status", ""))
        source_col = _clean_dash(r.get("source", ""))
        sale_source = ""
        if is_sold:
            low_ls = listing_status.lower()
            low_src = source_col.lower()
            low_so = sold_on.lower()
            if "offer" in low_ls or "offer" in low_src or "offer" in low_so:
                sale_source = "PSA Offer"
            elif low_so == "ebay":
                sale_source = "eBay"
            elif "fanatics" in low_so:
                sale_source = "Fanatics"
            elif low_so in ("psa", "psa vault", "") or vault_status or "vault" in low_src:
                sale_source = "PSA Vault"
            else:
                sale_source = sold_on

        rows_parsed.append({
            "cert_number": cert,
            "company": issuer,
            "card_name": card_name,
            "card_year": year,
            "set_name": set_name,
            "card_number": card_num,
            "actual_grade": grade_raw,
            "acquisition_cost": my_cost,
            "market_value": price_est,
            "status": status,
            "sold_price": sold_price,
            "selling_fees": sold_fees if sold_fees is not None else 0.0,
            "sold_date": sold_date,
            "sale_source": sale_source,
            "notes": notes,
        })

    if not rows_parsed:
        raise HTTPException(status_code=400, detail="No valid PSA collection rows found in CSV.")

    conn = get_db()
    try:
        all_cards = [dict(r) for r in conn.execute("SELECT * FROM cards").fetchall()]
        def _norm_cert_key(v: str) -> str:
            s = (v or "").strip()
            return s.lstrip("0") or s

        by_cert_target = {}
        by_cert_any = {}
        target_sub_cards = []
        for c in all_cards:
            if target_sub_id and c["submission_id"] == target_sub_id:
                target_sub_cards.append(c)
            cn = _norm_cert_key(c.get("cert_number") or "")
            if not cn:
                continue
            if target_sub_id and c["submission_id"] == target_sub_id:
                by_cert_target.setdefault(cn, []).append(c)
            by_cert_any.setdefault(cn, []).append(c)

        matched_count = 0
        matched_ids = set()
        updated_sub_ids = set()
        unmatched = []

        for item in rows_parsed:
            cn = _norm_cert_key(item["cert_number"])
            match = None
            if target_sub_id:
                cand_list = by_cert_target.get(cn) if cn else None
                if cand_list:
                    match = cand_list.pop(0)
                else:
                    p_num = re.sub(r"^0+", "", (item.get("card_number") or "").split("/")[0].strip().lower())
                    p_toks = {t for t in re.findall(r"[a-z0-9]{3,}", (item.get("card_name") or "").lower()) if t not in ("pokemon", "card", "holo", "reverse")}
                    p_gr = re.sub(r"[^0-9.]", "", item.get("actual_grade") or "")
                    best_sc = 0
                    for tc in target_sub_cards:
                        if tc["id"] in matched_ids:
                            continue
                        t_num = re.sub(r"^0+", "", (tc.get("card_number") or "").split("/")[0].strip().lower())
                        t_toks = {t for t in re.findall(r"[a-z0-9]{3,}", (tc.get("card_name") or "").lower()) if t not in ("pokemon", "card", "holo", "reverse")}
                        t_gr = re.sub(r"[^0-9.]", "", tc.get("actual_grade") or "")
                        if p_gr and t_gr and p_gr != t_gr:
                            continue
                        overlap = len(p_toks & t_toks)
                        if overlap < 1:
                            continue
                        sc = overlap * 3 + (5 if p_num and t_num and p_num == t_num else 0)
                        if p_num and t_num and p_num != t_num:
                            continue
                        if sc > best_sc:
                            best_sc = sc
                            match = tc
            else:
                cand_list = by_cert_any.get(cn) if cn else None
                if cand_list:
                    match = cand_list.pop(0)

            if match:
                matched_ids.add(match["id"])
                new_grade = item["actual_grade"] or match.get("actual_grade") or ""
                new_mkt = item["market_value"] if item["market_value"] is not None else match.get("market_value")
                new_acq = item["acquisition_cost"] if (item["acquisition_cost"] is not None and not float(match.get("acquisition_cost") or 0)) else match.get("acquisition_cost")
                new_sold_price = item["sold_price"] if item["sold_price"] is not None else match.get("sold_price")
                new_fees = item["selling_fees"] if item["sold_price"] is not None else float(match.get("selling_fees") or 0.0)
                new_sold_date = item["sold_date"] or match.get("sold_date") or ""
                new_sale_source = item["sale_source"] or match.get("sale_source") or ""
                new_status = item["status"] if item["status"] == "Sold" else (match.get("status") if match.get("status") == "Sold" else item["status"])
                new_notes = match.get("notes") or item["notes"] or ""
                conn.execute(
                    """
                    UPDATE cards
                    SET cert_number = COALESCE(NULLIF(cert_number, ''), ?),
                        actual_grade = ?, market_value = ?, acquisition_cost = ?,
                        sold_price = ?, selling_fees = ?, sold_date = ?, sale_source = ?, status = ?, notes = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (item["cert_number"], new_grade, new_mkt, new_acq, new_sold_price, new_fees, new_sold_date, new_sale_source, new_status, new_notes, ts, match["id"]),
                )
                matched_count += 1
                updated_sub_ids.add(match["submission_id"])
            else:
                unmatched.append(item)

        created_sub_id = None
        created_count = 0
        if unmatched and not target_sub_id:
            sub_title = f"PSA Vault / Offers • {Path(file.filename or 'Import').stem.replace('_', ' ').strip()}"
            cur = conn.execute(
                """
                INSERT INTO submissions (title, company, submission_number, submitted_date, status, submit_channel, notes, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (sub_title, "PSA", "", datetime.now().strftime("%Y-%m-%d"), "Completed", "PSA Vault", f"Imported {len(unmatched)} unmatched cards from PSA Collection CSV", ts, ts),
            )
            created_sub_id = cur.lastrowid
            for item in unmatched:
                cn = item["cert_number"]
                c_url = build_cert_url(item["company"], cn) if cn else ""
                conn.execute(
                    """
                    INSERT INTO cards (
                        submission_id, card_name, card_year, set_name, card_number,
                        acquisition_cost, cert_number, cert_lookup_url, actual_grade,
                        market_value, market_value_source, sold_price, selling_fees, sold_date, sale_source,
                        status, notes, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        created_sub_id,
                        item["card_name"],
                        item["card_year"],
                        item["set_name"],
                        item["card_number"],
                        item["acquisition_cost"] or 0.0,
                        cn,
                        c_url,
                        item["actual_grade"],
                        item["market_value"],
                        "PSA Estimate" if item["market_value"] is not None else "",
                        item["sold_price"],
                        item["selling_fees"],
                        item["sold_date"],
                        item["sale_source"],
                        item["status"],
                        item["notes"],
                        ts,
                        ts,
                    ),
                )
                created_count += 1

        conn.commit()
        return {
            "ok": True,
            "total_rows": len(rows_parsed),
            "matched_count": matched_count,
            "updated_submissions_count": len(updated_sub_ids),
            "updated_submission_ids": sorted(updated_sub_ids),
            "created_submission_id": created_sub_id,
            "created_count": created_count,
            "unmatched_count": len(unmatched),
        }
    finally:
        conn.close()


@app.post("/api/ebay/import-sales")
async def import_ebay_sales(
    file: UploadFile = File(...),
    preview_only: str = Form("true"),
    submission_id: Optional[int] = Form(None),
):
    raw_bytes = await file.read()
    items = parse_ebay_paid_shipped_csv(raw_bytes)
    if not items:
        raise HTTPException(status_code=400, detail="No valid eBay item sales found in that CSV.")

    conn = get_db()
    matched_details = []
    unmatched = []
    try:
        if submission_id is not None:
            all_cards = [
                dict(r)
                for r in conn.execute(
                    "SELECT c.*, s.title AS submission_title, s.company AS submission_company FROM cards c JOIN submissions s ON s.id = c.submission_id WHERE c.status != 'Sold' AND c.submission_id = ?",
                    (submission_id,),
                ).fetchall()
            ]
        else:
            all_cards = [
                dict(r)
                for r in conn.execute(
                    "SELECT c.*, s.title AS submission_title, s.company AS submission_company FROM cards c JOIN submissions s ON s.id = c.submission_id WHERE c.status != 'Sold'"
                ).fetchall()
            ]
        _STOP_TOKENS = {
            "pokemon", "pokémon", "one", "piece", "dragon", "ball", "magic", "lorcana",
            "yugioh", "yu-gi-oh", "card", "cards", "tcg", "promo", "black", "star",
            "japanese", "english", "holo", "reverse", "foil", "vmax", "vstar", "gx", "ex",
            "the", "and", "for", "with", "from", "first", "battle", "deck", "series",
            "collection", "illustration", "edition", "set", "box", "pack", "etb", "tin",
            "alt", "art", "full", "secret", "rare", "ultra", "hyper", "shiny", "dark",
            "mega", "pop", "gem", "mint", "psa", "cgc", "bgs", "tag", "graded", "slab",
        }

        def _card_cost(c: dict) -> float:
            return round(
                float(c.get("acquisition_cost") or 0)
                + float(c.get("grading_cost") or 0)
                + float(c.get("shipping_cost") or 0),
                2,
            )

        def _card_img(c: dict) -> str:
            return (c.get("cert_front_image") or c.get("raw_front_image") or "").strip()

        def _extract_numeric_grade(g_str: str) -> str:
            s = (g_str or "").strip()
            if not s:
                return ""
            m = re.search(r"\b(10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)\b", s)
            return m.group(1) if m else ""

        def _parse_ebay_title_meta(title_str: str) -> dict:
            t_low = (title_str or "").lower()
            comp = ""
            m_comp = re.search(r"\b(psa|cgc|bgs|beckett|tag)\b", t_low)
            if m_comp:
                c_raw = m_comp.group(1).upper()
                comp = "Beckett" if c_raw in ("BGS", "BECKETT") else c_raw
            grade = ""
            m_gr = re.search(
                r"\b(?:psa|cgc|bgs|beckett|tag)\s*(?:gem\s*mt|gem\s*mint|pristine|black\s*label|mint|nm-mt|nm)?\s*(10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)\b",
                t_low,
            )
            if m_gr:
                grade = m_gr.group(1)
            yr = ""
            m_yr = re.search(r"\b(199\d|20[0-3]\d)\b", t_low)
            if m_yr:
                yr = m_yr.group(1)
            # Clean title for card-number and token matching so "PSA 10", "POP 8", and year never match card #
            clean_t = re.sub(
                r"\b(?:psa|cgc|bgs|beckett|tag)\s*(?:gem\s*mt|gem\s*mint|pristine|black\s*label|mint|nm-mt|nm)?\s*(?:10|9\.5|9|8\.5|8|7\.5|7|6\.5|6|5\.5|5|4\.5|4|3\.5|3|2\.5|2|1\.5|1)?\b",
                " ",
                t_low,
            )
            clean_t = re.sub(r"\|\s*pop\s*\d+.*$", " ", clean_t)
            clean_t = re.sub(r"\bpop\s*\d+\b", " ", clean_t)
            if yr:
                clean_t = re.sub(rf"\b{re.escape(yr)}\b", " ", clean_t)
            lang = "english"
            if re.search(r"\b(japanese|jpn|jp)\b", clean_t):
                lang = "japanese"
            elif re.search(r"\b(chinese|chs|cht)\b", clean_t):
                lang = "chinese"
            elif re.search(r"\b(korean|kor)\b", clean_t):
                lang = "korean"
            return {"company": comp, "grade": grade, "year": yr, "clean_title": clean_t, "lang": lang}

        used_ids = set()
        for it in items:
            candidates = []
            match_reason = "Title + Grade + # Match"
            if it["detected_cert"]:
                candidates = [
                    c for c in all_cards
                    if c["id"] not in used_ids and (c.get("cert_number") or "").strip() == it["detected_cert"]
                ]
                if candidates:
                    match_reason = "Cert Match"
            if not candidates:
                t_low = it["item_title"].lower()
                is_graded_title = bool(re.search(r"\b(psa|cgc|bgs|beckett|tag|slab|graded)\b", t_low))
                if is_graded_title:
                    meta = _parse_ebay_title_meta(it["item_title"])
                    clean_t = meta["clean_title"]
                    scored_cands: list[tuple[float, dict]] = []
                    for c in all_cards:
                        if c["id"] in used_ids:
                            continue
                        # Never match a card with a different explicit cert number
                        c_cert = (c.get("cert_number") or "").strip()
                        if it["detected_cert"] and c_cert and c_cert != it["detected_cert"]:
                            continue
                        # 1. Strict Grading Company match when both are known
                        c_comp = (c.get("submission_company") or "").strip()
                        if meta["company"] and c_comp and meta["company"] != c_comp:
                            continue
                        # 2. Strict Numeric Grade match when both are known (never match PSA 9 to PSA 10)
                        c_grade = _extract_numeric_grade(c.get("actual_grade") or "")
                        if meta["grade"] and c_grade and meta["grade"] != c_grade:
                            continue
                        # 3. Strict 4-digit Year match when both are known (never match 2023 to 1999)
                        c_year = (c.get("card_year") or "").strip()
                        if meta["year"] and c_year and meta["year"] != c_year:
                            continue

                        cname = (c.get("card_name") or "").strip().lower()
                        cnum = (c.get("card_number") or "").strip().lower()
                        tokens = [
                            w for w in re.findall(r"[a-z0-9]+", cname)
                            if len(w) >= 3 and w not in _STOP_TOKENS and not w.isdigit()
                        ]
                        if not tokens:
                            tokens = [
                                w for w in re.findall(r"[a-z0-9]+", cname)
                                if len(w) >= 2 and w not in _STOP_TOKENS and not w.isdigit()
                            ]
                        if not tokens:
                            continue
                        # 4. Require strong token overlap against cleaned eBay title
                        hits = sum(1 for w in tokens if re.search(rf"\b{re.escape(w)}\b", clean_t))
                        needed = len(tokens) if len(tokens) <= 2 else max(2, len(tokens) - 1)
                        if hits < needed:
                            continue
                        # 5. Strict Card Number match against cleaned title (never matches PSA 10!)
                        if cnum:
                            num_part = cnum.split("/")[0].strip()
                            num_no_zero = num_part.lstrip("0") or num_part
                            if not re.search(rf"(?:^|[^0-9])0*{re.escape(num_no_zero)}(?:$|[^0-9])", clean_t):
                                continue
                        elif len(tokens) <= 2:
                            # Without a card number, require ALL tokens and matching year
                            if hits < len(tokens) or not (meta["year"] and c_year and meta["year"] == c_year):
                                continue

                        # 6. Language & major variant consistency checks
                        c_lang = "english"
                        if re.search(r"\b(japanese|jpn|jp)\b", cname):
                            c_lang = "japanese"
                        elif re.search(r"\b(chinese|chs|cht)\b", cname):
                            c_lang = "chinese"
                        elif re.search(r"\b(korean|kor)\b", cname):
                            c_lang = "korean"
                        if meta["lang"] != c_lang:
                            continue
                        if ("jumbo" in clean_t) != ("jumbo" in cname):
                            continue
                        if ("master ball" in clean_t) != ("master ball" in cname):
                            continue
                        if ("poke ball" in clean_t or "pokeball" in clean_t) != ("poke ball" in cname or "pokeball" in cname):
                            continue

                        score = float(hits * 10)
                        if cnum:
                            score += 15.0
                        if meta["grade"] and c_grade and meta["grade"] == c_grade:
                            score += 10.0
                        if meta["year"] and c_year and meta["year"] == c_year:
                            score += 10.0
                        if ("reverse" in clean_t) == ("reverse" in cname):
                            score += 5.0
                        scored_cands.append((score, c))
                    scored_cands.sort(key=lambda x: x[0], reverse=True)
                    candidates = [x[1] for x in scored_cands]
            if candidates:
                hit = candidates[0]
                used_ids.add(hit["id"])
                matched_details.append({
                    "card_id": hit["id"],
                    "card_name": hit["card_name"],
                    "card_number": hit.get("card_number") or "",
                    "set_name": hit.get("set_name") or "",
                    "submission_title": hit["submission_title"],
                    "submission_company": hit.get("submission_company") or "",
                    "cert_number": hit.get("cert_number") or "",
                    "actual_grade": hit.get("actual_grade") or "",
                    "image_url": _card_img(hit),
                    "total_cost": _card_cost(hit),
                    "match_reason": match_reason,
                    "candidates": [
                        {
                            "card_id": cand["id"],
                            "card_name": cand["card_name"],
                            "card_number": cand.get("card_number") or "",
                            "set_name": cand.get("set_name") or "",
                            "submission_title": cand["submission_title"],
                            "submission_company": cand.get("submission_company") or "",
                            "cert_number": cand.get("cert_number") or "",
                            "actual_grade": cand.get("actual_grade") or "",
                            "image_url": _card_img(cand),
                            "total_cost": _card_cost(cand),
                        }
                        for cand in candidates
                    ],
                    "item_title": it["item_title"],
                    "sold_for": it["sold_for"],
                    "selling_fees": it.get("selling_fees", 0.0),
                    "net_sales": it.get("net_sales", it["sold_for"]),
                    "sale_date": it["sale_date"],
                    "order_number": it["order_number"],
                    "item_number": it["item_number"],
                    "shipping_collected": it["shipping_collected"],
                    "ebay_tax": it["ebay_tax"],
                })
            else:
                unmatched.append(it)

        gross_sales = round(sum(x["sold_for"] for x in items), 2)
        total_fees = round(sum(x.get("selling_fees", 0.0) for x in items), 2)
        total_net = round(sum(x.get("net_sales", x["sold_for"]) for x in items), 2)
        total_ship = round(sum(x["shipping_collected"] for x in items), 2)
        total_tax = round(sum(x["ebay_tax"] for x in items), 2)
        return {
            "total_items": len(items),
            "matched_count": len(matched_details),
            "matched": matched_details,
            "unmatched_count": len(unmatched),
            "unmatched": unmatched,
            "items": items,
            "gross_sales": gross_sales,
            "total_selling_fees": total_fees,
            "total_net_sales": total_net,
            "total_shipping_collected": total_ship,
            "total_ebay_tax": total_tax,
            "message": f"Found {len(items)} eBay sales: {len(matched_details)} match existing vault cards, {len(unmatched)} unmatched.",
        }
    finally:
        conn.close()


class EbayConfirmRequest(BaseModel):
    matched_updates: list[dict] = []
    unmatched_items: list[dict] = []
    create_unmatched_sub: bool = False
    sub_title: str = ""


@app.post("/api/ebay/confirm-sales")
def confirm_ebay_sales(req: EbayConfirmRequest):
    conn = get_db()
    updated_count = 0
    created_sub_id = None
    created_cards = 0
    ts = now_iso()
    try:
        for m in req.matched_updates:
            cid = m.get("card_id")
            if not cid:
                continue
            cur = conn.execute(
                """
                UPDATE cards
                SET status = 'Sold', sold_price = ?, selling_fees = ?, sold_date = ?, sale_source = 'eBay',
                    ebay_order_number = ?, ebay_item_number = ?,
                    ebay_shipping_collected = ?, ebay_tax_collected = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    float(m.get("sold_for") or 0),
                    float(m.get("selling_fees") or 0),
                    m.get("sale_date") or "",
                    m.get("order_number") or "",
                    m.get("item_number") or "",
                    float(m.get("shipping_collected") or 0),
                    float(m.get("ebay_tax") or 0),
                    ts,
                    int(cid),
                ),
            )
            updated_count += cur.rowcount

        if req.create_unmatched_sub and req.unmatched_items:
            stitle = (req.sub_title or "").strip() or f"eBay Sales • {datetime.now().strftime('%Y-%m-%d')}"
            scur = conn.execute(
                """
                INSERT INTO submissions (title, company, submission_number, submitted_date, status, submit_channel, notes, created_at, updated_at)
                VALUES (?, 'PSA', '', ?, 'Completed', 'eBay', 'Imported from eBay Paid & Shipped CSV (Zero PII)', ?, ?)
                """,
                (stitle, datetime.now().strftime("%Y-%m-%d"), ts, ts),
            )
            created_sub_id = scur.lastrowid
            for it in req.unmatched_items:
                conn.execute(
                    """
                    INSERT INTO cards (
                        submission_id, card_name, cert_number, status, sold_price, selling_fees, sold_date, sale_source,
                        ebay_order_number, ebay_item_number, ebay_shipping_collected, ebay_tax_collected,
                        created_at, updated_at
                    )
                    VALUES (?, ?, ?, 'Sold', ?, ?, ?, 'eBay', ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        created_sub_id,
                        it.get("item_title") or "eBay Sale",
                        it.get("detected_cert") or "",
                        float(it.get("sold_for") or 0),
                        float(it.get("selling_fees") or 0),
                        it.get("sale_date") or "",
                        it.get("order_number") or "",
                        it.get("item_number") or "",
                        float(it.get("shipping_collected") or 0),
                        float(it.get("ebay_tax") or 0),
                        ts,
                        ts,
                    ),
                )
                created_cards += 1
        conn.commit()
        return {
            "updated_count": updated_count,
            "created_submission_id": created_sub_id,
            "created_cards_count": created_cards,
            "message": f"Marked {updated_count} vault card(s) Sold" + (f" and created eBay Sales sub with {created_cards} item(s)." if created_sub_id else "."),
        }
    finally:
        conn.close()


def extract_certs_from_doc(raw_bytes: bytes, filename: str) -> list[str]:
    ext = Path(filename or "").suffix.lower()
    raw_tokens: list[str] = []
    if ext in (".xlsx", ".xlsm") and openpyxl is not None:
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                for cell in row:
                    if cell is not None:
                        raw_tokens.append(str(cell).strip())
    elif ext == ".docx":
        try:
            import zipfile as _zf, xml.etree.ElementTree as _ET
            with _zf.ZipFile(io.BytesIO(raw_bytes)) as z:
                xml_bytes = z.read("word/document.xml")
            root = _ET.fromstring(xml_bytes)
            for el in root.iter():
                if el.text and el.text.strip():
                    raw_tokens.append(el.text.strip())
        except Exception:
            pass
    elif ext == ".pdf":
        txt = _extract_text_from_any_doc(raw_bytes, filename)
        for line in txt.splitlines():
            for part in re.split(r"[,;\t]+", line):
                if part.strip():
                    raw_tokens.append(part.strip())
    else:
        txt = raw_bytes.decode("utf-8", errors="ignore")
        for line in txt.splitlines():
            for part in re.split(r"[,;\t]+", line):
                if part.strip():
                    raw_tokens.append(part.strip())

    certs: list[str] = []
    seen: set[str] = set()
    skip_words = {"cert", "certs", "certnumber", "cert_number", "cert#", "certificate", "serial", "number", "id"}
    for tok in raw_tokens:
        low = tok.lower().strip()
        if not low or low in skip_words:
            continue
        # Match standalone cert-like tokens (digits or alphanumeric 5-16 chars with at least 4 digits)
        for m in re.findall(r"\b[A-Za-z0-9]{5,18}\b", tok):
            if sum(ch.isdigit() for ch in m) >= 4 and m not in seen:
                seen.add(m)
                certs.append(m)
    return certs


@app.post("/api/submissions/init-cert-list")
async def init_submission_from_cert_list(
    file: UploadFile = File(...),
    title: str = Form(""),
    company: str = Form(""),
    submitted_date: str = Form(""),
    not_shipped: str = Form(""),
    submit_channel: str = Form(""),
):
    if company not in ("PSA", "CGC", "Beckett", "TAG"):
        raise HTTPException(status_code=400, detail="Please select a grading company (PSA, CGC, Beckett, or TAG) first.")
    raw_bytes = await file.read()
    certs = extract_certs_from_doc(raw_bytes, file.filename or "certs.txt")
    if not certs:
        raise HTTPException(status_code=400, detail="No valid cert numbers found in that file.")

    sub_title = title.strip() or Path(file.filename or f"{company} Cert Import").stem.replace("_", " ").strip()
    sub_date = submitted_date.strip() or datetime.now().strftime("%Y-%m-%d")
    sub_status = "Not Shipped" if not_shipped.strip().lower() in ("true", "1", "yes") else "Completed"
    ts = now_iso()

    conn = get_db()
    created_cards = []
    try:
        cur = conn.execute(
            """
            INSERT INTO submissions (title, company, submission_number, submitted_date, status, submit_channel, notes, created_at, updated_at)
            VALUES (?, ?, '', ?, ?, ?, 'Created from Cert List', ?, ?)
            """,
            (sub_title, company, sub_date, sub_status, submit_channel.strip(), ts, ts),
        )
        sub_id = cur.lastrowid

        for cert in certs:
            cert_clean = extract_cert_number(cert) or cert
            c_name = f"{company} Cert #{cert_clean}"
            c_url = build_cert_url(company, cert_clean)
            c_status = "Not Submitted" if sub_status == "Not Shipped" else "Unsold"
            c_cur = conn.execute(
                """
                INSERT INTO cards (
                    submission_id, card_name, cert_number, cert_lookup_url, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (sub_id, c_name, cert_clean, c_url, c_status, ts, ts),
            )
            created_cards.append({"id": c_cur.lastrowid, "cert_number": cert_clean})
        conn.commit()
        return {
            "submission_id": sub_id,
            "cards": created_cards,
            "total": len(created_cards),
        }
    finally:
        conn.close()


@app.post("/api/submissions/import-cert-list")
async def create_submission_from_cert_list(
    file: UploadFile = File(...),
    title: str = Form(""),
    company: str = Form(""),
    submitted_date: str = Form(""),
    not_shipped: str = Form(""),
    submit_channel: str = Form(""),
):
    if company not in ("PSA", "CGC", "Beckett", "TAG"):
        raise HTTPException(status_code=400, detail="Please select a grading company (PSA, CGC, Beckett, or TAG) first.")
    raw_bytes = await file.read()
    certs = extract_certs_from_doc(raw_bytes, file.filename or "certs.txt")
    if not certs:
        raise HTTPException(status_code=400, detail="No valid cert numbers found in that file.")

    sub_title = title.strip() or Path(file.filename or f"{company} Cert Import").stem.replace("_", " ").strip()
    sub_date = submitted_date.strip() or datetime.now().strftime("%Y-%m-%d")
    sub_status = "Not Shipped" if not_shipped.strip().lower() in ("true", "1", "yes") else "Completed"
    ts = now_iso()

    conn = get_db()
    pulled = 0
    try:
        cur = conn.execute(
            """
            INSERT INTO submissions (title, company, submission_number, submitted_date, status, submit_channel, notes, created_at, updated_at)
            VALUES (?, ?, '', ?, ?, ?, 'Created from Cert List', ?, ?)
            """,
            (sub_title, company, sub_date, sub_status, submit_channel.strip(), ts, ts),
        )
        sub_id = cur.lastrowid

        for cert in certs:
            cert_clean = extract_cert_number(cert) or cert
            c_name = f"{company} Cert #{cert_clean}"
            c_year = ""
            c_set = ""
            c_num = ""
            c_grade = ""
            c_front = ""
            c_back = ""
            c_url = build_cert_url(company, cert_clean)
            try:
                res = fetch_cert_scans_from_web(company, cert_clean)
                if res.get("official_name"):
                    c_name = res["official_name"].strip()
                if res.get("official_year"):
                    c_year = res["official_year"].strip()
                if res.get("official_set"):
                    c_set = res["official_set"].strip()
                if res.get("official_number"):
                    c_num = res["official_number"].strip()
                if res.get("detected_grade"):
                    c_grade = res["detected_grade"].strip()
                if res.get("front_image"):
                    c_front = res["front_image"]
                if res.get("back_image"):
                    c_back = res["back_image"]
                if res.get("lookup_url"):
                    c_url = res["lookup_url"]
                if res.get("success") or res.get("official_name"):
                    pulled += 1
            except Exception:
                pass

            c_status = "Not Submitted" if sub_status == "Not Shipped" else resolve_card_status("In Grading", None, cert_clean, c_grade, "")
            conn.execute(
                """
                INSERT INTO cards (
                    submission_id, card_name, card_year, set_name, card_number,
                    cert_number, cert_front_image, cert_back_image, cert_lookup_url,
                    actual_grade, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (sub_id, c_name, c_year, c_set, c_num, cert_clean, c_front, c_back, c_url, c_grade, c_status, ts, ts),
            )
        conn.commit()
        return {
            "submission_id": sub_id,
            "created_count": len(certs),
            "pulled_count": pulled,
            "message": f"Created {len(certs)} cards from cert list (pulled official data for {pulled}).",
        }
    finally:
        conn.close()


@app.post("/api/submissions/import-fanatics-csv")
async def create_submission_from_fanatics_csv(
    file: UploadFile = File(...),
    title: str = Form(""),
    company: str = Form(""),
    submitted_date: str = Form(""),
):
    raw_bytes = await file.read()
    sub_title = title.strip() or Path(file.filename or "Fanatics Submission").stem.replace("_", " ").strip()
    sub_date = submitted_date.strip() or datetime.now().strftime("%Y-%m-%d")
    ts = now_iso()
    conn = get_db()
    try:
        if company not in ("PSA", "CGC", "Beckett", "TAG"):
            raise HTTPException(status_code=400, detail="Please select a grading company (PSA, CGC, or Beckett) first.")
        cur = conn.execute(
            """
            INSERT INTO submissions (title, company, submission_number, submitted_date, status, notes, created_at, updated_at)
            VALUES (?, ?, '', ?, 'Completed', 'Created from Fanatics CSV', ?, ?)
            """,
            (sub_title, company, sub_date, ts, ts),
        )
        conn.commit()
        sub_id = cur.lastrowid
    finally:
        conn.close()

    # Reuse import_fanatics_csv with a fresh UploadFile wrapper
    import tempfile as _tf
    with _tf.SpooledTemporaryFile() as sp:
        sp.write(raw_bytes)
        sp.seek(0)
        up = UploadFile(filename=file.filename or "fanatics.csv", file=sp)
        res = await import_fanatics_csv(sub_id, up)
    res["submission_id"] = sub_id
    return res


UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def _extract_fanatics_collection_items(obj, out_items: list):
    if isinstance(obj, list):
        for el in obj:
            _extract_fanatics_collection_items(el, out_items)
        return
    if not isinstance(obj, dict):
        return

    raw_id = str(obj.get("id") or obj.get("itemId") or obj.get("collectibleId") or obj.get("vaultItemId") or "").strip()
    raw_url = str(obj.get("url") or obj.get("href") or obj.get("slug") or "").strip()
    uuid_val = raw_id if UUID_RE.match(raw_id) else ""
    if not uuid_val and "/collection/i/" in raw_url:
        m_u = re.search(r"/collection/i/([0-9a-f-]{36})", raw_url, re.I)
        if m_u:
            uuid_val = m_u.group(1)

    cert_raw = str(
        obj.get("certNumber") or obj.get("certificationNumber") or obj.get("cert_number")
        or obj.get("certNo") or obj.get("cert") or obj.get("serialNumber") or ""
    ).strip()
    cert_clean = extract_cert_number(cert_raw) if cert_raw else ""

    # Extract high-res front & back image URLs from common Fanatics GraphQL structures
    front_img = ""
    back_img = ""
    for fk in ("frontImageUrl", "frontImage", "obverseImageUrl", "imageUrl", "primaryImageUrl", "image"):
        v = obj.get(fk)
        if isinstance(v, dict):
            v = v.get("url") or v.get("large") or v.get("original") or v.get("src") or ""
        if isinstance(v, str) and v.startswith("http"):
            front_img = v
            break
    for bk in ("backImageUrl", "backImage", "reverseImageUrl", "secondaryImageUrl"):
        v = obj.get(bk)
        if isinstance(v, dict):
            v = v.get("url") or v.get("large") or v.get("original") or v.get("src") or ""
        if isinstance(v, str) and v.startswith("http"):
            back_img = v
            break

    for list_key in ("images", "media", "assets", "photos"):
        arr = obj.get(list_key)
        if isinstance(arr, list) and arr:
            urls = []
            for item in arr:
                if isinstance(item, str) and item.startswith("http"):
                    urls.append(item)
                elif isinstance(item, dict):
                    u = item.get("url") or item.get("largeUrl") or item.get("originalUrl") or item.get("src") or ""
                    if isinstance(u, str) and u.startswith("http"):
                        urls.append(u)
            if urls and not front_img:
                front_img = urls[0]
            if len(urls) >= 2 and not back_img:
                back_img = urls[1]

    title = str(obj.get("title") or obj.get("name") or obj.get("cardName") or "").strip()
    grade = str(obj.get("grade") or obj.get("gradeValue") or obj.get("gradeLabel") or "").strip()

    if (uuid_val or front_img) and (cert_clean or title):
        item_url = f"https://www.fanaticscollect.com/collection/i/{uuid_val}" if uuid_val else (
            urljoin("https://www.fanaticscollect.com", raw_url) if raw_url.startswith("/") else raw_url
        )
        out_items.append({
            "uuid": uuid_val,
            "item_url": item_url,
            "cert_number": cert_clean,
            "title": title,
            "grade": grade,
            "front_img_url": front_img,
            "back_img_url": back_img,
        })

    for v in obj.values():
        if isinstance(v, (dict, list)):
            _extract_fanatics_collection_items(v, out_items)


def fetch_fanatics_collection_via_session(url: str, window_bounds: Optional[tuple] = None) -> tuple:
    pw_profile = str((DATA_DIR / "pw_profile").resolve())
    pop_w, pop_h, pop_x, pop_y = 1040, 800, None, None
    if window_bounds and all(v is not None for v in window_bounds):
        wx, wy, ww, wh = [int(v) for v in window_bounds]
        pop_w = min(1060, max(700, ww - 60))
        pop_h = min(800, max(580, wh - 80))
        pop_x = wx + max(20, (ww - pop_w) // 2)
        pop_y = wy + max(20, (wh - pop_h) // 2)
    extra_args = ["--disable-blink-features=AutomationControlled", f"--window-size={pop_w},{pop_h}"]
    if pop_x is not None and pop_y is not None:
        extra_args.append(f"--window-position={pop_x},{pop_y}")

    helper_code = f"""
import json, sys, time
from playwright.sync_api import sync_playwright

url = {json.dumps(url)}
profile_dir = {json.dumps(pw_profile)}
res = {{"url": url, "json_payloads": [], "dom_links": [], "error": ""}}

with sync_playwright() as p:
    ctx = None
    for ch in ("msedge", "chrome", None):
        try:
            kw = {{"headless": False, "args": {json.dumps(extra_args)}, "viewport": {{"width": {pop_w - 24}, "height": {pop_h - 90}}}}}
            if ch: kw["channel"] = ch
            ctx = p.chromium.launch_persistent_context(profile_dir, **kw)
            break
        except Exception:
            pass
    if not ctx:
        res["error"] = "Playwright browser unavailable."
        print(json.dumps(res))
        sys.exit(0)
    try:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.add_init_script("Object.defineProperty(navigator, 'webdriver', {{get: () => undefined}});")

        captured_gql = []
        def on_response(resp):
            try:
                ct = (resp.headers.get("content-type") or "").lower()
                if "json" in ct and resp.status == 200:
                    txt = resp.text()
                    if len(txt) > 100 and any(k in txt.lower() for k in ("cert", "collection", "collectible", "image", "grade")):
                        res["json_payloads"].append(json.loads(txt))
                        req = resp.request
                        if req.method == "POST" and ("graphql" in resp.url.lower() or "api" in resp.url.lower()):
                            try:
                                post_d = req.post_data or ""
                                if any(k in post_d for k in ("limit", "first", "pageSize", "perPage")):
                                    captured_gql.append((resp.url, dict(req.headers), post_d))
                            except Exception:
                                pass
            except Exception:
                pass

        page.on("response", on_response)
        page.goto(url, wait_until="domcontentloaded", timeout=25000)

        deadline = time.time() + 90
        while time.time() < deadline:
            cur_u = (page.url or "").lower()
            title = (page.title() or "").lower()
            body_txt = ""
            try:
                body_txt = page.inner_text("body")[:500].lower()
            except Exception:
                pass
            is_cf = ("just a moment" in title or "verify you are human" in body_txt)
            is_login = any(k in cur_u for k in ("/login", "/signin", "/sign-in", "/auth")) or any(
                k in body_txt for k in ("page cannot be found", "page not found", "sign in to", "log in to")
            )
            if not is_cf and not is_login:
                try:
                    page.wait_for_load_state("networkidle", timeout=5000)
                except Exception:
                    pass
                page.wait_for_timeout(2000)
                break
            time.sleep(1.0)

        # Single-request GraphQL replay with larger limit (250) so all 60+ items arrive in 1 call (zero page-clicking!)
        if captured_gql:
            g_url, g_hdrs, g_body = captured_gql[-1]
            try:
                parsed_body = json.loads(g_body)
                vars_obj = parsed_body.get("variables") if isinstance(parsed_body, dict) else None
                if isinstance(vars_obj, dict):
                    changed = False
                    for lk in ("limit", "first", "pageSize", "perPage"):
                        if lk in vars_obj and isinstance(vars_obj[lk], int) and vars_obj[lk] < 250:
                            vars_obj[lk] = 250
                            changed = True
                    if changed:
                        js_replay = "async ([u, b]) => {{ const r = await fetch(u, {{ method: 'POST', headers: {{'content-type': 'application/json'}}, credentials: 'include', body: JSON.stringify(b) }}); return await r.json(); }}"
                        replay_res = page.evaluate(js_replay, [g_url, parsed_body])
                        if isinstance(replay_res, dict):
                            res["json_payloads"].append(replay_res)
                            # If server capped page size (e.g. 50) and returned endCursor or total > 50, fetch page 2 via cursor/page
                            try:
                                r_txt = json.dumps(replay_res)
                                m_cur = re.search(r'"endCursor"\s*:\s*"([^"]+)"', r_txt)
                                if m_cur and '"hasNextPage"\s*:\s*true' in r_txt:
                                    vars_obj["after"] = m_cur.group(1)
                                    pg2 = page.evaluate(js_replay, [g_url, parsed_body])
                                    if isinstance(pg2, dict):
                                        res["json_payloads"].append(pg2)
                                elif "page" in vars_obj and isinstance(vars_obj["page"], int):
                                    vars_obj["page"] = vars_obj["page"] + 1
                                    pg2 = page.evaluate(js_replay, [g_url, parsed_body])
                                    if isinstance(pg2, dict):
                                        res["json_payloads"].append(pg2)
                            except Exception:
                                pass
            except Exception:
                pass

        # Also collect any rendered /collection/i/<uuid> links from the DOM
        try:
            js_dom = "() => Array.from(document.querySelectorAll('a[href*=\"/collection/i/\"]')).map(a => ({{ href: a.href, text: (a.innerText || '').trim(), img: a.querySelector('img')?.src || '' }}))"
            dom_links = page.evaluate(js_dom)
            res["dom_links"] = dom_links or []
        except Exception:
            pass

        res["url"] = page.url
        res["html"] = page.content()
    except Exception as e:
        res["error"] = str(e)
    finally:
        ctx.close()

print(json.dumps(res))
"""
    try:
        proc = subprocess.run(
            [sys.executable, "-c", helper_code],
            capture_output=True,
            text=True,
            timeout=max_wait_s + 20,
        )
        if proc.returncode != 0:
            raw_err = (proc.stderr or "").strip()
            if "No module named 'playwright'" in raw_err:
                return url, "", "Playwright is not installed in .venv (run: pip install playwright && playwright install chromium)."
            return url, "", (raw_err.splitlines()[-1] if raw_err else "Playwright subprocess failed")[:220]
        lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
        if not lines:
            return url, "", "Playwright returned empty output."
        data = json.loads(lines[-1])
        return data.get("url", url), data.get("html", ""), data.get("error", "")
    except Exception as exc:
        return url, "", f"Browser fallback unavailable: {exc}"


def fetch_cgc_highres_with_playwright(url: str) -> tuple:
    """
    CGC cert pages show a low-res thumbnail until clicked.
    Opens CGC cert page headless in Playwright, clicks the slab image(s) to trigger
    the high-res lightbox/modal, and captures the full-resolution image URLs + HTML.
    """
    pw_profile = str((DATA_DIR / "pw_profile").resolve())
    helper_code = f"""
import json, sys, time
from playwright.sync_api import sync_playwright

url = {json.dumps(url)}
profile_dir = {json.dumps(pw_profile)}
res = {"url": url, "html": "", "highres_urls": [], "error": ""}

with sync_playwright() as p:
    ctx = None
    for ch in ("msedge", "chrome", None):
        try:
            kw = {"headless": True, "viewport": {"width": 1280, "height": 900}}
            if ch: kw["channel"] = ch
            ctx = p.chromium.launch_persistent_context(profile_dir, **kw)
            break
        except Exception:
            pass
    if not ctx:
        print(json.dumps(res))
        sys.exit(0)
    try:
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        seen_hi = []
        def on_resp(resp):
            try:
                ct = (resp.headers.get("content-type") or "").lower()
                if "image/" in ct and resp.status == 200:
                    clen = int(resp.headers.get("content-length") or "0")
                    if clen > 45000 and resp.url not in seen_hi:
                        seen_hi.append(resp.url)
            except Exception:
                pass
        page.on("response", on_resp)
        page.goto(url, wait_until="networkidle", timeout=20000)
        page.wait_for_timeout(1200)
        res["html"] = page.content()

        # Click any slab/cert thumbnail images to trigger CGC's high-res modal
        imgs = page.locator("img").all()
        for im in imgs[:8]:
            try:
                src = (im.get_attribute("src") or "").lower()
                if any(bad in src for bad in ("logo", "icon", "svg", "avatar", "banner")):
                    continue
                if im.is_visible(timeout=400):
                    im.click(timeout=1500)
                    page.wait_for_timeout(1200)
                    for m_im in page.locator("img").all():
                        ms = m_im.get_attribute("src") or ""
                        if ms and ms.startswith("http") and not any(b in ms.lower() for b in ("logo", "icon", "banner")):
                            if ms not in seen_hi:
                                seen_hi.append(ms)
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(300)
            except Exception:
                pass

        res["url"] = page.url
        res["highres_urls"] = seen_hi
    except Exception as e:
        res["error"] = str(e)
    finally:
        ctx.close()

print(json.dumps(res))
"""
    try:
        proc = subprocess.run([sys.executable, "-c", helper_code], capture_output=True, text=True, timeout=35)
        lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
        if not lines:
            return url, "", []
        data = json.loads(lines[-1])
        return data.get("url", url), data.get("html", ""), data.get("highres_urls", [])
    except Exception:
        return url, "", []


@app.post("/api/submissions/{sub_id}/sync-fanatics-collection")
def sync_fanatics_collection(sub_id: int, req: PullFromLinkRequest):
    url = (req.url or "").strip() or "https://www.fanaticscollect.com/collection"
    conn = get_db()
    try:
        sub = conn.execute("SELECT * FROM submissions WHERE id = ?", (sub_id,)).fetchone()
        if not sub:
            raise HTTPException(status_code=404, detail="Submission not found.")
        existing_cards = [dict(r) for r in conn.execute("SELECT * FROM cards WHERE submission_id = ?", (sub_id,)).fetchall()]
    finally:
        conn.close()

    bounds = (req.win_x, req.win_y, req.win_w, req.win_h) if req.win_w and req.win_h else None
    items, final_url, err = fetch_fanatics_collection_via_session(url, window_bounds=bounds)
    if not items:
        return {"success": False, "matched_count": 0, "message": err or "No Fanatics collection items captured. Make sure you're logged in on that page."}

    # Deduplicate items by cert_number or item_url
    by_cert = {}
    fallback_items = []
    for it in items:
        cnum = (it.get("cert_number") or "").strip()
        if cnum:
            prev = by_cert.get(cnum)
            if not prev or (not prev.get("front_img_url") and it.get("front_img_url")) or (not prev.get("item_url") and it.get("item_url")):
                by_cert[cnum] = it
        else:
            fallback_items.append(it)

    matched_count = 0
    photos_downloaded = 0
    conn = get_db()
    try:
        for c in existing_cards:
            c_cert = (c.get("cert_number") or "").strip()
            match = by_cert.get(c_cert) if c_cert else None
            if not match and fallback_items:
                c_num = (c.get("card_number") or "").split("/")[0].lstrip("0").lower()
                c_name_toks = set(re.findall(r"[a-z0-9]{3,}", (c.get("card_name") or "").lower()))
                for fit in fallback_items:
                    t_low = (fit.get("title") or "").lower()
                    if c_num and re.search(rf"#{re.escape(c_num)}\b", t_low) and len(c_name_toks & set(re.findall(r"[a-z0-9]{3,}", t_low))) >= 1:
                        match = fit
                        fallback_items.remove(fit)
                        break
            if not match:
                continue

            new_url = match.get("item_url") or c.get("fanatics_url") or ""
            new_front = "" if req.force_replace else (c.get("cert_front_image") or "")
            new_back = "" if req.force_replace else (c.get("cert_back_image") or "")
            if match.get("front_img_url") and (req.force_replace or not new_front):
                try:
                    dl_f = download_image_to_certs(match["front_img_url"], c_cert or f"fan_{c['id']}", "front")
                    if dl_f:
                        if req.force_replace:
                            delete_upload_if_local(c.get("cert_front_image") or "")
                        new_front = dl_f
                        photos_downloaded += 1
                except Exception:
                    new_front = c.get("cert_front_image") or ""
            if match.get("back_img_url") and (req.force_replace or not new_back):
                try:
                    dl_b = download_image_to_certs(match["back_img_url"], c_cert or f"fan_{c['id']}", "back")
                    if dl_b:
                        if req.force_replace:
                            delete_upload_if_local(c.get("cert_back_image") or "")
                        new_back = dl_b
                except Exception:
                    new_back = c.get("cert_back_image") or ""

            conn.execute(
                """
                UPDATE cards
                SET fanatics_url = COALESCE(NULLIF(?, ''), fanatics_url),
                    pop_report = COALESCE(NULLIF(?, ''), pop_report),
                    cert_front_image = COALESCE(NULLIF(?, ''), cert_front_image),
                    cert_back_image = COALESCE(NULLIF(?, ''), cert_back_image),
                    updated_at = ?
                WHERE id = ?
                """,
                (new_url, str(match.get("pop_report") or "").strip(), new_front, new_back, now_iso(), c["id"]),
            )
            matched_count += 1
        conn.commit()
    finally:
        conn.close()

    return {
        "success": matched_count > 0,
        "captured_items": len(by_cert) + len(fallback_items),
        "matched_count": matched_count,
        "photos_downloaded": photos_downloaded,
        "message": f"Captured {len(by_cert) + len(fallback_items)} Fanatics items — linked {matched_count} cards & downloaded {photos_downloaded} high-res scans!",
    }


class MoveCardRequest(BaseModel):
    target_submission_id: int


@app.post("/api/cards/{card_id}/move")
def move_card_to_submission(card_id: int, req: MoveCardRequest):
    conn = get_db()
    try:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if not card:
            raise HTTPException(status_code=404, detail="Card not found.")
        target_sub = conn.execute("SELECT * FROM submissions WHERE id = ?", (req.target_submission_id,)).fetchone()
        if not target_sub:
            raise HTTPException(status_code=404, detail="Target submission not found.")
        conn.execute(
            "UPDATE cards SET submission_id = ?, updated_at = ? WHERE id = ?",
            (req.target_submission_id, now_iso(), card_id),
        )
        conn.commit()
        return {"moved": True, "card": get_card(card_id), "target_submission": dict(target_sub)}
    finally:
        conn.close()


class BulkMoveRequest(BaseModel):
    card_ids: list[int]
    target_submission_id: int


class BulkDeleteRequest(BaseModel):
    card_ids: list[int]


class BulkDuplicateRequest(BaseModel):
    card_ids: list[int]
    copies: int = 1


class BulkStatusRequest(BaseModel):
    card_ids: list[int]
    status: str


class BulkEditRequest(BaseModel):
    card_ids: list[int]
    set_name: Optional[str] = None
    language: Optional[str] = None
    acquisition_cost: Optional[float] = None
    grading_cost: Optional[float] = None
    shipping_cost: Optional[float] = None
    curated_date: Optional[str] = None


@app.post("/api/cards/bulk-move")
def bulk_move_cards(req: BulkMoveRequest):
    if not req.card_ids:
        return {"moved_count": 0}
    conn = get_db()
    try:
        target_sub = conn.execute("SELECT * FROM submissions WHERE id = ?", (req.target_submission_id,)).fetchone()
        if not target_sub:
            raise HTTPException(status_code=404, detail="Target submission not found.")
        placeholders = ",".join("?" for _ in req.card_ids)
        cur = conn.execute(
            f"UPDATE cards SET submission_id = ?, updated_at = ? WHERE id IN ({placeholders})",
            [req.target_submission_id, now_iso(), *req.card_ids],
        )
        conn.commit()
        return {"moved_count": cur.rowcount, "target_submission": dict(target_sub)}
    finally:
        conn.close()


@app.post("/api/cards/bulk-duplicate")
def bulk_duplicate_cards(req: BulkDuplicateRequest):
    if not req.card_ids:
        return {"duplicated_count": 0, "new_card_ids": []}
    copies = max(1, min(50, int(req.copies or 1)))
    conn = get_db()
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(cards)").fetchall() if r[1] != "id"]
        placeholders = ",".join("?" for _ in req.card_ids)
        rows = conn.execute(
            f"SELECT * FROM cards WHERE id IN ({placeholders})",
            req.card_ids,
        ).fetchall()
        row_map = {r["id"]: dict(r) for r in rows}
        ordered_rows = [row_map[cid] for cid in req.card_ids if cid in row_map]
        ts = now_iso()
        new_ids = []
        col_list_sql = ", ".join(cols)
        val_placeholders = ", ".join("?" for _ in cols)
        for src in ordered_rows:
            for _ in range(copies):
                vals = []
                for c in cols:
                    if c in ("raw_front_image", "raw_back_image", "cert_front_image", "cert_back_image"):
                        vals.append(copy_local_upload(src.get(c) or ""))
                    elif c in ("created_at", "updated_at"):
                        vals.append(ts)
                    else:
                        vals.append(src.get(c))
                cur = conn.execute(f"INSERT INTO cards ({col_list_sql}) VALUES ({val_placeholders})", vals)
                new_ids.append(cur.lastrowid)
        conn.commit()
        return {"duplicated_count": len(new_ids), "new_card_ids": new_ids}
    finally:
        conn.close()


@app.post("/api/cards/bulk-status")
def bulk_update_card_status(req: BulkStatusRequest):
    if not req.card_ids:
        return {"updated_count": 0}
    st = (req.status or "").strip()
    allowed = ("Not Submitted", "In Grading", "Unsold", "Hold", "Listed")
    if st not in allowed:
        raise HTTPException(status_code=400, detail=f"Status must be one of {', '.join(allowed)}.")
    conn = get_db()
    try:
        placeholders = ",".join("?" for _ in req.card_ids)
        cur = conn.execute(
            f"UPDATE cards SET status = ?, sold_price = NULL, sale_source = '', updated_at = ? WHERE id IN ({placeholders})",
            [st, now_iso(), *req.card_ids],
        )
        conn.commit()
        return {"updated_count": cur.rowcount, "status": st}
    finally:
        conn.close()


@app.post("/api/cards/bulk-edit")
def bulk_edit_cards(req: BulkEditRequest):
    if not req.card_ids:
        return {"updated_count": 0}
    updates = []
    params = []
    if req.set_name is not None and req.set_name.strip() != "":
        updates.append("set_name = ?")
        params.append(req.set_name.strip())
    if req.language is not None and req.language.strip() != "":
        updates.append("language = ?")
        params.append(req.language.strip())
        updates.append("language_locked = ?")
        params.append(1)
    if req.acquisition_cost is not None:
        updates.append("acquisition_cost = ?")
        params.append(float(req.acquisition_cost))
    if req.grading_cost is not None:
        updates.append("grading_cost = ?")
        params.append(float(req.grading_cost))
    if req.shipping_cost is not None:
        updates.append("shipping_cost = ?")
        params.append(float(req.shipping_cost))
    if req.curated_date is not None and req.curated_date.strip() != "":
        updates.append("curated_date = ?")
        params.append(req.curated_date.strip())
    if not updates:
        return {"updated_count": 0}
    updates.append("updated_at = ?")
    params.append(now_iso())
    placeholders = ",".join("?" for _ in req.card_ids)
    params.extend(req.card_ids)
    conn = get_db()
    try:
        cur = conn.execute(
            f"UPDATE cards SET {', '.join(updates)} WHERE id IN ({placeholders})",
            params,
        )
        conn.commit()
        return {"updated_count": cur.rowcount}
    finally:
        conn.close()


@app.post("/api/cards/bulk-delete")
def bulk_delete_cards(req: BulkDeleteRequest):
    if not req.card_ids:
        return {"deleted_count": 0}
    conn = get_db()
    try:
        placeholders = ",".join("?" for _ in req.card_ids)
        rows = conn.execute(
            f"SELECT raw_front_image, raw_back_image, cert_front_image, cert_back_image FROM cards WHERE id IN ({placeholders})",
            req.card_ids,
        ).fetchall()
        for r in rows:
            for col in ("raw_front_image", "raw_back_image", "cert_front_image", "cert_back_image"):
                delete_upload_if_local(r[col])
        cur = conn.execute(f"DELETE FROM cards WHERE id IN ({placeholders})", req.card_ids)
        conn.commit()
        cleanup_orphan_uploads()
        return {"deleted_count": cur.rowcount}
    finally:
        conn.close()



@app.delete("/api/cards/{card_id}/image/{side}")
def remove_card_image_slot(card_id: int, side: str):
    col_map = {
        "cert_front": "cert_front_image",
        "cert_back": "cert_back_image",
        "raw_front": "raw_front_image",
        "raw_back": "raw_back_image",
    }
    col = col_map.get((side or "").strip().lower())
    if not col:
        raise HTTPException(status_code=400, detail="Invalid image slot.")
    conn = get_db()
    try:
        card = conn.execute("SELECT id FROM cards WHERE id = ?", (card_id,)).fetchone()
        if not card:
            raise HTTPException(status_code=404, detail="Card not found.")
        conn.execute(f"UPDATE cards SET {col} = '', updated_at = ? WHERE id = ?", (now_iso(), card_id))
        conn.commit()
    finally:
        conn.close()
    cleanup_orphan_uploads()
    return {"removed": True, "card": get_card(card_id)}


@app.delete("/api/cards/{card_id}")
def delete_card(card_id: int):
    conn = get_db()
    try:
        card = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
        if not card:
            raise HTTPException(status_code=404, detail="Card not found.")
        for col in ("raw_front_image", "raw_back_image", "cert_front_image", "cert_back_image"):
            delete_upload_if_local(card[col])
        conn.execute("DELETE FROM cards WHERE id = ?", (card_id,))
        conn.commit()
        cleanup_orphan_uploads()
        return {"deleted": True}
    finally:
        conn.close()


@app.get("/api/infographic/card/{card_id}")
def infographic_card(card_id: int, theme: str = "water"):
    card = get_card(card_id)
    png_bytes = generate_card_infographic(card, UPLOADS_DIR, theme_name=theme)
    return Response(content=png_bytes, media_type="image/png")


def _card_effective_value(c: dict) -> float:
    if (c.get("status") or "").strip() == "Sold" and c.get("sold_price") is not None:
        return float(c["sold_price"])
    if c.get("market_value") is not None:
        return float(c["market_value"])
    if c.get("raw_market_value") is not None:
        return float(c["raw_market_value"])
    if c.get("initial_graded_value") is not None:
        return float(c["initial_graded_value"])
    if c.get("acquisition_cost") is not None:
        return float(c["acquisition_cost"])
    return 0.0


@app.get("/api/infographic/submission/{sub_id}")
def infographic_submission(sub_id: int, theme: str = "water"):
    sub = get_submission(sub_id)
    cards = sub.get("cards", [])
    total_acq = sum(float(c.get("acquisition_cost") or 0) for c in cards)
    total_grd = sum(float(c.get("grading_cost") or 0) for c in cards)
    total_shp = sum(float(c.get("shipping_cost") or 0) for c in cards)
    total_sold = sum(float(c["sold_price"]) for c in cards if c["status"] == "Sold" and c["sold_price"] is not None)
    realized_profit = sum(float(c["profit"]) for c in cards if c.get("profit") is not None)

    stats = {
        "total_cards": len(cards),
        "completed_grading": sum(1 for c in cards if c["status"] != "In Grading"),
        "still_grading": sum(1 for c in cards if c["status"] == "In Grading"),
        "sold_cards": sum(1 for c in cards if c["status"] == "Sold"),
        "total_acquisition_cost": round(total_acq, 2),
        "total_grading_cost": round(total_grd, 2),
        "total_collective_cost": round(total_acq + total_grd + total_shp, 2),
        "total_sold_revenue": round(total_sold, 2),
        "realized_profit": round(realized_profit, 2),
        "total_market_value_unsold": round(sum(
            float(c["market_value"] if c.get("market_value") is not None else (c.get("raw_market_value") or 0))
            for c in cards if c.get("status") != "Sold" and (c.get("market_value") is not None or c.get("raw_market_value") is not None)
        ), 2),
        "est_value_label": "EST. GRADED VALUE (UNSOLD)" if any(c.get("market_value") is not None for c in cards if c.get("status") != "Sold") else "EST. RAW VALUE (UNSOLD)",
        "realized_roi_pct": sub.get("realized_roi_pct"),
        "est_roi_pct": sub.get("est_roi_pct"),
        "overall_roi_pct": sub.get("overall_roi_pct"),
        "gem_rate": sub.get("gem_rate", 0.0),
        "gem_10_count": sub.get("gem_10_count", 0),
        "graded_with_grade_count": sub.get("graded_with_grade_count", 0),
    }
    cards_by_val = sorted(cards, key=lambda c: (_card_effective_value(c), bool(c.get("cert_front_image"))), reverse=True)
    slab_previews = [c["cert_front_image"] for c in cards_by_val if c.get("cert_front_image")]
    raw_previews = [c["raw_front_image"] for c in cards_by_val if c.get("raw_front_image")]
    previews = slab_previews if slab_previews else raw_previews
    featured_lbl = "FEATURED SLABS" if slab_previews else ("FEATURED RAW CARDS" if raw_previews else "FEATURED SLABS")
    subtitle = f"Submitted {sub.get('submitted_date') or 'N/A'}  •  Status: {sub.get('status')}"
    png_bytes = generate_summary_infographic(
        sub["title"],
        subtitle,
        stats,
        sub.get("grade_breakdown", []),
        previews,
        UPLOADS_DIR,
        theme_name=theme,
        company_badge=sub["company"],
        grading_started_date=sub.get("grading_started_date") or "",
        grading_finished_date=sub.get("grading_finished_date") or "",
        featured_label=featured_lbl,
    )
    return Response(content=png_bytes, media_type="image/png")


@app.get("/api/infographic/overall")
def infographic_overall(theme: str = "water"):
    stats = get_stats()
    conn = get_db()
    try:
        cards = [dict(r) for r in conn.execute("SELECT * FROM cards").fetchall()]
    finally:
        conn.close()
    cards_by_val = sorted(cards, key=lambda c: (_card_effective_value(c), bool(c.get("cert_front_image"))), reverse=True)
    slab_previews = [c["cert_front_image"] for c in cards_by_val if c.get("cert_front_image")]
    raw_previews = [c["raw_front_image"] for c in cards_by_val if c.get("raw_front_image")]
    previews = slab_previews if slab_previews else raw_previews
    featured_lbl = "FEATURED SLABS" if slab_previews else ("FEATURED RAW CARDS" if raw_previews else "FEATURED SLABS")
    subtitle = f"All Combined History  •  {stats['total_submissions']} Submissions  •  {stats['total_cards']} Cards Tracked"
    png_bytes = generate_summary_infographic(
        "Complete Grading History",
        subtitle,
        stats,
        stats.get("grade_breakdown", []),
        previews,
        UPLOADS_DIR,
        theme_name=theme,
        featured_label=featured_lbl,
    )
    return Response(content=png_bytes, media_type="image/png")


def infer_company_from_sheet(sheet_name: str, default_fanatics_company: str = "CGC") -> str:
    low = sheet_name.strip().lower()
    if "psa" in low:
        return "PSA"
    if "bgs" in low or "beckett" in low:
        return "Beckett"
    if "cgc" in low:
        return "CGC"
    if "fanatics" in low:
        return default_fanatics_company if default_fanatics_company in ("PSA", "CGC", "Beckett") else "CGC"
    return "PSA"


def format_excel_date(val) -> str:
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d")
    s = str(val).strip()
    if not s or s.lower() == "none":
        return ""
    return s[:10]


@app.post("/api/import-excel")
def import_excel(
    file: UploadFile = File(...),
    fanatics_company: str = Form("CGC"),
):
    if not file.filename or not file.filename.lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(status_code=400, detail="Please upload a valid .xlsx Excel file.")

    raw_bytes = file.file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not read Excel workbook: {exc}")

    conn = get_db()
    submissions_created = 0
    cards_imported = 0

    try:
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            if ws.max_row < 2:
                continue

            headers = {}
            for c in range(1, ws.max_column + 1):
                h = str(ws.cell(1, c).value or "").strip().lower()
                if h:
                    headers[h] = c

            if "card" not in headers:
                continue

            company = infer_company_from_sheet(sheet_name, fanatics_company)
            grouped_rows = {}

            for r in range(2, ws.max_row + 1):
                card_cell = ws.cell(r, headers["card"])
                card_name = str(card_cell.value or "").strip()
                if not card_name or card_name.upper() == "TOTAL":
                    continue

                card_link = card_cell.hyperlink.target if card_cell.hyperlink else ""

                def col_val(key):
                    idx = headers.get(key)
                    return ws.cell(r, idx).value if idx else None

                def col_link(key):
                    idx = headers.get(key)
                    if not idx:
                        return ""
                    cell = ws.cell(r, idx)
                    return cell.hyperlink.target if cell.hyperlink else ""

                shipped_date = format_excel_date(col_val("date shipped"))
                batch_key = shipped_date or "Unscheduled"

                grade_raw = str(col_val("grade received") or "").strip()
                actual_grade = "" if grade_raw.lower() in ("", "not yet graded", "none") else grade_raw

                raw_cost = parse_float(str(col_val("raw cost") or 0), 0.0)
                ship_cost = parse_float(str(col_val("shipping") or 0), 0.0)
                grade_cost = parse_float(str(col_val("grading") or 0), 0.0)
                sold_val = parse_opt_float(str(col_val("sold")) if col_val("sold") is not None else None)

                cert_cell_val = str(col_val("cert") or "").strip()
                cert_hl = col_link("cert")
                cert_raw = cert_hl or cert_cell_val
                cert_num = extract_cert_number(cert_raw)
                cert_url = cert_raw if cert_raw.startswith("http") else build_cert_url(company, cert_num)

                listing_url = card_link or col_link("sold")
                if not listing_url and cert_raw.startswith("http") and "fanatics" in cert_raw.lower():
                    listing_url = cert_raw

                date_finished = format_excel_date(col_val("date grading finished"))
                date_received = format_excel_date(col_val("date received"))
                note_parts = []
                if date_received:
                    note_parts.append(f"Received: {date_received}")
                if date_finished:
                    note_parts.append(f"Grading Finished: {date_finished}")

                card_status = resolve_card_status("In Grading", sold_val, cert_num, actual_grade, listing_url)

                grouped_rows.setdefault(batch_key, []).append({
                    "card_name": card_name,
                    "acquisition_cost": raw_cost,
                    "shipping_cost": ship_cost,
                    "grading_cost": grade_cost,
                    "sold_price": sold_val,
                    "actual_grade": actual_grade,
                    "cert_number": cert_num,
                    "cert_lookup_url": cert_url,
                    "fanatics_url": listing_url,
                    "status": card_status,
                    "notes": " | ".join(note_parts),
                })

            for batch_date, items in grouped_rows.items():
                if not items:
                    continue
                done_cnt = sum(1 for it in items if it["status"] != "In Grading")
                if done_cnt == 0:
                    sub_status = "In Grading"
                elif done_cnt == len(items):
                    sub_status = "Completed"
                else:
                    sub_status = "Partially Graded"

                sub_title = f"{sheet_name} • {batch_date}"
                ts = now_iso()
                cur = conn.execute(
                    """
                    INSERT INTO submissions (title, company, submission_number, submitted_date, status, notes, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sub_title,
                        company,
                        "",
                        "" if batch_date == "Unscheduled" else batch_date,
                        sub_status,
                        f"Imported from {file.filename} ({sheet_name})",
                        ts,
                        ts,
                    ),
                )
                sub_id = cur.lastrowid
                submissions_created += 1

                for it in items:
                    conn.execute(
                        """
                        INSERT INTO cards (
                            submission_id, card_name, acquisition_cost, grading_cost, shipping_cost,
                            cert_number, cert_lookup_url, actual_grade, status, fanatics_url,
                            sold_price, notes, created_at, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            sub_id,
                            it["card_name"],
                            it["acquisition_cost"],
                            it["grading_cost"],
                            it["shipping_cost"],
                            it["cert_number"],
                            it["cert_lookup_url"],
                            it["actual_grade"],
                            it["status"],
                            it["fanatics_url"],
                            it["sold_price"],
                            it["notes"],
                            ts,
                            ts,
                        ),
                    )
                    cards_imported += 1

        conn.commit()
        return {
            "submissions_created": submissions_created,
            "cards_imported": cards_imported,
            "message": f"Imported {cards_imported} cards across {submissions_created} submissions.",
        }
    finally:
        conn.close()


app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")





class OpenExternalRequest(BaseModel):
    url: str


@app.post("/api/open-external")
def open_external_in_default_browser(req: OpenExternalRequest):
    import webbrowser
    u = (req.url or "").strip()
    if not u.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Valid http(s) URL required.")
    webbrowser.open(u)
    return {"ok": True, "url": u}


@app.post("/api/shutdown")
def shutdown_server():
    def _exit_soon():
        time.sleep(0.35)
        os._exit(0)
    threading.Thread(target=_exit_soon, daemon=True).start()
    return {"ok": True, "message": "TCG Grading Vault server is stopping."}


def _read_app_version() -> str:
    ver_file = BASE_DIR / "version.txt"
    if ver_file.exists():
        v = ver_file.read_text("utf-8").strip().lstrip("vV")
        if v:
            return v
    return "0.94.2.04"




# ---------------- TESTER FEEDBACK LOG & GOOGLE FORM AUTO-SUBMIT ----------------
FEEDBACK_LOG_JSON = DATA_DIR / "tester_feedback_log.json"
FEEDBACK_LOG_MD = DATA_DIR / "tester_feedback_log.md"
GOOGLE_FORM_RESPONSE_URL = "https://docs.google.com/forms/d/e/1FAIpQLSddoi_-xtekt2lsy1On-bKlrXEB4KLmMTjoXSpew9PLJTSb1Q/formResponse"


class FeedbackSubmitRequest(BaseModel):
    category: str = "Bug / Issue"
    message: str
    tester_name: str = ""
    page_view: str = ""
    page_title: str = ""
    url_hash: str = ""
    theme: str = ""
    screen_size: str = ""
    app_version: str = ""
    pin_x_pct: Optional[float] = None
    pin_y_pct: Optional[float] = None
    pin_target: str = ""
    pin_section: str = ""


def _read_feedback_entries() -> list:
    if FEEDBACK_LOG_JSON.exists():
        try:
            data = json.loads(FEEDBACK_LOG_JSON.read_text("utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
    return []


def _write_feedback_files(entries: list):
    FEEDBACK_LOG_JSON.write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")
    lines = ["# TCG Grading Vault — Consolidated Tester Feedback Log", ""]
    for idx, e in enumerate(entries, 1):
        lines.append(f"## #{idx} [{e.get('category', 'Issue')}] — {e.get('timestamp', '')}")
        lines.append(f"- **Page:** {e.get('page_title') or e.get('page_view') or 'Unknown'} (`{e.get('page_view', '')}` / `{e.get('url_hash', '')}`)")
        if e.get("tester_name"):
            lines.append(f"- **Tester:** {e['tester_name']}")
        if e.get("app_version"):
            lines.append(f"- **Version / Theme:** v{e['app_version']} ({e.get('theme', '')} {e.get('screen_size', '')})".strip())
        if e.get("pin_target") or e.get("pin_x_pct") is not None:
            pin_coords = f"({e.get('pin_x_pct')}%, {e.get('pin_y_pct')}%)" if e.get("pin_x_pct") is not None else ""
            lines.append(f"- **Pinned Element:** `{e.get('pin_target', '')}` {pin_coords} {('in ' + e['pin_section']) if e.get('pin_section') else ''}".strip())
        lines.append(f"- **Feedback:** {e.get('message', '')}")
        lines.append("")
    FEEDBACK_LOG_MD.write_text("\n".join(lines), encoding="utf-8")


@app.get("/api/feedback")
def get_feedback_log():
    entries = _read_feedback_entries()
    return {"entries": entries}


@app.post("/api/feedback")
def submit_feedback(req: FeedbackSubmitRequest):
    msg = (req.message or "").strip()
    if not msg:
        raise HTTPException(status_code=400, detail="Please enter your feedback message.")
    entries = _read_feedback_entries()
    entry = {
        "id": len(entries) + 1,
        "timestamp": now_iso(),
        "category": (req.category or "Bug / Issue").strip(),
        "tester_name": (req.tester_name or "").strip(),
        "page_view": (req.page_view or "").strip(),
        "page_title": (req.page_title or "").strip(),
        "url_hash": (req.url_hash or "").strip(),
        "theme": (req.theme or "").strip(),
        "screen_size": (req.screen_size or "").strip(),
        "app_version": (req.app_version or "").strip(),
        "pin_x_pct": req.pin_x_pct,
        "pin_y_pct": req.pin_y_pct,
        "pin_target": (req.pin_target or "").strip(),
        "pin_section": (req.pin_section or "").strip(),
        "message": msg,
    }
    entries.append(entry)
    _write_feedback_files(entries)

    form_sent = False
    try:
        pin_str = ""
        if entry["pin_target"] or entry["pin_x_pct"] is not None:
            pin_str = f"{entry['pin_target']} ({entry['pin_x_pct']}%, {entry['pin_y_pct']}%) {entry['pin_section']}".strip()
        theme_screen = f"{entry['theme']} | {entry['screen_size']}".strip(" |")
        form_data = {
            "entry.2031381371": entry["category"],
            "entry.508167964": entry["tester_name"],
            "entry.699517396": f"v{entry['app_version']}" if entry["app_version"] else "",
            "entry.1859531869": f"{entry['page_title']} ({entry['page_view']})".strip(),
            "entry.174020109": entry["url_hash"],
            "entry.1587775637": pin_str,
            "entry.411561931": theme_screen,
            "entry.158392219": entry["message"],
        }
        r_gf = requests.post(GOOGLE_FORM_RESPONSE_URL, data=form_data, timeout=6)
        form_sent = r_gf.status_code in (200, 302)
    except Exception:
        form_sent = False

    return {"ok": True, "entry": entry, "total": len(entries), "google_form_sent": form_sent}


@app.post("/api/feedback/consolidate")
async def consolidate_feedback_files(files: list[UploadFile] = File(...)):
    entries = _read_feedback_entries()
    seen = {(e.get("timestamp", ""), e.get("message", "")) for e in entries}
    added = 0
    for f in files:
        raw = (await f.read()).decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and isinstance(parsed.get("entries"), list):
                parsed = parsed["entries"]
            if isinstance(parsed, list):
                for item in parsed:
                    if isinstance(item, dict) and item.get("message"):
                        key = (item.get("timestamp", ""), item.get("message", ""))
                        if key not in seen:
                            seen.add(key)
                            entries.append(item)
                            added += 1
        except Exception:
            if raw.strip():
                key = (f.filename or "imported", raw.strip()[:200])
                if key not in seen:
                    seen.add(key)
                    entries.append({
                        "id": len(entries) + 1,
                        "timestamp": now_iso(),
                        "category": "Imported Log",
                        "tester_name": f.filename or "",
                        "page_view": "imported",
                        "page_title": f.filename or "Imported Feedback",
                        "message": raw.strip(),
                    })
                    added += 1
    entries.sort(key=lambda x: x.get("timestamp") or "")
    for idx, e in enumerate(entries, 1):
        e["id"] = idx
    _write_feedback_files(entries)
    return {"ok": True, "added": added, "total": len(entries)}


@app.get("/api/feedback/download")
def download_feedback_log():
    entries = _read_feedback_entries()
    _write_feedback_files(entries)
    return Response(
        content=FEEDBACK_LOG_MD.read_bytes(),
        media_type="text/markdown",
        headers={"Content-Disposition": 'attachment; filename="tester_feedback_log.md"'},
    )


@app.get("/api/version")
def get_app_version():
    return {"version": _read_app_version()}


@app.get("/api/check-updates")
def check_github_updates():
    cur_ver = _read_app_version()
    def _ver_tuple(v: str):
        nums = [int(x) for x in re.findall(r"\d+", v or "")]
        return tuple(nums) if nums else (0,)
    try:
        r = requests.get(
            "https://api.github.com/repos/CellbineFiles/tcg-grading-vault/releases",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "TCG-Grading-Vault"},
            timeout=8,
        )
        if r.status_code != 200:
            return {"ok": False, "current_version": cur_ver, "message": f"GitHub returned HTTP {r.status_code}."}
        releases = r.json() or []
        if not releases:
            return {"ok": True, "current_version": cur_ver, "update_available": False, "message": "No releases published on GitHub yet."}
        latest = releases[0]
        tag = (latest.get("tag_name") or "").lstrip("vV").strip()
        assets = latest.get("assets") or []
        dl_url = assets[0].get("browser_download_url") if assets else (latest.get("zipball_url") or latest.get("html_url"))
        is_newer = _ver_tuple(tag) > _ver_tuple(cur_ver)
        return {
            "ok": True,
            "current_version": cur_ver,
            "latest_version": tag or latest.get("name") or "",
            "update_available": is_newer,
            "release_url": latest.get("html_url") or "https://github.com/CellbineFiles/tcg-grading-vault/releases",
            "download_url": dl_url or "",
            "release_title": latest.get("name") or f"v{tag}",
            "message": f"Update available: v{tag}!" if is_newer else f"You're up to date (v{cur_ver}).",
        }
    except Exception as exc:
        return {"ok": False, "current_version": cur_ver, "message": f"Could not reach GitHub: {exc}"}


@app.get("/api/proxy-preview")
def proxy_preview_page(url: str, inline_nav: int = 0):
    from urllib.parse import urljoin, quote
    u = (url or "").strip()
    if not u.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Valid http(s) URL required.")
    if "ebay.com/itm/" in u.lower():
        m_itm = re.search(r"(https?://[^/]+/itm/(?:[^/?#]+/)?\d+)", u, re.I)
        if m_itm:
            u = m_itm.group(1)



    try:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        }
        resp = requests.get(u, headers=headers, timeout=12, allow_redirects=True)
        html = resp.text
        final_url = resp.url
        if any(k in html.lower() for k in ("error page", "pardon our interruption", "just a moment", "verify you are human")):
            try:
                pw_u, pw_html, _ = fetch_html_with_playwright(u, visible=False, max_wait_s=12)
                if pw_html and "error page" not in pw_html.lower():
                    html = pw_html
                    final_url = pw_u or final_url
            except Exception:
                pass
        low_h = html.lower()
        if any(k in low_h for k in ("error page", "something went wrong on our end", "pardon our interruption", "just a moment", "verify you are human")):
            return Response(
                content=f"<html><body style='background:#0f172a;color:#e2e8f0;font-family:sans-serif;padding:24px;'><h3>Preview blocked by site</h3><p><a href='{u}' target='_blank' style='color:#38bdf8;'>Open in external browser ↗</a></p></body></html>",
                media_type="text/html",
            )

        html = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.I | re.S)
        if inline_nav:
            soup = BeautifulSoup(html, "html.parser")
            for b_tag in soup.find_all("base"):
                b_tag.decompose()
            for tag_name, attr in (("img", "src"), ("link", "href"), ("source", "src")):
                for el in soup.find_all(tag_name):
                    val = (el.get(attr) or "").strip()
                    if val and not val.startswith(("data:", "http://", "https://", "blob:")):
                        el[attr] = urljoin(final_url, val)
            for a_tag in soup.find_all("a", href=True):
                raw_href = (a_tag.get("href") or "").strip()
                if not raw_href or raw_href.startswith(("#", "javascript:", "mailto:")):
                    continue
                abs_href = urljoin(final_url, raw_href)
                if abs_href.startswith(("http://", "https://")):
                    a_tag["href"] = f"/api/proxy-preview?inline_nav=1&url={quote(abs_href, safe='')}"
                    if a_tag.has_attr("target"):
                        del a_tag["target"]
            for f_tag in soup.find_all("form"):
                act = (f_tag.get("action") or "").strip()
                if act and not act.startswith(("http://", "https://")):
                    f_tag["action"] = urljoin(final_url, act)
                f_tag["target"] = "_blank"
            nav_script = soup.new_tag("script")
            nav_script.string = f'try{{window.parent.postMessage({{type:"inapp-nav",url:{json.dumps(final_url)}}},"*");}}catch(e){{}}'
            (soup.body or soup).append(nav_script)
            html = str(soup)
        else:
            base_tag = f'<base href="{final_url}" target="_blank" />'
            if "<head" in html.lower():
                html = re.sub(r"<head[^>]*>", lambda m: m.group(0) + base_tag, html, count=1, flags=re.I)
            else:
                html = base_tag + html
        return Response(content=html, media_type="text/html")
    except Exception as exc:
        return Response(
            content=f"<html><body style='background:#0f172a;color:#e2e8f0;font-family:sans-serif;padding:24px;'><h3>Could not load inline preview</h3><p>{exc}</p><p><a href='{u}' target='_blank' style='color:#38bdf8;'>Open in external browser ↗</a></p></body></html>",
            media_type="text/html",
        )

class MultiCardInfographicRequest(BaseModel):
    card_ids: list[int] = []
    theme: str = "water"
    title: str = "Selected Cards Showcase"


@app.post("/api/infographic/cards")
def infographic_multi_cards(req: MultiCardInfographicRequest):
    if not req.card_ids:
        raise HTTPException(status_code=400, detail="Select at least one card.")
    conn = get_db()
    try:
        placeholders = ",".join("?" for _ in req.card_ids)
        rows = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT c.*, s.company AS submission_company, s.title AS submission_title
                FROM cards c JOIN submissions s ON s.id = c.submission_id
                WHERE c.id IN ({placeholders})
                """,
                req.card_ids,
            ).fetchall()
        ]
        rows_sorted = sorted(rows, key=lambda c: (_card_effective_value(c), bool(c.get("cert_front_image"))), reverse=True)
        png_bytes = generate_multi_cards_infographic(rows_sorted, UPLOADS_DIR, theme_name=req.theme, title=req.title, grade_metrics=compute_grade_metrics(rows_sorted))
        return Response(content=png_bytes, media_type="image/png")
    finally:
        conn.close()


def _upgrade_image_url(url: str) -> str:
    u = (url or "").strip()
    if not u:
        return ""
    if "/_next/image" in u:
        try:
            from urllib.parse import parse_qs, urlparse, unquote
            qs = parse_qs(urlparse(u).query)
            raw_u = unquote((qs.get("url") or [""])[0])
            if raw_u.startswith("http"):
                u = raw_u
            elif raw_u.startswith("/"):
                u = urljoin("https://www.fanaticscollect.com", raw_u)
            else:
                u = re.sub(r"([?&])w=\d+", r"\g<1>1200", u)
        except Exception:
            pass
    u = re.sub(r"([?&](?:w|width|h|height|imwidth|max-w|max-h)=)\d{2,3}\b", r"\g<1>1200", u)
    u = re.sub(r"([?&]q=)\d{1,2}\b", r"\g<1>90", u)
    u = re.sub(r"(tr[:=]w-)\d{2,3}\b", r"\g<1>1200", u)
    u = re.sub(r"/s-l(?:64|96|140|225|300|400|500)\.", "/s-l1600.", u)
    return u


@app.get("/")
def serve_index():
    return FileResponse(str(STATIC_DIR / "index.html"))
