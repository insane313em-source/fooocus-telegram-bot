import pyautogui
import time

print("5 秒后开始打印鼠标坐标，移动你的鼠标到目标位置……")
time.sleep(5)
try:
    while True:
        x, y = pyautogui.position()
        print(f"当前位置: ({x}, {y})")
        time.sleep(0.5)
except KeyboardInterrupt:
    print("结束")