import os
import requests

# 设置你的代理
os.environ['HTTP_PROXY'] = "http://127.0.0.1:7897"
os.environ['HTTPS_PROXY'] = "http://127.0.0.1:7897"

try:
    r = requests.get("https://api.telegram.org", timeout=5)
    print("状态码:", r.status_code)
except Exception as e:
    print("错误:", e)

