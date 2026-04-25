import os
import threading
import time
import sqlite3
import pyautogui
import glob
from datetime import date
from typing import Optional

from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import FileResponse
from pydantic import BaseModel

# ====== Fooocus UI 坐标 ======
X_PROMPT = 294
Y_PROMPT = 889
X_NEGATIVE = 1265
Y_NEGATIVE = 708
X_GENERATE = 1117
Y_GENERATE = 906

# ====== Fooocus 输出目录 ======
FOOOCUS_OUTPUT_DIR = r"E:\pinokio\api\Fooocus\outputs"

# ====== bot 回调标识 ======
DONE_FLAG = r"E:/fooocus_api_system/done.flag"

# ====== worker 输出路径 ======
GENERATED_DIR = "generated_images"
os.makedirs(GENERATED_DIR, exist_ok=True)

DB_PATH = "fooocus_api.db"

# ===========================================================
#                  Fooocus GUI 自动生成
# ===========================================================
def generate_image_with_fooocus(prompt, negative, steps, width, height, seed):
    import pyautogui
    import time
    import glob

    print("[Fooocus] 开始生成…")
    print("[Fooocus] Prompt:", prompt)

    # 1. 输入 Prompt
    pyautogui.click(X_PROMPT, Y_PROMPT)
    time.sleep(0.2)
    pyautogui.hotkey("ctrl", "a")
    pyautogui.typewrite(prompt)

    # 2. Negative Prompt
    pyautogui.click(X_NEGATIVE, Y_NEGATIVE)
    time.sleep(0.2)
    pyautogui.hotkey("ctrl", "a")
    pyautogui.typewrite(negative or "")

    # 3. 点击 Generate
    print("[Fooocus] 点击生成按钮")
    pyautogui.click(X_GENERATE, Y_GENERATE)

    # 记录生成前的文件
    existing = set(
        glob.glob(os.path.join(FOOOCUS_OUTPUT_DIR, "**", "*.png"), recursive=True)
    )

    print("[Fooocus] 等待生成新图片…")
    # 最长等待 150 秒
    for _ in range(300):
        time.sleep(0.5)
        current = set(
            glob.glob(os.path.join(FOOOCUS_OUTPUT_DIR, "**", "*.png"), recursive=True)
        )
        new_files = current - existing
        if new_files:
            latest = max(new_files, key=os.path.getctime)
            print("[Fooocus] 新图片生成:", latest)
            return latest

    raise Exception("Fooocus 未生成图片（超时）")


# ===========================================================
#                  FastAPI APP
# ===========================================================
app = FastAPI(title="Fooocus API Server")


@app.on_event("startup")
def on_startup():
    init_db()
    ensure_test_user()
    reset_daily_quota_if_needed()
    start_worker()
    print(">>> Server 启动完成")


# ===========================================================
#                  Pydantic 模型
# ===========================================================
class GenerateRequest(BaseModel):
    prompt: str
    negative_prompt: Optional[str] = ""
    steps: int = 30
    width: int = 896
    height: int = 1152
    seed: int = -1


class GenerateResponse(BaseModel):
    job_id: int
    status: str
    message: str


class JobStatusResponse(BaseModel):
    job_id: int
    status: str
    image_path: Optional[str]
    error_message: Optional[str]


# ===========================================================
#                  数据库函数
# ===========================================================
def get_db_conn():
    return sqlite3.connect(DB_PATH, check_same_thread=False)


def init_db():
    conn = get_db_conn()
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS api_users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            api_key TEXT UNIQUE,
            daily_limit INTEGER DEFAULT 100,
            used_today INTEGER DEFAULT 0,
            last_reset DATE
        )
    """)

    c.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            prompt TEXT,
            negative_prompt TEXT,
            steps INTEGER,
            width INTEGER,
            height INTEGER,
            seed INTEGER,
            status TEXT,
            image_path TEXT,
            error_message TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.commit()
    conn.close()


def ensure_test_user():
    conn = get_db_conn()
    c = conn.cursor()

    c.execute("SELECT id FROM api_users WHERE api_key=?", ("TEST_API_KEY_123",))
    if not c.fetchone():
        c.execute("""
            INSERT INTO api_users (name, api_key, daily_limit, used_today, last_reset)
            VALUES (?, ?, ?, ?, ?)
        """, ("test_user", "TEST_API_KEY_123", 100, 0, str(date.today())))
        conn.commit()
        print(">>> Test 用户创建成功 (API_KEY=TEST_API_KEY_123)")

    conn.close()


def reset_daily_quota_if_needed():
    conn = get_db_conn()
    c = conn.cursor()

    today = str(date.today())
    c.execute("SELECT id, last_reset FROM api_users")
    rows = c.fetchall()
    for uid, last_reset in rows:
        if last_reset != today:
            c.execute("UPDATE api_users SET used_today=0, last_reset=?", (today,))
    conn.commit()
    conn.close()


def create_job(user_id, prompt, negative, steps, width, height, seed):
    conn = get_db_conn()
    c = conn.cursor()
    c.execute("""
        INSERT INTO jobs (user_id, prompt, negative_prompt, steps, width, height, seed, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')
    """, (user_id, prompt, negative, steps, width, height, seed))
    jid = c.lastrowid
    conn.commit()
    conn.close()
    return jid


def get_next_pending_job():
    conn = get_db_conn()
    c = conn.cursor()

    c.execute("""
        SELECT id, user_id, prompt, negative_prompt, steps, width, height, seed
        FROM jobs
        WHERE status='pending'
        ORDER BY created_at ASC
        LIMIT 1
    """)

    row = c.fetchone()
    conn.close()

    return row


def update_job_status(job_id, status, image_path=None, error_message=None):
    conn = get_db_conn()
    c = conn.cursor()

    c.execute("""
        UPDATE jobs
        SET status=?,
            image_path=COALESCE(?, image_path),
            error_message=COALESCE(?, error_message)
        WHERE id=?
    """, (status, image_path, error_message, job_id))

    conn.commit()
    conn.close()


# ===========================================================
#                  Worker 线程
# ===========================================================
def worker_loop():
    print(">>> Worker 已启动")

    while True:
        job = get_next_pending_job()
        if not job:
            time.sleep(1)
            continue

        job_id, user_id, prompt, negative, steps, width, height, seed = job

        print("====================================")
        print(f"[Worker] 执行任务 job_id={job_id}")
        update_job_status(job_id, "running")

        try:
            # 调用 Fooocus 生成
            src_image = generate_image_with_fooocus(
                prompt, negative, steps, width, height, seed
            )

            # 生成最终文件路径
            ext = os.path.splitext(src_image)[1]
            dst_path = os.path.join(GENERATED_DIR, f"{job_id}{ext}")

            # 确保 Fooocus 文件写入完毕
            prev_size = -1
            while True:
                try:
                    size = os.path.getsize(src_image)
                    if size == prev_size and size > 0:
                        break
                    prev_size = size
                except FileNotFoundError:
                    pass
                time.sleep(0.1)

            # 安全拷贝文件
            import shutil
            shutil.copyfile(src_image, dst_path)

            update_job_status(job_id, "done", image_path=dst_path)

            print(f"[Worker] >>> 任务完成，图片：{dst_path}")

            # 写入 done.flag（给 bot）
            try:
                with open(DONE_FLAG, "w") as f:
                    f.write(str(job_id))
                print(f"[Worker] >>> 已通知 bot（job_id={job_id}）")
            except Exception as e:
                print("[Worker] 无法写入 done.flag：", e)

        except Exception as e:
            print("[Worker] 任务出错:", e)
            update_job_status(job_id, "error", error_message=str(e))

        print("====================================\n")


def start_worker():
    t = threading.Thread(target=worker_loop, daemon=True)
    t.start()


# ===========================================================
#                       API 路由
# ===========================================================
@app.post("/generate", response_model=GenerateResponse)
def generate(req: GenerateRequest, x_api_key: str = Header(...)):
    conn = get_db_conn()
    c = conn.cursor()

    c.execute("SELECT id FROM api_users WHERE api_key=?", (x_api_key,))
    user = c.fetchone()

    conn.close()

    if not user:
        raise HTTPException(status_code=401, detail="Invalid API key")

    user_id = user[0]

    job_id = create_job(
        user_id,
        req.prompt,
        req.negative_prompt or "",
        req.steps,
        req.width,
        req.height,
        req.seed,
    )

    return GenerateResponse(
        job_id=job_id,
        status="pending",
        message="Task created!"
    )


@app.get("/job/{job_id}")
def get_job_status(job_id: int):
    conn = get_db_conn()
    c = conn.cursor()

    c.execute("""
        SELECT id, status, image_path, error_message
        FROM jobs
        WHERE id=?
    """, (job_id,))

    row = c.fetchone()
    conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="Job not found")

    jid, status, image_path, err = row

    return JobStatusResponse(
        job_id=jid,
        status=status,
        image_path=image_path,
        error_message=err
    )


@app.get("/image/{job_id}")
def get_image(job_id: int):
    conn = get_db_conn()
    c = conn.cursor()

    c.execute("SELECT image_path FROM jobs WHERE id=?", (job_id,))
    row = c.fetchone()

    conn.close()

    if not row or not row[0]:
        raise HTTPException(status_code=404, detail="Image not found")

    if not os.path.exists(row[0]):
        raise HTTPException(status_code=404, detail="File missing")

    return FileResponse(row[0], media_type="image/png")
