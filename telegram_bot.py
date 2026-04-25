import logging
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters
import requests

# ===========================
# 配置区
# ===========================
BOT_TOKEN = "8542283786:AAFP6qZBs_3EfA7GTa8BhVKOJ1FzldBYx3w"
FOOOCUS_API = "http://127.0.0.1:7865"


logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)


# ===========================
#  /start
# ===========================
async def start(update, context):
    await update.message.reply_text("机器人已启动，发送 prompt 生成图片！")


# ===========================
#  消息处理
# ===========================
async def handle_message(update, context):
    prompt = update.message.text.strip()

    await update.message.reply_text("开始生成，请稍等...")

    try:
        payload = {
            "prompt": prompt,
            "seed": -1,
            "steps": 30,
            "width": 768,
            "height": 1024
        }

        r = requests.post(f"{FOOOCUS_API}/v1/generate", json=payload, timeout=60)
        data = r.json()

        images = data.get("images", [])

        if not images:
            await update.message.reply_text("生成失败，没有返回图片。")
            return

        for img in images:
            await update.message.reply_photo(img)

    except Exception as e:
        await update.message.reply_text(f"错误：{e}")


# ===========================
# 不再使用 asyncio.run！
# ===========================
def main():
    app = ApplicationBuilder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    print("🤖 Telegram Bot 已启动")
    app.run_polling()   # <==== 官方推荐写法


if __name__ == "__main__":
    main()
