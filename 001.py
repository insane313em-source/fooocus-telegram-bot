import pyautogui
import pytesseract

pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

# 截一小块你屏幕的区域
img = pyautogui.screenshot(region=(999, 852, 210, 23))
text = pytesseract.image_to_string(img)

print("识别结果：", repr(text))
