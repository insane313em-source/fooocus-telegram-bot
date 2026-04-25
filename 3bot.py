import asyncio
import os
import re
import sqlite3
from datetime import date, datetime
from io import BytesIO

import pyautogui
import pytesseract
from PIL import ImageFile

from aiogram import Bot, Dispatcher, types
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

# ========================= 基本配置 =========================

TOKEN = "8542283786:AAG0afzXCo6O0YcPf7aPdM3lQuXiCKxgiz0"
PROXY_URL = "http://127.0.0.1:7897"

session = AiohttpSession(proxy=PROXY_URL)
bot = Bot(
    token=TOKEN,
    session=session,
    default=DefaultBotProperties(parse_mode="HTML"),
)
dp = Dispatcher()

DB_PATH = "fooocus_api.db"
FLAG_DIR = r"E:\fooocus_api_system\flags"

# 欢迎图片目录
WELCOME_DIR = r"E:\fooocus_api_system\welcome"

# 预览截图区域：左上(361,146)，右下(1043,824)
PREVIEW_REGION = (361, 146, 1043 - 361, 824 - 146)

# 进度条 / step 文本区域（Sampling step X/30）
PROGRESS_REGION = (999, 852, 210, 23)

# Tesseract 路径
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

ImageFile.LOAD_TRUNCATED_IMAGES = True

USER_STYLES: dict[int, str] = {}
DEFAULT_STYLE = "realistic"
LAST_PROGRESS = None  # {"status": "...", "percent": int, "step": int, "total": int}


# ========================= 数据库工具 =========================

def db_get(sql: str, params=()):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(sql, params)
    row = cur.fetchone()
    conn.close()
    return row


def db_exec(sql: str, params=()):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(sql, params)
    conn.commit()
    conn.close()


def is_vip() -> bool:
    row = db_get(
        "SELECT vip_level, vip_expire FROM api_users WHERE api_key='TEST_API_KEY_123'"
    )
    if not row:
        return False
    vip_level, vip_expire = row
    if vip_level != 1:
        return False
    if not vip_expire:
        return True
    try:
        return datetime.strptime(vip_expire, "%Y-%m-%d") >= datetime.today()
    except Exception:
        return True


# ========================= 菜单 =========================

def main_menu():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🍭 开始生成", callback_data="gen")],
            [InlineKeyboardButton(text="🎨 切换风格", callback_data="style_menu")],
            [InlineKeyboardButton(text="🎯 今日剩余次数", callback_data="left")],
            [InlineKeyboardButton(text="⭐ 我的积分", callback_data="pts")],
            [InlineKeyboardButton(text="👑 VIP 状态", callback_data="vip")],
            [InlineKeyboardButton(text="📅 签到", callback_data="sign")],
            [InlineKeyboardButton(text="💱 兑换次数", callback_data="exchange")],
            [InlineKeyboardButton(text="🎄 查询排队人数", callback_data="queue")],
        ]
    )


def style_menu():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📸 Realistic", callback_data="style_realistic")],
            [InlineKeyboardButton(text="🍑 Pony", callback_data="style_pony")],
            [InlineKeyboardButton(text="📚 Playground", callback_data="style_playground")],
            [InlineKeyboardButton(text="⬅️ 返回主菜单", callback_data="back_main")],
        ]
    )


# ========================= 欢迎图片 =========================

async def send_welcome_images(chat_id: int):
    """
    发送欢迎图片（最多 10 张），然后由 /start 再发菜单文字。
    """
    if not os.path.exists(WELCOME_DIR):
        return

    files = [
        f
        for f in os.listdir(WELCOME_DIR)
        if f.lower().endswith((".jpg", ".jpeg", ".png"))
    ]
    if not files:
        return

    files.sort()
    media = []
    # Telegram 一组最多 10 张
    for f in files[:10]:
        full_path = os.path.join(WELCOME_DIR, f)
        media.append(InputMediaPhoto(media=FSInputFile(full_path)))

    try:
        await bot.send_media_group(chat_id=chat_id, media=media)
    except Exception as e:
        print("发送欢迎图片失败：", e)


# ========================= 预览截图 & OCR 进度 =========================

def capture_preview() -> BufferedInputFile:
    img = pyautogui.screenshot(region=PREVIEW_REGION)
    buf = BytesIO()
    img.save(buf, format="JPEG")
    return BufferedInputFile(buf.getvalue(), filename="preview.jpg")


def read_progress_ocr():
    """
    从 PROGRESS_REGION 截屏，用 tesseract 读进度文字：
    - "preparing" 之类 → 准备中
    - "step X/30" → 计算百分比
    返回:
      {"status": "preparing"/"running", "percent": int, "step": int, "total": int}
      或 None
    """
    global LAST_PROGRESS
    try:
        img = pyautogui.screenshot(region=PROGRESS_REGION)
    except Exception as e:
        print("截取进度条区域失败：", e)
        return LAST_PROGRESS

    try:
        text = pytesseract.image_to_string(img, config="--psm 7").lower().strip()
    except Exception as e:
        print("OCR 失败：", e)
        return LAST_PROGRESS

    if not text:
        return LAST_PROGRESS

    # 准备阶段
    if "preparing" in text or "prepare" in text:
        info = {
            "status": "preparing",
            "percent": 0,
            "step": 0,
            "total": 30,
        }
        LAST_PROGRESS = info
        return info

    # step X/30
    m = re.search(r"step\s*(\d+)\s*/\s*(\d+)", text)
    if m:
        step = int(m.group(1))
        total = int(m.group(2)) or 30
        if step < 0:
            step = 0
        if step > total:
            step = total
        percent = int(step / total * 100)
        info = {
            "status": "running",
            "percent": percent,
            "step": step,
            "total": total,
        }
        LAST_PROGRESS = info
        return info

    return LAST_PROGRESS


def build_caption(style: str, info: dict | None) -> str:
    if not info:
        return f"🎨 模式：{style}\n⏳ 状态：准备中..."

    status = info.get("status", "preparing")
    percent = info.get("percent", 0)
    step = info.get("step", 0)
    total = info.get("total", 30)

    if percent < 0:
        percent = 0
    if percent > 100:
        percent = 100

    if status == "preparing":
        status_text = "准备中"
    else:
        status_text = "正在生成"

    return f"🎨 模式：{style}\n⏳ 状态：{status_text} | {percent}%（{step}/{total}）"


# ========================= /start & /getid =========================

@dp.message(Command("start"))
async def cmd_start(msg: types.Message):
    chat_id = msg.chat.id
    # 欢迎图片
    await send_welcome_images(chat_id)
    # 欢迎文字 + 菜单
    await msg.answer("欢迎使用 InsAne-AI 生图机器人 👇", reply_markup=main_menu())


@dp.message(Command("getid"))
async def cmd_getid(msg: types.Message):
    await msg.answer(f"你的 Chat ID：<code>{msg.chat.id}</code>")


# ========================= 回调按钮 =========================

@dp.callback_query()
async def on_callback(cb: types.CallbackQuery):
    data = cb.data
    uid = cb.from_user.id

    # 👉 新增：点击「切换风格」按钮时，弹出风格菜单
    if data == "style_menu":
        await cb.message.answer("请选择风格：", reply_markup=style_menu())
        await cb.answer()
        return

    # 返回主菜单
    if data == "back_main":
        await cb.message.answer("已返回主菜单 👇", reply_markup=main_menu())
        await cb.answer()
        return

    # 风格切换
    if data.startswith("style_"):
        if data == "style_realistic":
            USER_STYLES[uid] = "realistic"
        elif data == "style_pony":
            USER_STYLES[uid] = "pony"
        elif data == "style_playground":
            USER_STYLES[uid] = "playground"
        else:
            USER_STYLES[uid] = DEFAULT_STYLE

        await cb.message.answer(
            f"✅ 已切换风格：{USER_STYLES[uid]}", reply_markup=main_menu()
        )
        await cb.answer()
        return

    # 今日剩余次数
    if data == "left":
        row = db_get(
            "SELECT daily_limit, used_today FROM api_users WHERE api_key='TEST_API_KEY_123'"
        )
        if row:
            limit, used = row
            left = max(0, limit - used)
            await cb.message.answer(f"🎯 今日剩余：{left}/{limit}")
        else:
            await cb.message.answer("查询失败：找不到用户")
        await cb.answer()
        return

    # 我的积分
    if data == "pts":
        row = db_get("SELECT points FROM api_users WHERE api_key='TEST_API_KEY_123'")
        pts = row[0] if row else 0
        await cb.message.answer(f"⭐ 当前积分：{pts}")
        await cb.answer()
        return

    # VIP 状态
    if data == "vip":
        if is_vip():
            await cb.message.answer("👑 你是 VIP 用户，可无限制生成")
        else:
            await cb.message.answer("当前不是 VIP 用户")
        await cb.answer()
        return

    # 签到
    if data == "sign":
        today = str(date.today())
        row = db_get(
            "SELECT last_signin FROM api_users WHERE api_key='TEST_API_KEY_123'"
        )
        last = row[0] if row else None
        if last == today:
            await cb.message.answer("📅 今天已经签到过了")
        else:
            db_exec(
                "UPDATE api_users SET points = points + 3, last_signin = ? WHERE api_key='TEST_API_KEY_123'",
                (today,),
            )
            await cb.message.answer("签到成功，积分 +3 🎉")
        await cb.answer()
        return

    # 查询排队人数
    if data == "queue":
        pending = db_get(
            "SELECT COUNT(*) FROM jobs WHERE status='pending'"
        )[0]
        running = db_get(
            "SELECT COUNT(*) FROM jobs WHERE status='running'"
        )[0]
        await cb.message.answer(
            f"🎄 当前排队：{pending} 份\n正在生成：{running} 份"
        )
        await cb.answer()
        return

    # 兑换次数（占位）
    if data == "exchange":
        await cb.message.answer("💱 兑换功能暂未开放")
        await cb.answer()
        return

    # 开始生成
    if data == "gen":
        await cb.message.answer("请输入提示词：")
        await cb.answer()
        return

    await cb.answer()


# ========================= 处理文本提示词 =========================

@dp.message()
async def prompt_handler(msg: types.Message):
    """
    收到用户的 prompt：
    1. 调 server.py 本地接口排队
    2. 实时截图 + OCR 显示进度
    3. 完成后删除进度消息，发最终图片 + 完成提示（不弹菜单）
    """
    global LAST_PROGRESS
    LAST_PROGRESS = None

    uid = msg.from_user.id
    chat_id = uid
    prompt = msg.text
    style = USER_STYLES.get(uid, DEFAULT_STYLE)

    # 调用 FastAPI /generate
    safe = prompt.replace("\\", "\\\\").replace('"', '\\"')
    cmd = (
        'curl -X POST "http://127.0.0.1:8000/generate" '
        '-H "X-API-Key: TEST_API_KEY_123" '
        '-H "Content-Type: application/json" '
        f'-d "{{\\"prompt\\":\\"{safe}\\", \\"chat_id\\": {chat_id}, \\"style\\": \\"{style}\\"}}"'
    )
    os.system(cmd)

    flag_prefix = f"flag_{chat_id}_"

    # 初次预览
    await asyncio.sleep(1.0)
    info = read_progress_ocr()
    caption = build_caption(style, info)
    preview = capture_preview()
    progress_msg = await bot.send_photo(
        chat_id=uid,
        photo=preview,
        caption=caption,
    )

    # 循环等待 flag，顺便更新进度
    job_id = None
    while True:
        # 查 flag 文件
        flags = [f for f in os.listdir(FLAG_DIR) if f.startswith(flag_prefix)]
        if flags:
            fid = flags[0]
            try:
                # flag_{chat_id}_{job_id}.flag
                job_id = int(fid.split("_")[2].split(".")[0])
            except Exception:
                job_id = None
            try:
                os.remove(os.path.join(FLAG_DIR, fid))
            except Exception:
                pass
            # 最后再刷一次 100%
            info = read_progress_ocr() or {
                "status": "running",
                "percent": 100,
                "step": 30,
                "total": 30,
            }
            info["percent"] = 100
            caption = build_caption(style, info)
            preview = capture_preview()
            try:
                await bot.edit_message_media(
                    chat_id=uid,
                    message_id=progress_msg.message_id,
                    media=InputMediaPhoto(media=preview, caption=caption),
                )
            except Exception:
                pass
            break

        # 正常更新进度
        info = read_progress_ocr()
        if not info:
            info = {
                "status": "preparing",
                "percent": 1,
                "step": 0,
                "total": 30,
            }
        elif info["status"] == "running" and info["percent"] > 99:
            info["percent"] = 99

        caption = build_caption(style, info)
        preview = capture_preview()
        try:
            await bot.edit_message_media(
                chat_id=uid,
                message_id=progress_msg.message_id,
                media=InputMediaPhoto(media=preview, caption=caption),
            )
        except Exception:
            pass

        await asyncio.sleep(1.0)

    # 拿最终图片路径
    if not job_id:
        await msg.answer("❌ 生成失败：找不到任务编号")
        return

    row = db_get("SELECT image_path FROM jobs WHERE id=?", (job_id,))
    if not row or not row[0]:
        await msg.answer("❌ 生成失败：数据库中没有图片路径")
        return

    img_path = row[0]
    if not os.path.exists(img_path) or os.path.getsize(img_path) <= 0:
        await msg.answer("❌ 生成失败：图片文件不存在")
        return

    # 删除进度消息
    try:
        await progress_msg.delete()
    except Exception:
        pass

    # 发送最终图片（直接 send_photo）
    try:
        photo = FSInputFile(img_path)
        await bot.send_photo(chat_id=uid, photo=photo)
    except Exception as e:
        await msg.answer(f"❌ 发送图片失败：{e}")
        return

    # 只发一条完成提示，不弹菜单
    await msg.answer(f"✨ 完成！（任务编号：{job_id}）")


# ========================= 启动 =========================

async def main():
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
