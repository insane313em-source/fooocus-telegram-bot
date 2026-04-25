import time
import pyautogui
import pygetwindow as gw

# ====== 你的 Fooocus 配置（改成你的） ======
FOOOCUS_WINDOW_TITLE_KEYWORD = "Fooocus"

PROMPT_BOX_POS = (294, 889)
NEGATIVE_BOX_POS = (1265, 708)
GENERATE_BTN_POS = (1117, 906)
# ==========================================


def focus_fooocus_window():
    try:
        windows = gw.getWindowsWithTitle(FOOOCUS_WINDOW_TITLE_KEYWORD)
        if not windows:
            print("❌ 找不到 Fooocus 窗口，请确认已打开。")
            return False
        w = windows[0]
        if not w.isActive:
            print("👉 正在激活 Fooocus 窗口...")
            w.activate()
            time.sleep(0.5)
        if not w.isMaximized:
            print("👉 正在最大化窗口...")
            w.maximize()
            time.sleep(0.5)
        return True
    except Exception as e:
        print("❌ 激活窗口失败：", e)
        return False


def test_gui_actions():
    print("5 秒后开始自动化测试，请把鼠标键盘放开，不要动！！！")
    time.sleep(5)

    if not focus_fooocus_window():
        return

    print("✔ 已激活 Fooocus，开始测试输入框...")

    # 测试输入 prompt
    pyautogui.moveTo(PROMPT_BOX_POS[0], PROMPT_BOX_POS[1], duration=0.4)
    pyautogui.click()
    time.sleep(0.2)
    pyautogui.hotkey("ctrl", "a")
    pyautogui.typewrite("THIS IS PROMPT TEST", interval=0.02)

    print("✔ Prompt 输入框填充完成")

    # 测试 negative prompt
    pyautogui.moveTo(NEGATIVE_BOX_POS[0], NEGATIVE_BOX_POS[1], duration=0.4)
    pyautogui.click()
    time.sleep(0.2)
    pyautogui.hotkey("ctrl", "a")
    pyautogui.typewrite("THIS IS NEGATIVE TEST", interval=0.02)

    print("✔ Negative 输入框填充完成")

    # 测试生成按钮
    pyautogui.moveTo(GENERATE_BTN_POS[0], GENERATE_BTN_POS[1], duration=0.4)
    pyautogui.click()
    print("✔ 已点击生成按钮（仅测试，不会影响生成）")

    print("\n🎉 自动化 GUI 测试完成！如果 Fooocus 输入框出现测试文字 + 按钮被点击，就说明坐标准确！")


if __name__ == "__main__":
    test_gui_actions()