import os
import threading
import time
import sqlite3
import pyautogui
import pygetwindow as gw
import glob
# --- 固定坐标（你提供的） ---
X_PROMPT = 294
Y_PROMPT = 889

X_NEGATIVE = 1265
Y_NEGATIVE = 708

X_GENERATE = 1117
Y_GENERATE = 906

# Fooocus 的输出目录（根据你自己的路径）
FOOOCUS_OUTPUT_DIR = r"E:/pinokio/api/Fooocus/outputs"
from datetime import datetime, date
from typing import Optional

from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import FileResponse
from pydantic import BaseModel


# ========= Fooocus 相关配置 =========
FOOOCUS_WINDOW_TITLE_KEYWORD = "Fooocus"  # 窗口标题关键字
FOOOCUS_OUTPUT_DIR = r"E:\pinokio\api\Fooocus\outputs"  # ⚠ 你的 Fooocus 输出目录


def generate_image_with_fooocus(prompt, negative, steps, width, height, seed):
    import pyautogui, time, os, glob

    print("[Fooocus] 开始真实生成任务")
    print("[Fooocus] Prompt:", prompt)

    # 1. 点击 prompt 输入框
    pyautogui.click(X_PROMPT, Y_PROMPT)
    time.sleep(0.2)
    pyautogui.hotkey("ctrl", "a")
    pyautogui.typewrite(prompt)
    time.sleep(0.2)

    # 2. 点击 negative 输入框
    pyautogui.click(X_NEGATIVE, Y_NEGATIVE)
    time.sleep(0.2)
    pyautogui.hotkey("ctrl", "a")
    pyautogui.typewrite(negative or "")
    time.sleep(0.2)

    # 3. 点击 Generate 按钮
    print("[Fooocus] 点击生成按钮...")
    pyautogui.click(X_GENERATE, Y_GENERATE)

    # 4. 记录旧文件，用于检测新图
    existing = set(glob.glob(os.path.join(FOOOCUS_OUTPUT_DIR, "**", "*.png"), recursive=True))

    print("[Fooocus] 等待新图片输出...")
    for _ in range(200):  # 最长等待100秒
        time.sleep(0.5)
        current = set(glob.glob(os.path.join(FOOOCUS_OUTPUT_DIR, "**", "*.png"), recursive=True))
        new_files = current - existing
        if new_files:
            latest_file = max(new_files, key=os.path.getctime)
            print("[Fooocus] 新图片生成:", latest_file)
            return latest_file

    raise Exception("等待图片输出超时（可能 Fooocus 未全屏 或 坐标不准确）")




# ========= 配置 =========
DB_PATH = "fooocus_api.db"
GENERATED_DIR = "generated_images"

os.makedirs(GENERATED_DIR, exist_ok=True)

# ========= FastAPI app =========
app = FastAPI(title="Fooocus Commercial API (Plan B - Queue + Token)")
@app.on_event("startup")
def startup_event():
    init_db()
    ensure_test_user()
    reset_daily_quota_if_needed()
    print(">>> Database initialized.")

# ========= Pydantic 请求体 =========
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
    image_url: Optional[str] = None
    error_message: Optional[str] = None


class QuotaResponse(BaseModel):
    name: str
    daily_limit: int
    used_today: int
    remaining: int
    last_reset: str


# ========= 数据库相关 =========
def get_db_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    return conn


def init_db():
    conn = get_db_conn()
    c = conn.cursor()

    # 用户表：管理 API Key 和配额
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS api_users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            api_key TEXT UNIQUE NOT NULL,
            daily_limit INTEGER NOT NULL DEFAULT 100,
            used_today INTEGER NOT NULL DEFAULT 0,
            last_reset DATE
        )
    """
    )

    # 任务表
    c.execute(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            prompt TEXT NOT NULL,
            negative_prompt TEXT,
            steps INTEGER,
            width INTEGER,
            height INTEGER,
            seed INTEGER,
            status TEXT NOT NULL,        -- pending / running / done / error
            image_path TEXT,
            error_message TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES api_users(id)
        )
    """
    )

    conn.commit()
    conn.close()


def ensure_test_user():
    """
    创建一个默认测试用户：
    name: test_user
    api_key: TEST_API_KEY_123
    daily_limit: 100 张
    """
    conn = get_db_conn()
    c = conn.cursor()
    c.execute("SELECT id FROM api_users WHERE api_key = ?", ("TEST_API_KEY_123",))
    row = c.fetchone()
    if not row:
        c.execute(
            """
            INSERT INTO api_users (name, api_key, daily_limit, used_today, last_reset)
            VALUES (?, ?, ?, ?, ?)
        """,
            ("test_user", "TEST_API_KEY_123", 100, 0, str(date.today())),
        )
        conn.commit()
        print("已创建测试用户: TEST_API_KEY_123")
    conn.close()


def reset_daily_quota_if_needed():
    """
    每天第一次访问时重置所有用户的 used_today
    """
    conn = get_db_conn()
    c = conn.cursor()
    today = date.today()

    c.execute("SELECT id, last_reset FROM api_users")
    rows = c.fetchall()
    for uid, last_reset in rows:
        if last_reset is None or str(last_reset) != str(today):
            c.execute(
                """
                UPDATE api_users
                SET used_today = 0, last_reset = ?
                WHERE id = ?
            """,
                (str(today), uid),
            )

    conn.commit()
    conn.close()


def get_user_by_api_key(api_key: str):
    conn = get_db_conn()
    c = conn.cursor()
    c.execute(
        """
        SELECT id, name, api_key, daily_limit, used_today, last_reset
        FROM api_users
        WHERE api_key = ?
    """,
        (api_key,),
    )
    row = c.fetchone()
    conn.close()
    return row


def increase_user_usage(user_id: int, amount: int = 1):
    conn = get_db_conn()
    c = conn.cursor()
    c.execute(
        """
        UPDATE api_users
        SET used_today = used_today + ?
        WHERE id = ?
    """,
        (amount, user_id),
    )
    conn.commit()
    conn.close()


def create_job(
    user_id: int,
    prompt: str,
    negative_prompt: str,
    steps: int,
    width: int,
    height: int,
    seed: int,
) -> int:
    conn = get_db_conn()
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO jobs (user_id, prompt, negative_prompt, steps, width, height, seed, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')
    """,
        (user_id, prompt, negative_prompt, steps, width, height, seed),
    )
    job_id = c.lastrowid
    conn.commit()
    conn.close()
    return job_id


def get_next_pending_job():
    conn = get_db_conn()
    c = conn.cursor()
    c.execute(
        """
        SELECT id, user_id, prompt, negative_prompt, steps, width, height, seed
        FROM jobs
        WHERE status = 'pending'
        ORDER BY created_at ASC
        LIMIT 1
    """
    )
    row = c.fetchone()
    conn.close()
    return row


def update_job_status(
    job_id: int,
    status: str,
    image_path: Optional[str] = None,
    error_message: Optional[str] = None,
):
    conn = get_db_conn()
    c = conn.cursor()
    c.execute(
        """
        UPDATE jobs
        SET status = ?, image_path = COALESCE(?, image_path), error_message = COALESCE(?, error_message)
        WHERE id = ?
    """,
        (status, image_path, error_message, job_id),
    )
    conn.commit()
    conn.close()


# ========= Worker 线程 =========
def worker_loop():
    print("Worker thread started, waiting for jobs...")

    while True:
        job = get_next_pending_job()
        if not job:
            time.sleep(1)
            continue

        (job_id, user_id, prompt, negative_prompt, steps, width, height, seed) = job

        print("\n==============================")
        print(f"[Worker] Start job {job_id} for user {user_id}")
        update_job_status(job_id, "running")

        try:
            print("[Worker] >>> 调用 Fooocus 自动生成...")
            src_image_path = generate_image_with_fooocus(
                prompt, negative_prompt or "", steps, width, height, seed
            )

            print("[Worker] >>> Fooocus 输出路径:", src_image_path)

            if not os.path.exists(src_image_path):
                raise RuntimeError(f"Fooocus 图片不存在: {src_image_path}")

            # 拷贝到 generated_images 目录，用 job_id 命名
            ext = os.path.splitext(src_image_path)[1] or ".png"
            dst_path = os.path.join(GENERATED_DIR, f"{job_id}{ext}")

            os.makedirs(GENERATED_DIR, exist_ok=True)

            print("[Worker] >>> 正在复制图片到:", dst_path)

            try:
                with open(src_image_path, "rb") as f_src:
                    data = f_src.read()
            except Exception as e:
                raise RuntimeError(f"读取图片失败: {e}")

            try:
                with open(dst_path, "wb") as f_dst:
                    f_dst.write(data)
            except Exception as e:
                raise RuntimeError(f"写入图片失败: {e}")

            print("[Worker] >>> 正在更新任务状态为 done")

            update_job_status(job_id, "done", image_path=dst_path)

            print(f"[Worker] >>> Job {job_id} 完成！最终文件：{dst_path}")

        except Exception as e:
            print(f"[Worker] !!! Job {job_id} 发生错误:", e)
            update_job_status(job_id, "error", error_message=str(e))

        print("==============================\n")# ========= 路由 =========


@app.post("/generate", response_model=GenerateResponse)
def generate(req: GenerateRequest, x_api_key: str = Header(...)):
    """
    提交生成任务。需要在 Header 里带：
      X-API-Key: 你的api_key（例如 TEST_API_KEY_123）
    """
    user = get_user_by_api_key(x_api_key)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid API key")

    user_id, name, api_key, daily_limit, used_today, last_reset = user
    if used_today >= daily_limit:
        raise HTTPException(status_code=429, detail="Daily limit reached")

    # 使用次数 +1（每个任务算一张图）
    increase_user_usage(user_id, 1)

    # 创建任务
    job_id = create_job(
        user_id=user_id,
        prompt=req.prompt,
        negative_prompt=req.negative_prompt or "",
        steps=req.steps,
        width=req.width,
        height=req.height,
        seed=req.seed,
    )

    return GenerateResponse(
        job_id=job_id,
        status="pending",
        message="Job created, use /job/{id} to check status.",
    )


@app.get("/job/{job_id}", response_model=JobStatusResponse)
def get_job_status(job_id: int, x_api_key: str = Header(...)):
    user = get_user_by_api_key(x_api_key)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid API key")
    user_id, name, api_key, daily_limit, used_today, last_reset = user

    conn = get_db_conn()
    c = conn.cursor()
    c.execute(
        """
        SELECT id, user_id, status, image_path, error_message
        FROM jobs
        WHERE id = ?
    """,
        (job_id,),
    )
    row = c.fetchone()
    conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="Job not found")

    jid, uid, status, image_path, error_message = row

    if uid != user_id:
        raise HTTPException(status_code=403, detail="Not your job")

    image_url = None
    if status == "done" and image_path:
        # 对外暴露的 URL，用 /image/{id} 访问
        image_url = f"/image/{job_id}"

    return JobStatusResponse(
        job_id=jid,
        status=status,
        image_url=image_url,
        error_message=error_message,
    )




@app.get("/quota", response_model=QuotaResponse)
def get_quota(x_api_key: str = Header(...)):
    reset_daily_quota_if_needed()
    user = get_user_by_api_key(x_api_key)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid API key")

    user_id, name, api_key, daily_limit, used_today, last_reset = user
    remaining = daily_limit - used_today
    if remaining < 0:
        remaining = 0

    return QuotaResponse(
        name=name,
        daily_limit=daily_limit,
        used_today=used_today,
        remaining=remaining,
        last_reset=str(last_reset),
    )


@app.on_event("startup")
def on_startup():
    print(">>> Running startup actions")
    init_db()
    ensure_test_user()
    reset_daily_quota_if_needed()

    # 启动 Worker
    global worker_thread
    worker_thread = threading.Thread(target=worker_loop, daemon=True)
    worker_thread.start()
    print(">>> Worker started successfully")

from fastapi.responses import FileResponse

# ======== 图片访问（Telegram 必须能访问，所以不能加 API-Key） ========
@app.get("/image/{job_id}")
def get_image(job_id: int):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT image_path FROM jobs WHERE id=?", (job_id,))
    row = c.fetchone()
    conn.close()

    if not row or not row[0]:
        raise HTTPException(status_code=404, detail="Image not found")

    image_path = row[0]

    if not os.path.exists(image_path):
        raise HTTPException(status_code=404, detail="File not found")

    return FileResponse(image_path, media_type="image/png")