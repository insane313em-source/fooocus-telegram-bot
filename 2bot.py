import asyncio
import os
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.types import FSInputFile

# ====== Telegram Bot Token ======
TOKEN = "8542283786:AAG0afzXCo6O0YcPf7aPdM3lQuXiCKxgiz0"

# ====== 代理（你测试通过的端口 7987） ======
PROXY_URL = "http://127.0.0.1:7897"
session = AiohttpSession(proxy=PROXY_URL)

# ====== 创建 bot 和 dispatcher ======
bot = Bot(token=TOKEN, session=session)
dp = Dispatcher()

# ====== server → bot 任务完成标记文件 ======
FLAG_FILE = r"E:/fooocus_api_system/done.flag"

# ====== server 最终生成图片目录 ======
GENERATED_DIR = r"E:/fooocus_api_system/generated_images"


# =======================================================
#            等待 server 写入 done.flag（返回 job_id）
# =======================================================
async def wait_for_job_done():
    print("[Bot] 开始等待 server 生成完成…")

    while not os.path.exists(FLAG_FILE):
        await asyncio.sleep(0.2)

    with open(FLAG_FILE, "r") as f:
        job_id = int(f.read().strip())

    os.remove(FLAG_FILE)

    print(f"[Bot] 检测到 job 完成，job_id={job_id}")
    return job_id


# =======================================================
#            调用 server 提交生成任务 (curl)
# =======================================================
async def trigger_generation(prompt: str):
    """
    用 curl 调用你的 /generate API。
    你已经在 server.py 设置过 TEST_API_KEY_123 = 默认 key。
    """

    cmd = (
        'curl -X POST "http://127.0.0.1:8000/generate" '
        '-H "X-API-Key: TEST_API_KEY_123" '
        '-H "Content-Type: application/json" '
        f'-d "{{\\"prompt\\": \\"{prompt}\\"}}"'
    )

    print("[Bot] 提交生成任务 command:", cmd)
    os.system(cmd)


# =======================================================
#                    /start 命令
# =======================================================
@dp.message(Command("start"))
async def start_handler(msg: types.Message):
    await msg.answer("欢迎使用 Fooocus 生成机器人！发送提示词即可生成图片。")


# =======================================================
#                    主处理：收到提示词
# =======================================================
@dp.message()
async def handle_prompt(msg: types.Message):
    prompt = msg.text.strip()
    await msg.answer(f"收到提示词：{prompt}\n任务已提交，正在调用 Fooocus…")

    # 清除旧 flag
    if os.path.exists(FLAG_FILE):
        os.remove(FLAG_FILE)

    # 异步提交任务
    asyncio.create_task(trigger_generation(prompt))

    # 等待 server 生成完成
    job_id = await wait_for_job_done()

    # 找到 server 复制好的最终图片
    img_path = os.path.join(GENERATED_DIR, f"{job_id}.png")
    if not os.path.exists(img_path):
        await msg.answer("❌ 生成失败：文件不存在。")
        return

    # 使用 FSInputFile（aiogram3.x 必须用）
    photo = FSInputFile(img_path)

    await bot.send_photo(
        chat_id=msg.chat.id,
        photo=photo,
        caption=f"✨ 图片生成完成！（job_id = {job_id}）"
    )


# =======================================================
#                   主入口
# =======================================================
async def main():
    print(">>> Bot 已启动，等待消息…")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
