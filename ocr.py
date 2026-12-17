from PIL import Image
import pytesseract

img = Image.open('C:/Users/User/projects/raskhody/screenshot.png')
text = pytesseract.image_to_string(img, lang='rus+eng')
print(text)