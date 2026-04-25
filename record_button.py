import pyautogui
import time

print("5 秒后开始捕获，你移动鼠标到 Generate 按钮上并点击一次即可…")
time.sleep(5)

print("请在 10 秒内点击 Fooocus 的 ‘Generate’ 按钮…")

for i in range(100):
    x, y = pyautogui.position()
    if pyautogui.mouseDown():
        print(f"捕获成功，按钮坐标： ({x}, {y})")
        exit()

    time.sleep(0.1)

print("未检测到点击，请重试。")
