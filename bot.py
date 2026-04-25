import asyncio
import os
import re
import sqlite3
from datetime import date, datetime, timedelta
from io import BytesIO
from typing import Optional, Tuple, List

import aiohttp
import pyautogui
import pytesseract
from PIL import ImageFile, Image

from aiogram import Bot, Dispatcher, types
from aiogram.enums import ParseMode
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command
from aiogram.types import (
    FSInputFile,
    BufferedInputFile,
    InputMediaPhoto,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from aiogram.exceptions import TelegramBadRequest

# ========================= CONFIG =========================

TOKEN = os.getenv("TG_BOT_TOKEN", "8542283786:AAG0afzXCo6O0YcPf7aPdM3lQuXiCKxgiz0")
PROXY_URL = os.getenv("TG_PROXY_URL", "http://127.0.0.1:7897")  # "" to disable

SERVER_URL = os.getenv("FOOOCUS_API_URL", "http://127.0.0.1:8000")
API_KEY = os.getenv("FOOOCUS_API_KEY", "TEST_API_KEY_123")

DB_PATH = os.getenv("FOOOCUS_DB_PATH", "fooocus_api.db")
FLAG_DIR = os.getenv("FOOOCUS_FLAG_DIR", r"E:\\fooocus_api_system\\flags")

# Welcome images directory (put your promo images here)
WELCOME_DIR = os.getenv("WELCOME_DIR", r"E:\\fooocus_api_system\\welcome")

# Preview region: left-top (361,146) right-bottom (1043,824)
PREVIEW_REGION = (361, 146, 1043 - 361, 824 - 146)

# Progress bar / step text region (Sampling step X/30)
PROGRESS_REGION = (999, 852, 210, 23)

# Support contact (manual payment)
SUPPORT_CONTACT = os.getenv("SUPPORT_CONTACT", "@your_support_username")
# PayPal (set your PayPal.Me or checkout URL here)
# PayPal (set your PayPal.Me or checkout URL here)
PAYPAL_LINK = os.getenv("PAYPAL_LINK", "https://www.paypal.me/insane313em")

PAYMENT_TEXT = (
    "💳 <b>Buy Credits</b>\n\n"
    "Starter: <b>$5</b> → <b>50 credits</b>\n"
    "Pro: <b>$15</b> → <b>200 credits</b>\n"
    "Ultra: <b>$30</b> → <b>500 credits</b>\n\n"
    f"🔗 Pay with PayPal: <a href='{PAYPAL_LINK}'>Click here</a>\n\n"
    "✅ After payment, send your <b>PayPal Transaction ID</b> + your <b>Telegram ID</b> to support for auto top-up.\n"
    f"Support: {SUPPORT_CONTACT}"
)

# Tesseract path
pytesseract.pytesseract.tesseract_cmd = os.getenv("TESSERACT_CMD", r"C:\\Program Files\\Tesseract-OCR\\tesseract.exe")

# Allow PIL to read partially-written files (helps when files are still being saved)
ImageFile.LOAD_TRUNCATED_IMAGES = True

# Default style
DEFAULT_STYLE = "realistic"

# OCR polling
OCR_INTERVAL = 1.0
FIRST_PREVIEW_WAIT = 8.0   # wait for "preparing/step" to show before first preview
JOB_MAX_WAIT = 15 * 60     # 15 minutes max per job (safe)

# Content policy (simple keyword ban)
BANNED_KEYWORDS = [
    # illegal / harmful / minors
    "child", "kid", "underage", "loli", "lolita", "minor", "teen", "young girl",
    "rape", "sexual assault", "incest", "bestiality",
    "gun", "bomb", "explosive", "how to make a bomb",
    # hate / extremism (basic)
    "nazi", "kkk",
]
# If user triggers banned keywords too many times, temporary ban
MAX_STRIKES = 3
BAN_HOURS = 24

# ========================= BOT SETUP =========================

tg_session = AiohttpSession(proxy=PROXY_URL) if str(PROXY_URL).strip() else AiohttpSession()
bot = Bot(
    token=TOKEN,
    session=tg_session,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)
dp = Dispatcher()

# Per-user style selection (in-memory)
USER_STYLES: dict[int, str] = {}
LAST_PROGRESS = None  # {"status": "...", "percent": int, "step": int, "total": int}

# Simple state flags (avoid “any message triggers generation”)
WAITING_PROMPT: set[int] = set()
RUNNING_USERS: set[int] = set()

# ========================= DB HELPERS =========================

def db_conn():
    return sqlite3.connect(DB_PATH)

def db_get(sql: str, params=()):
    conn = db_conn()
    cur = conn.cursor()
    cur.execute(sql, params)
    row = cur.fetchone()
    conn.close()
    return row

def db_all(sql: str, params=()):
    conn = db_conn()
    cur = conn.cursor()
    cur.execute(sql, params)
    rows = cur.fetchall()
    conn.close()
    return rows

def db_exec(sql: str, params=()):
    conn = db_conn()
    cur = conn.cursor()
    cur.execute(sql, params)
    conn.commit()
    conn.close()

def init_bot_tables():
    # Telegram users (credits, rules, strikes)
    db_exec("""
        CREATE TABLE IF NOT EXISTS tg_users (
            tg_id INTEGER PRIMARY KEY,
            credits INTEGER DEFAULT 3,
            points INTEGER DEFAULT 0,
            vip_level INTEGER DEFAULT 0,
            vip_expire TEXT,
            strikes INTEGER DEFAULT 0,
            banned INTEGER DEFAULT 0,
            ban_reason TEXT DEFAULT '',
            banned_until TEXT,
            last_signin DATE,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
""")
    # --- DB migration for older tg_users table (fix "no such column: banned") ---
    conn = db_conn()
    cur = conn.cursor()
    try:
        cur.execute("PRAGMA table_info(tg_users)")
        cols = {r[1] for r in cur.fetchall()}
        if "credits" not in cols:
            cur.execute("ALTER TABLE tg_users ADD COLUMN credits INTEGER DEFAULT 3")
        if "points" not in cols:
            cur.execute("ALTER TABLE tg_users ADD COLUMN points INTEGER DEFAULT 0")
        if "vip_level" not in cols:
            cur.execute("ALTER TABLE tg_users ADD COLUMN vip_level INTEGER DEFAULT 0")
        if "vip_expire" not in cols:
            cur.execute("ALTER TABLE tg_users ADD COLUMN vip_expire TEXT")
        if "strikes" not in cols:
            cur.execute("ALTER TABLE tg_users ADD COLUMN strikes INTEGER DEFAULT 0")
        if "banned" not in cols:
            cur.execute("ALTER TABLE tg_users ADD COLUMN banned INTEGER DEFAULT 0")
        if "ban_reason" not in cols:
            cur.execute("ALTER TABLE tg_users ADD COLUMN ban_reason TEXT DEFAULT ''")
        if "banned_until" not in cols:
            cur.execute("ALTER TABLE tg_users ADD COLUMN banned_until TEXT")
        if "last_signin" not in cols:
            cur.execute("ALTER TABLE tg_users ADD COLUMN last_signin DATE")
        if "created_at" not in cols:
            cur.execute("ALTER TABLE tg_users ADD COLUMN created_at DATETIME DEFAULT CURRENT_TIMESTAMP")
        conn.commit()
    except Exception:
        # If ALTER TABLE fails (rare), ignore; bot will still run for new DBs.
        pass
    finally:
        conn.close()

    # History (store last images)
    db_exec("""
        CREATE TABLE IF NOT EXISTS tg_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tg_id INTEGER,
            job_id INTEGER,
            style TEXT,
            prompt TEXT,
            image_path TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)

def ensure_user(tg_id: int):
    row = db_get("SELECT tg_id FROM tg_users WHERE tg_id=?", (tg_id,))
    if not row:
        db_exec("INSERT INTO tg_users (tg_id, credits, points) VALUES (?, ?, ?)", (tg_id, 3, 0))

def get_user_row(tg_id: int):
    ensure_user(tg_id)
    return db_get("SELECT credits, points, vip_level, vip_expire, strikes, banned_until, last_signin FROM tg_users WHERE tg_id=?", (tg_id,))

def is_user_vip(tg_id: int) -> bool:
    row = get_user_row(tg_id)
    if not row:
        return False
    _, _, vip_level, vip_expire, *_ = row
    if vip_level != 1:
        return False
    if not vip_expire:
        return True
    try:
        return datetime.strptime(vip_expire, "%Y-%m-%d") >= datetime.today()
    except Exception:
        return True

def get_credits(tg_id: int) -> int:
    row = get_user_row(tg_id)
    return int(row[0]) if row else 0

def add_credits(tg_id: int, n: int):
    ensure_user(tg_id)
    db_exec("UPDATE tg_users SET credits = credits + ? WHERE tg_id=?", (n, tg_id))

def spend_credits(tg_id: int, n: int) -> bool:
    if is_user_vip(tg_id):
        return True
    ensure_user(tg_id)
    credits = get_credits(tg_id)
    if credits < n:
        return False
    db_exec("UPDATE tg_users SET credits = credits - ? WHERE tg_id=?", (n, tg_id))
    return True

def add_points(tg_id: int, n: int):
    ensure_user(tg_id)
    db_exec("UPDATE tg_users SET points = points + ? WHERE tg_id=?", (n, tg_id))

def add_strike_and_maybe_ban(tg_id: int) -> Tuple[int, Optional[datetime]]:
    ensure_user(tg_id)
    row = db_get("SELECT strikes FROM tg_users WHERE tg_id=?", (tg_id,))
    strikes = int(row[0]) if row else 0
    strikes += 1
    banned_until = None
    if strikes >= MAX_STRIKES:
        banned_until = datetime.now() + timedelta(hours=BAN_HOURS)
        db_exec(
            "UPDATE tg_users SET strikes=?, banned_until=? WHERE tg_id=?",
            (strikes, banned_until.strftime("%Y-%m-%d %H:%M:%S"), tg_id),
        )
    else:
        db_exec("UPDATE tg_users SET strikes=? WHERE tg_id=?", (strikes, tg_id))
    return strikes, banned_until

def is_banned(tg_id: int) -> Tuple[bool, Optional[str]]:
    row = get_user_row(tg_id)
    if not row:
        return False, None
    banned_until = row[5]
    if not banned_until:
        return False, None
    try:
        until_dt = datetime.strptime(banned_until, "%Y-%m-%d %H:%M:%S")
        if until_dt > datetime.now():
            return True, banned_until
        # expired -> clear ban and strikes reset
        db_exec("UPDATE tg_users SET banned_until=NULL, strikes=0 WHERE tg_id=?", (tg_id,))
        return False, None
    except Exception:
        return False, None

def record_history(tg_id: int, job_id: int, style: str, prompt: str, image_path: str):
    ensure_user(tg_id)
    db_exec(
        "INSERT INTO tg_history (tg_id, job_id, style, prompt, image_path) VALUES (?, ?, ?, ?, ?)",
        (tg_id, job_id, style, prompt[:500], image_path),
    )

def last_history(tg_id: int, limit: int = 5):
    ensure_user(tg_id)
    return db_all(
        "SELECT job_id, style, prompt, image_path, created_at FROM tg_history WHERE tg_id=? ORDER BY id DESC LIMIT ?",
        (tg_id, limit),
    )

# ========================= UI (ENGLISH) =========================

def main_menu():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🍭 Generate", callback_data="gen")],
            [InlineKeyboardButton(text="🎨 Style", callback_data="style_menu")],
            [InlineKeyboardButton(text="💰 Balance", callback_data="balance")],
            [InlineKeyboardButton(text="🧾 Queue", callback_data="queue")],
            [InlineKeyboardButton(text="🕘 History (last 5)", callback_data="history")],
            [InlineKeyboardButton(text="📜 Rules / Disclaimer", callback_data="rules")],
            [InlineKeyboardButton(text="💳 Buy credits", callback_data="pay")],
            [InlineKeyboardButton(text="📅 Daily check-in (+3)", callback_data="sign")],
        ]
    )

def style_menu():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📸 Realistic", callback_data="style_realistic")],
            [InlineKeyboardButton(text="🍑 Pony (Anime)", callback_data="style_pony")],
            [InlineKeyboardButton(text="📚 Playground (Magazine)", callback_data="style_playground")],
            [InlineKeyboardButton(text="⬅️ Back", callback_data="back_main")],
        ]
    )

def rules_text() -> str:
    return (
        "<b>Rules / Disclaimer</b>\n\n"
        "1) No illegal content.\n"
        "2) No sexual content involving minors (zero tolerance).\n"
        "3) No hate / extremist propaganda.\n"
        "4) No instructions for violence or weapons.\n\n"
        "If you trigger banned keywords repeatedly, you will be temporarily banned.\n"
        "By using this bot, you agree to these rules."
    )

# ========================= CONTENT FILTER =========================

def normalize_text(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower()).strip()

def check_prompt_allowed(prompt: str) -> Tuple[bool, Optional[str]]:
    p = normalize_text(prompt)
    for kw in BANNED_KEYWORDS:
        if kw in p:
            return False, kw
    return True, None

# ========================= PREVIEW & OCR =========================

def capture_preview() -> BufferedInputFile:
    img = pyautogui.screenshot(region=PREVIEW_REGION)
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return BufferedInputFile(buf.getvalue(), filename="preview.jpg")

def read_progress_ocr():
    """
    Reads from PROGRESS_REGION:
      - 'preparing' / 'prepare' => preparing
      - 'step X/30' => running with computed percent
    """
    global LAST_PROGRESS
    try:
        img = pyautogui.screenshot(region=PROGRESS_REGION)
    except Exception:
        return LAST_PROGRESS

    try:
        text = pytesseract.image_to_string(img, config="--psm 7").lower().strip()
    except Exception:
        return LAST_PROGRESS

    if not text:
        return LAST_PROGRESS

    if "preparing" in text or "prepare" in text:
        info = {"status": "preparing", "percent": 1, "step": 0, "total": 30}
        LAST_PROGRESS = info
        return info

    m = re.search(r"step\s*(\d+)\s*/\s*(\d+)", text)
    if m:
        step = int(m.group(1))
        total = int(m.group(2)) or 30
        step = max(0, min(step, total))
        percent = int(step / total * 100)
        info = {"status": "running", "percent": percent, "step": step, "total": total}
        LAST_PROGRESS = info
        return info

    return LAST_PROGRESS

def build_caption(style: str, info: Optional[dict], queue_ahead: Optional[int] = None) -> str:
    style_name = style
    if not info:
        status = "Preparing..."
        percent = 1
        step = 0
        total = 30
    else:
        status = "Preparing..." if info.get("status") == "preparing" else "Generating..."
        percent = int(info.get("percent", 1))
        step = int(info.get("step", 0))
        total = int(info.get("total", 30))

    if percent < 1:
        percent = 1
    if percent > 100:
        percent = 100

    qline = ""
    if queue_ahead is not None:
        qline = f"\n👥 Ahead of you: <b>{queue_ahead}</b>"

    return (
        f"🎨 Style: <b>{style_name}</b>\n"
        f"⏳ Status: <b>{status}</b>{qline}\n"
        f"📈 Progress: <b>{percent}%</b>  <code>({step}/{total})</code>"
    )

# ========================= TELEGRAM SEND HELPERS =========================

async def send_photo_stable(chat_id: int, path: str, caption: Optional[str] = None):
    """
    Try sending as photo directly.
    If Telegram returns IMAGE_PROCESS_FAILED, re-encode to JPEG in-memory and retry (still send_photo).
    """
    try:
        await bot.send_photo(chat_id=chat_id, photo=FSInputFile(path), caption=caption)
        return
    except TelegramBadRequest as e:
        if "IMAGE_PROCESS_FAILED" not in str(e):
            raise
    # fallback: re-encode
    img = Image.open(path)
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=92)
    await bot.send_photo(
        chat_id=chat_id,
        photo=BufferedInputFile(buf.getvalue(), filename="result.jpg"),
        caption=caption,
    )

async def send_welcome_images(chat_id: int):
    """
    Send welcome images (<=10). If media_group fails, fallback to sending first image.
    """
    if not os.path.exists(WELCOME_DIR):
        return

    files = [f for f in os.listdir(WELCOME_DIR) if f.lower().endswith((".jpg", ".jpeg", ".png"))]
    if not files:
        return

    files.sort()
    media = []
    for f in files[:10]:
        full_path = os.path.join(WELCOME_DIR, f)
        if os.path.exists(full_path) and os.path.getsize(full_path) > 0:
            media.append(InputMediaPhoto(media=FSInputFile(full_path)))

    if not media:
        return

    try:
        await bot.send_media_group(chat_id=chat_id, media=media)
    except Exception as e:
        print("Welcome media_group failed:", e)
        # fallback: send first one
        try:
            await send_photo_stable(chat_id, os.path.join(WELCOME_DIR, files[0]))
        except Exception as e2:
            print("Welcome fallback failed:", e2)

# ========================= SERVER CALLS =========================

async def server_generate(prompt: str, chat_id: int, style: str) -> int:
    url = f"{SERVER_URL}/generate"
    payload = {"prompt": prompt, "chat_id": chat_id, "style": style}
    headers = {"X-API-Key": API_KEY, "Content-Type": "application/json"}
    timeout = aiohttp.ClientTimeout(total=20)
    async with aiohttp.ClientSession(timeout=timeout) as s:
        async with s.post(url, json=payload, headers=headers) as r:
            if r.status != 200:
                text = await r.text()
                raise RuntimeError(f"Server error {r.status}: {text}")
            data = await r.json()
            # server returns job_id or jobId or job_id
            job_id = data.get("job_id") or data.get("jobId") or data.get("jobid")
            if not job_id:
                raise RuntimeError(f"Invalid server response: {data}")
            return int(job_id)

def get_job_status(job_id: int) -> Tuple[Optional[str], Optional[str]]:
    row = db_get("SELECT status, image_path FROM jobs WHERE id=?", (job_id,))
    if not row:
        return None, None
    return row[0], row[1]

def get_queue_ahead(job_id: int) -> int:
    row = db_get("SELECT COUNT(*) FROM jobs WHERE status IN ('pending','running') AND id < ?", (job_id,))
    return int(row[0]) if row else 0

# ========================= COMMANDS =========================

@dp.message(Command("start"))
async def cmd_start(msg: types.Message):
    tg_id = msg.from_user.id
    ensure_user(tg_id)

    # welcome images (optional)
    await send_welcome_images(msg.chat.id)

    # menu message
    await msg.answer(
        "Welcome to <b>InsAne-AI</b> 👇\n"
        "Tap <b>Generate</b>, choose your <b>Style</b>, then send your prompt.",
        reply_markup=main_menu(),
    )

@dp.message(Command("menu"))
async def cmd_menu(msg: types.Message):
    await msg.answer("Main menu 👇", reply_markup=main_menu())

@dp.message(Command("getid"))
async def cmd_getid(msg: types.Message):
    await msg.answer(f"Your Telegram ID: <code>{msg.from_user.id}</code>")

# ========================= CALLBACKS =========================

@dp.callback_query()
async def on_callback(cb: types.CallbackQuery):
    data = cb.data
    uid = cb.from_user.id
    ensure_user(uid)

    if data == "back_main":
        await cb.message.answer("Back to menu 👇", reply_markup=main_menu())
        await cb.answer()
        return

    if data == "style_menu":
        await cb.message.answer("Choose a style 👇", reply_markup=style_menu())
        await cb.answer()
        return

    if data.startswith("style_"):
        if data == "style_realistic":
            USER_STYLES[uid] = "realistic"
        elif data == "style_pony":
            USER_STYLES[uid] = "pony"
        elif data == "style_playground":
            USER_STYLES[uid] = "playground"
        else:
            USER_STYLES[uid] = DEFAULT_STYLE

        await cb.message.answer(f"✅ Style set to: <b>{USER_STYLES[uid]}</b>\nNow tap <b>Generate</b>.", reply_markup=main_menu())
        await cb.answer()
        return

    if data == "balance":
        if is_user_vip(uid):
            await cb.message.answer("💰 Balance: <b>VIP (Unlimited)</b>")
        else:
            await cb.message.answer(f"💰 Balance: <b>{get_credits(uid)}</b> images left")
        await cb.answer()
        return

    if data == "queue":
        pending = db_get("SELECT COUNT(*) FROM jobs WHERE status='pending'")[0]
        running = db_get("SELECT COUNT(*) FROM jobs WHERE status='running'")[0]
        await cb.message.answer(f"🧾 Queue status\nPending: <b>{pending}</b>\nRunning: <b>{running}</b>")
        await cb.answer()
        return

    if data == "history":
        rows = last_history(uid, 5)
        if not rows:
            await cb.message.answer("No history yet. Generate your first image 🙂")
            await cb.answer()
            return
        await cb.message.answer("🕘 Your last 5 images:")
        sent_any = False
        for job_id, style, prompt, path, created_at in rows:
            if path and os.path.exists(path) and os.path.getsize(path) > 0:
                sent_any = True
                cap = f"🆔 {job_id} | 🎨 {style}\n<code>{(prompt or '')[:120]}</code>"
                try:
                    await send_photo_stable(cb.message.chat.id, path, caption=cap)
                except Exception as e:
                    await cb.message.answer(f"Failed to resend one item: {e}")
        if not sent_any:
            await cb.message.answer("History exists, but files are missing on disk.")
        await cb.answer()
        return

    if data == "rules":
        await cb.message.answer(rules_text())
        await cb.answer()
        return

    if data == "pay":
        await cb.message.answer(PAYMENT_TEXT, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
        await cb.answer()
        return

    if data == "sign":
        today = str(date.today())
        row = db_get("SELECT last_signin FROM tg_users WHERE tg_id=?", (uid,))
        last = row[0] if row else None
        if last == today:
            await cb.message.answer("📅 You have already checked in today.")
        else:
            db_exec("UPDATE tg_users SET last_signin=?, credits=credits+3, points=points+3 WHERE tg_id=?", (today, uid))
            await cb.message.answer("✅ Check-in success! +3 credits 🎉")
        await cb.answer()
        return

    if data == "gen":
        banned, until = is_banned(uid)
        if banned:
            await cb.message.answer(f"🚫 You are temporarily banned until: <code>{until}</code>")
            await cb.answer()
            return

        if uid in RUNNING_USERS:
            await cb.message.answer("⏳ You already have a job running. Please wait.")
            await cb.answer()
            return

        if not is_user_vip(uid) and get_credits(uid) <= 0:
            await cb.message.answer("❌ No credits left.\nTap <b>Buy credits</b> in the menu.")
            await cb.answer()
            return

        WAITING_PROMPT.add(uid)
        await cb.message.answer("Send your prompt now (text message).")
        await cb.answer()
        return

    # Unknown callback
    await cb.answer()

# ========================= PROMPT HANDLER =========================

@dp.message()
async def on_message(msg: types.Message):
    uid = msg.from_user.id
    ensure_user(uid)

    # ignore commands handled elsewhere
    if msg.text and msg.text.startswith("/"):
        return

    if uid not in WAITING_PROMPT:
        # keep the menu accessible but don't spam it
        await msg.answer("Use the menu below 👇", reply_markup=main_menu())
        return

    WAITING_PROMPT.discard(uid)

    # rules / ban
    banned, until = is_banned(uid)
    if banned:
        await msg.answer(f"🚫 You are temporarily banned until: <code>{until}</code>")
        return

    prompt = (msg.text or "").strip()
    if not prompt:
        await msg.answer("Please send a non-empty prompt.")
        return

    ok, kw = check_prompt_allowed(prompt)
    if not ok:
        strikes, ban_until = add_strike_and_maybe_ban(uid)
        if ban_until:
            await msg.answer(
                "🚫 Your prompt contains banned content.\n"
                f"You are banned for {BAN_HOURS} hours (strikes: {strikes}/{MAX_STRIKES})."
            )
        else:
            await msg.answer(
                "🚫 Your prompt contains banned content.\n"
                f"Keyword: <code>{kw}</code>\n"
                f"Warning strikes: {strikes}/{MAX_STRIKES}"
            )
        return

    # reserve 1 credit (refund on failure)
    if not spend_credits(uid, 1):
        await msg.answer("❌ No credits left.\nTap <b>Buy credits</b> in the menu.")
        return

    RUNNING_USERS.add(uid)

    style = USER_STYLES.get(uid, DEFAULT_STYLE)

    # submit job to server, get job_id
    try:
        job_id = await server_generate(prompt=prompt, chat_id=uid, style=style)
    except Exception as e:
        # refund on submit failure
        add_credits(uid, 1)
        RUNNING_USERS.discard(uid)
        await msg.answer(f"❌ Failed to submit job. Credit refunded.\n<code>{e}</code>")
        return

    # queue info
    queue_ahead = get_queue_ahead(job_id)

    # try to wait until OCR shows preparing/step to avoid capturing previous preview
    global LAST_PROGRESS
    LAST_PROGRESS = None

    start_wait = asyncio.get_event_loop().time()
    info = None
    while asyncio.get_event_loop().time() - start_wait < FIRST_PREVIEW_WAIT:
        info = read_progress_ocr()
        if info:
            break
        await asyncio.sleep(0.5)

    preview = capture_preview()
    caption = build_caption(style, info, queue_ahead=queue_ahead)

    progress_msg = await bot.send_photo(chat_id=uid, photo=preview, caption=caption)

    # loop: update progress + check status
    t0 = asyncio.get_event_loop().time()
    last_queue_refresh = 0.0

    try:
        while True:
            # hard timeout
            if asyncio.get_event_loop().time() - t0 > JOB_MAX_WAIT:
                raise TimeoutError("Job timeout")

            status, image_path = get_job_status(job_id)
            if status == "done":
                # final 100%
                info = read_progress_ocr() or {"status": "running", "percent": 100, "step": 30, "total": 30}
                info["percent"] = 100
                caption = build_caption(style, info, queue_ahead=0)
                try:
                    await bot.edit_message_media(
                        chat_id=uid,
                        message_id=progress_msg.message_id,
                        media=InputMediaPhoto(media=capture_preview(), caption=caption),
                    )
                except Exception:
                    pass
                # send final image
                if not image_path or not os.path.exists(image_path) or os.path.getsize(image_path) <= 0:
                    raise RuntimeError("Image path missing on server")
                # delete progress message to reduce clutter
                try:
                    await progress_msg.delete()
                except Exception:
                    pass

                await send_photo_stable(uid, image_path)
                record_history(uid, job_id, style, prompt, image_path)
                add_points(uid, 1)  # tiny reward
                await msg.answer(f"✅ Done! Job: <code>{job_id}</code>")
                RUNNING_USERS.discard(uid)
                return

            if status == "error":
                # refund credit
                add_credits(uid, 1)
                # delete progress msg
                try:
                    await progress_msg.delete()
                except Exception:
                    pass
                await msg.answer("❌ Generation failed. Credit refunded.\nPlease try again.")
                RUNNING_USERS.discard(uid)
                return

            if status is None:
                # unknown; keep waiting
                pass

            # update queue occasionally (every 5s)
            now = asyncio.get_event_loop().time()
            if now - last_queue_refresh > 5:
                queue_ahead = get_queue_ahead(job_id)
                last_queue_refresh = now

            # update OCR progress
            info = read_progress_ocr()
            if not info:
                info = {"status": "preparing", "percent": 1, "step": 0, "total": 30}
            elif info.get("status") == "running" and info.get("percent", 0) > 99:
                info["percent"] = 99

            caption = build_caption(style, info, queue_ahead=queue_ahead)
            try:
                await bot.edit_message_media(
                    chat_id=uid,
                    message_id=progress_msg.message_id,
                    media=InputMediaPhoto(media=capture_preview(), caption=caption),
                )
            except Exception:
                pass

            await asyncio.sleep(OCR_INTERVAL)

    except Exception as e:
        # refund credit on any unexpected error/timeout
        add_credits(uid, 1)
        try:
            await progress_msg.delete()
        except Exception:
            pass
        await msg.answer(f"❌ Generation failed (credit refunded).\n<code>{e}</code>")
        RUNNING_USERS.discard(uid)
        return

# ========================= STARTUP =========================

async def main():
    init_bot_tables()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())