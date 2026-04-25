import os
import threading
import time
import sqlite3
import glob
import shutil
from datetime import date
from typing import Optional, List, Tuple

import pyautogui
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import FileResponse
from pydantic import BaseModel

# ========================= Fooocus GUI Coordinates =========================
# (Keep your proven coordinates; only logic improvements + DB/queue/credits added)
X_PROMPT = 294
Y_PROMPT = 889
X_NEGATIVE = 1265
Y_NEGATIVE = 708
X_GENERATE = 1117
Y_GENERATE = 906

X_RESET = 1656
Y_RESET = 239

X_PRESET_PLAYGROUND = 1284
Y_PRESET_PLAYGROUND = 457
X_PRESET_PONY = 1284
Y_PRESET_PONY = 493
X_PRESET_REALISTIC = 1273
Y_PRESET_REALISTIC = 526

# ========================= Paths =========================
FOOOCUS_OUTPUT_DIR = r"E:\pinokio\api\Fooocus\outputs"
GENERATED_DIR = r"E:\fooocus_api_system\generated_images"
FLAG_DIR = r"E:\fooocus_api_system\flags"
PROGRESS_DIR = r"E:\fooocus_api_system\progress"

os.makedirs(GENERATED_DIR, exist_ok=True)
os.makedirs(FLAG_DIR, exist_ok=True)
os.makedirs(PROGRESS_DIR, exist_ok=True)

DB_PATH = os.environ.get('FOOOCUS_DB_PATH', 'fooocus_api.db')

# ========================= Progress (server side) =========================
TOTAL_STEPS = 30
MAX_WAIT_SECONDS = 180.0  # overall timeout; adjust to your GPU speed
STEP_INTERVAL = MAX_WAIT_SECONDS / TOTAL_STEPS


# ========================= Preset switch =========================
def apply_style(style: Optional[str]):
    s = (style or "realistic").lower().strip()
    print(f"[STYLE] switch => {s}")

    pyautogui.click(X_RESET, Y_RESET)
    time.sleep(0.25)

    if s == "pony":
        pyautogui.click(X_PRESET_PONY, Y_PRESET_PONY)
    elif s == "playground":
        pyautogui.click(X_PRESET_PLAYGROUND, Y_PRESET_PLAYGROUND)
    else:
        pyautogui.click(X_PRESET_REALISTIC, Y_PRESET_REALISTIC)

    time.sleep(0.35)


def generate_images_with_progress(
    prompt: str,
    negative: str,
    steps: int,
    width: int,
    height: int,
    seed: int,
    style: str,
    progress_file: str,
) -> List[str]:
    """
    Single-image mode:
      - Fill prompt/negative, click Generate
      - Poll Fooocus outputs for new PNG
      - Write progress_file (1..TOTAL_STEPS) as a fallback progress
    """
    apply_style(style)

    # prompt
    pyautogui.click(X_PROMPT, Y_PROMPT)
    time.sleep(0.2)
    pyautogui.hotkey("ctrl", "a")
    pyautogui.typewrite(prompt)

    # negative
    pyautogui.click(X_NEGATIVE, Y_NEGATIVE)
    time.sleep(0.2)
    pyautogui.hotkey("ctrl", "a")
    pyautogui.typewrite(negative or "")

    # click generate
    pyautogui.click(X_GENERATE, Y_GENERATE)

    # snapshot before
    before = set(glob.glob(os.path.join(FOOOCUS_OUTPUT_DIR, "**/*.png"), recursive=True))

    start_time = time.time()
    found_files: List[str] = []

    for step in range(1, TOTAL_STEPS + 1):
        try:
            with open(progress_file, "w", encoding="utf-8") as f:
                f.write(str(step))
        except Exception:
            pass

        now = set(glob.glob(os.path.join(FOOOCUS_OUTPUT_DIR, "**/*.png"), recursive=True))
        new_files = list(now - before)
        if new_files:
            new_files.sort(key=os.path.getctime, reverse=True)
            found_files = new_files[:1]
            break

        if time.time() - start_time > MAX_WAIT_SECONDS:
            break

        time.sleep(STEP_INTERVAL)

    # last check
    if not found_files:
        now = set(glob.glob(os.path.join(FOOOCUS_OUTPUT_DIR, "**/*.png"), recursive=True))
        new_files = list(now - before)
        if new_files:
            new_files.sort(key=os.path.getctime, reverse=True)
            found_files = new_files[:1]

    if not found_files:
        raise Exception("Fooocus did not produce an image before timeout")

    try:
        with open(progress_file, "w", encoding="utf-8") as f:
            f.write(str(TOTAL_STEPS))
    except Exception:
        pass

    return found_files


# ========================= FastAPI Models =========================
class GenerateRequest(BaseModel):
    prompt: str
    chat_id: int
    style: Optional[str] = "realistic"
    negative_prompt: Optional[str] = ""
    steps: int = 30
    width: int = 896
    height: int = 1152
    seed: int = -1


class GenerateResponse(BaseModel):
    job_id: int
    status: str
    message: str


class AddCreditsRequest(BaseModel):
    chat_id: int
    credits: int


class UserInfoResponse(BaseModel):
    chat_id: int
    credits: int
    daily_left: int
    vip: bool


class QueueInfoResponse(BaseModel):
    pending: int
    running: int


class HistoryItem(BaseModel):
    job_id: int
    image_path: str
    created_at: str
    style: str


app = FastAPI()


@app.on_event("startup")
def on_startup():
    init_db()
    ensure_default_user()
    reset_daily_limit()
    start_worker()
    print(">>> server started")


# ========================= DB =========================
def get_conn():
    return sqlite3.connect(DB_PATH, check_same_thread=False)


def _table_cols(conn: sqlite3.Connection, table: str) -> List[str]:
    c = conn.cursor()
    c.execute(f"PRAGMA table_info({table})")
    return [row[1] for row in c.fetchall()]


def init_db():
    conn = get_conn()
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS api_users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            api_key TEXT UNIQUE,
            daily_limit INTEGER DEFAULT 0,
            used_today INTEGER DEFAULT 0,
            last_reset DATE,
            points INTEGER DEFAULT 0,
            last_signin DATE,
            vip_level INTEGER DEFAULT 0,
            vip_expire TEXT
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            chat_id INTEGER,
            prompt TEXT,
            style TEXT,
            negative_prompt TEXT,
            steps INTEGER,
            width INTEGER,
            height INTEGER,
            seed INTEGER,
            status TEXT,
            image_path TEXT,
            charge_source TEXT DEFAULT 'points',   -- 'points' or 'daily' or 'none'
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Migrations for older DBs
    cols = _table_cols(conn, "jobs")
    if "style" not in cols:
        c.execute("ALTER TABLE jobs ADD COLUMN style TEXT DEFAULT 'realistic'")
    if "charge_source" not in cols:
        c.execute("ALTER TABLE jobs ADD COLUMN charge_source TEXT DEFAULT 'points'")

    conn.commit()
    conn.close()


def ensure_default_user():
    conn = get_conn()
    c = conn.cursor()
    c.execute("SELECT id FROM api_users WHERE api_key='TEST_API_KEY_123'")
    if not c.fetchone():
        c.execute("""
            INSERT INTO api_users (api_key, daily_limit, used_today, last_reset, points, vip_level)
            VALUES ('TEST_API_KEY_123', 0, 0, ?, 0, 0)
        """, (str(date.today()),))
        conn.commit()
    conn.close()


def reset_daily_limit():
    today = str(date.today())
    conn = get_conn()
    c = conn.cursor()
    c.execute("SELECT id, last_reset FROM api_users")
    for uid, last in c.fetchall():
        if last != today:
            c.execute("""
                UPDATE api_users
                SET used_today = 0,
                    last_reset = ?
                WHERE id = ?
            """, (today, uid))
    conn.commit()
    conn.close()


def get_user_by_key(api_key: str) -> Tuple[int, int, int, int, int, Optional[str]]:
    """
    returns: (uid, daily_limit, used_today, points, vip_level, vip_expire)
    """
    conn = get_conn()
    c = conn.cursor()
    c.execute(
        "SELECT id, daily_limit, used_today, points, vip_level, vip_expire FROM api_users WHERE api_key=?",
        (api_key,),
    )
    row = c.fetchone()
    conn.close()
    if not row:
        raise HTTPException(401, "API key invalid")
    return row


def is_vip(vip_level: int, vip_expire: Optional[str]) -> bool:
    if vip_level != 1:
        return False
    if not vip_expire:
        return True
    try:
        # yyyy-mm-dd
        y, m, d = map(int, vip_expire.split("-"))
        return date.today() <= date(y, m, d)
    except Exception:
        return True


def charge_for_job(uid: int) -> str:
    """
    Deduct 1 usage:
      - VIP => no charge ('none')
      - points (credits) => points -= 1
      - else daily quota => used_today += 1
    returns charge_source: 'none' | 'points' | 'daily'
    """
    conn = get_conn()
    c = conn.cursor()

    c.execute("SELECT daily_limit, used_today, points, vip_level, vip_expire FROM api_users WHERE id=?", (uid,))
    row = c.fetchone()
    if not row:
        conn.close()
        raise HTTPException(401, "User not found")

    daily_limit, used_today, points, vip_level, vip_expire = row
    if is_vip(vip_level, vip_expire):
        conn.close()
        return "none"

    if points and points > 0:
        c.execute("UPDATE api_users SET points = points - 1 WHERE id=?", (uid,))
        conn.commit()
        conn.close()
        return "points"

    if used_today < (daily_limit or 0):
        c.execute("UPDATE api_users SET used_today = used_today + 1 WHERE id=?", (uid,))
        conn.commit()
        conn.close()
        return "daily"

    conn.close()
    raise HTTPException(429, "Insufficient credits / quota")


def refund_charge(uid: int, charge_source: str):
    if charge_source not in ("points", "daily"):
        return
    conn = get_conn()
    c = conn.cursor()
    if charge_source == "points":
        c.execute("UPDATE api_users SET points = points + 1 WHERE id=?", (uid,))
    else:
        c.execute("UPDATE api_users SET used_today = MAX(used_today - 1, 0) WHERE id=?", (uid,))
    conn.commit()
    conn.close()


def create_job(uid: int, chat_id: int, req: GenerateRequest, charge_source: str) -> int:
    conn = get_conn()
    c = conn.cursor()
    style = (req.style or "realistic").lower().strip()
    c.execute(
        """
        INSERT INTO jobs (
            user_id, chat_id,
            prompt, style,
            negative_prompt,
            steps, width, height, seed,
            status, image_path, charge_source
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', '', ?)
        """,
        (
            uid,
            chat_id,
            req.prompt,
            style,
            req.negative_prompt or "",
            req.steps,
            req.width,
            req.height,
            req.seed,
            charge_source,
        ),
    )
    jid = c.lastrowid
    conn.commit()
    conn.close()
    return jid


def next_job():
    conn = get_conn()
    c = conn.cursor()
    c.execute(
        """
        SELECT id, user_id, chat_id,
               prompt, style,
               negative_prompt, steps, width, height, seed,
               charge_source
        FROM jobs
        WHERE status='pending'
        ORDER BY created_at ASC
        LIMIT 1
        """
    )
    row = c.fetchone()
    conn.close()
    return row


def update_job(jid: int, status: str, path: str = ""):
    conn = get_conn()
    c = conn.cursor()
    c.execute("UPDATE jobs SET status=?, image_path=? WHERE id=?", (status, path, jid))
    conn.commit()
    conn.close()


# ========================= Worker Thread =========================
def worker_loop():
    print(">>> Worker started")
    while True:
        job = next_job()
        if not job:
            time.sleep(0.8)
            continue

        (
            jid, uid, chat_id,
            prompt, style,
            negative, steps, width, height, seed,
            charge_source
        ) = job

        style = (style or "realistic").lower().strip()
        update_job(jid, "running", "")

        progress_file = os.path.join(PROGRESS_DIR, f"progress_{chat_id}.txt")

        try:
            with open(progress_file, "w", encoding="utf-8") as f:
                f.write("0")
        except Exception:
            pass

        error_msg = ""
        try:
            images = generate_images_with_progress(
                prompt=prompt,
                negative=negative or "",
                steps=steps,
                width=width,
                height=height,
                seed=seed,
                style=style,
                progress_file=progress_file,
            )

            final_paths = []
            for idx, src in enumerate(images):
                ext = os.path.splitext(src)[1] or ".png"
                dst = os.path.join(GENERATED_DIR, f"{jid}_{idx}{ext}")
                shutil.copyfile(src, dst)
                final_paths.append(dst)

            path_str = final_paths[0] if final_paths else ""
            update_job(jid, "done", path_str)

        except Exception as e:
            error_msg = str(e)
            print("[Worker Error]", error_msg)
            update_job(jid, "error", error_msg)
            # refund credits/quota on failure
            refund_charge(uid, charge_source)

        finally:
            # cleanup progress file
            try:
                if os.path.exists(progress_file):
                    os.remove(progress_file)
            except Exception:
                pass

            # IMPORTANT: always create a flag, so bot never hangs
            try:
                flag_path = os.path.join(FLAG_DIR, f"flag_{chat_id}_{jid}.flag")
                with open(flag_path, "w", encoding="utf-8") as f:
                    f.write("1")
            except Exception:
                pass


def start_worker():
    t = threading.Thread(target=worker_loop, daemon=True)
    t.start()


# ========================= API =========================
@app.post("/generate", response_model=GenerateResponse)
def generate(req: GenerateRequest, x_api_key: str = Header(...)):
    uid, daily_limit, used_today, points, vip_level, vip_expire = get_user_by_key(x_api_key)

    # charge (VIP => none)
    charge_source = charge_for_job(uid)

    jid = create_job(uid, req.chat_id, req, charge_source)
    return GenerateResponse(job_id=jid, status="pending", message="queued")


@app.get("/image/{jid}")
def get_image(jid: int):
    conn = get_conn()
    c = conn.cursor()
    c.execute("SELECT image_path, status FROM jobs WHERE id=?", (jid,))
    row = c.fetchone()
    conn.close()
    if not row:
        raise HTTPException(404, "Job not found")
    image_path, status = row
    if status != "done" or not image_path:
        raise HTTPException(404, "Image not ready")
    return FileResponse(image_path)


@app.get("/queue", response_model=QueueInfoResponse)
def queue():
    conn = get_conn()
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM jobs WHERE status='pending'")
    pending = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM jobs WHERE status='running'")
    running = c.fetchone()[0]
    conn.close()
    return QueueInfoResponse(pending=pending, running=running)


@app.get("/user/{chat_id}", response_model=UserInfoResponse)
def user_info(chat_id: int, x_api_key: str = Header(...)):
    uid, daily_limit, used_today, points, vip_level, vip_expire = get_user_by_key(x_api_key)
    vip = is_vip(vip_level, vip_expire)
    daily_left = max(0, (daily_limit or 0) - (used_today or 0))
    credits = int(points or 0)
    return UserInfoResponse(chat_id=chat_id, credits=credits, daily_left=daily_left, vip=vip)


@app.get("/history/{chat_id}", response_model=list[HistoryItem])
def history(chat_id: int, x_api_key: str = Header(...), limit: int = 5):
    _ = get_user_by_key(x_api_key)  # auth only
    limit = max(1, min(int(limit), 20))
    conn = get_conn()
    c = conn.cursor()
    c.execute(
        """
        SELECT id, image_path, created_at, style
        FROM jobs
        WHERE chat_id=? AND status='done' AND image_path IS NOT NULL AND image_path!=''
        ORDER BY id DESC
        LIMIT ?
        """,
        (chat_id, limit),
    )
    rows = c.fetchall()
    conn.close()
    return [
        HistoryItem(job_id=r[0], image_path=r[1], created_at=r[2], style=r[3] or "")
        for r in rows
    ]


@app.post("/admin/add_credits")
def admin_add_credits(req: AddCreditsRequest, x_admin_key: str = Header(...)):
    """
    Simple admin endpoint to add credits (points) automatically after payment.
    Protect with your own ADMIN key.
    """
    ADMIN_KEY = os.environ.get("FOOOCUS_ADMIN_KEY", "CHANGE_ME_ADMIN_KEY")
    if x_admin_key != ADMIN_KEY:
        raise HTTPException(403, "Admin key invalid")

    if req.credits == 0:
        return {"ok": True, "added": 0}

    conn = get_conn()
    c = conn.cursor()

    # locate user by api_key (single user in your current design)
    c.execute("SELECT id FROM api_users WHERE api_key='TEST_API_KEY_123'")
    row = c.fetchone()
    if not row:
        conn.close()
        raise HTTPException(404, "User not found")

    uid = row[0]
    c.execute("UPDATE api_users SET points = points + ? WHERE id=?", (int(req.credits), uid))
    conn.commit()
    conn.close()
    return {"ok": True, "added": int(req.credits)}
