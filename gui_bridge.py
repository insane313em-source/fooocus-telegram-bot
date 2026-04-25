from flask import Flask, request, jsonify
import requests
import threading
import time
import base64

app = Flask(__name__)

FOOOCUS_URL = "http://127.0.0.1:7865"   # Fooocus GUI 端口
TELEGRAM_BOT_TOKEN = "8542283786:AAFP6qZBs_3EfA7GTa8BhVKOJ1FzldBYx3w"

import telegram
bot = telegram.Bot(token=TELEGRAM_BOT_TOKEN)

def wait_and_send(chat_id, task_id):
    """轮询 /result/xxx，直到图片生成"""
    while True:
        try:
            r = requests.get(f"{FOOOCUS_URL}/result/{task_id}")
            data = r.json()

            if data.get("status") == "processing":
                time.sleep(1)
                continue

            if data.get("status") == "done":
                for img_b64 in data.get("images", []):
                    bot.send_photo(chat_id=chat_id, photo=img_b64)
                return

            if data.get("status") == "error":
                bot.send_message(chat_id, f"生成失败：{data.get('message')}")
                return

        except:
            time.sleep(1)


@app.post("/generate")
def generate():
    data = request.json
    prompt = data["prompt"]
    chat_id = data["chat_id"]

    payload = {
        "prompt": prompt,
        "negative_prompt": "",
        "session": "telegram"
    }

    try:
        r = requests.post(f"{FOOOCUS_URL}/generate", json=payload)
        res = r.json()

        task_id = res.get("task_id")
        if not task_id:
            return jsonify({"error": "没有 task_id，Fooocus API 无效"}), 500

        threading.Thread(target=wait_and_send, args=(chat_id, task_id)).start()
        return jsonify({"msg": "任务已提交"}), 200

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.get("/")
def home():
    return "Bridge 正常运行"


if __name__ == "__main__":
    print("Bridge 启动：http://127.0.0.1:5005")
    app.run(host="0.0.0.0", port=5005)
