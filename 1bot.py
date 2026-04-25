import asyncio
import requests
from aiogram import Bot, Dispatcher, types, F
from aiogram.client.session.aiohttp import AiohttpSession

API_KEY = "TEST_API_KEY_123"
API_BASE = "https://4181d00.r33.cpolar.top"
API_GENERATE = f"{API_BASE}/generate"
API_JOB = f"{API_BASE}/job/"
API_IMAGE = f"{API_BASE}/image/"

BOT_TOKEN = "8542283786:AAG0afzXCo6O0YcPf7aPdM3lQuXiCKxgiz0"

async def main():
    # ⚠ Telegram 必须走代理，否则连不上 api.telegram.org
    session = AiohttpSession(proxy="http://127.0.0.1:7897")

    bot = Bot(token=BOT_TOKEN, session=session)
    dp = Dispatcher()

    @dp.message(F.text == "/start")
    async def start_handler(msg: types.Message):
        await msg.answer("欢迎使用 AI 图片生成机器人！发送文字即可生成图片！")

    @dp.message(F.text)
    async def generate_handler(msg: types.Message):
        prompt = msg.text
        await msg.answer("图片生成中，请稍等…")

        res = requests.post(
            API_GENERATE,
            headers={
                "X-API-Key": API_KEY,
                "Content-Type": "application/json",
            },
            json={"prompt": prompt, "steps": 30},
        )
        job_id = res.json()["job_id"]

        while True:
            job = requests.get(
                API_JOB + str(job_id),
                headers={"X-API-Key": API_KEY},
            ).json()

            if job["status"] == "done":
                img_url = f"{API_IMAGE}{job_id}"

                # Telegram 用代理访问 api.telegram.org
                # 但 Telegram 服务器自己访问你的图片，不走你的代理
                await msg.answer_photo(img_url, caption="生成完成！")
                break

            if job["status"] == "error":
                await msg.answer("生成失败：" + job["error_message"])
                break

            await asyncio.sleep(1)

    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
