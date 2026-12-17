import easyocr
reader = easyocr.Reader(['en', 'ru'])
result = reader.readtext(r'C:\Users\User\projects\raskhody\screenshot.png', detail=0)
print('\n'.join(result))