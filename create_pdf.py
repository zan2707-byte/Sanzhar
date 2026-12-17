import os
import pymupdf

input_dir = r'C:\Users\User\OneDrive\Desktop\Grammar_книга_скриншоты'
output_pdf = r'C:\Users\User\projects\raskhody\Grammar_книга_для_печати.pdf'

files = sorted([f for f in os.listdir(input_dir) if f.lower().endswith('.png')])
print(f'Found {len(files)} image files.')

doc = pymupdf.open()
for i, filename in enumerate(files):
    img_path = os.path.join(input_dir, filename)
    img_doc = pymupdf.open(img_path)
    rect = img_doc[0].rect
    page = doc.new_page(width=rect.width, height=rect.height)
    page.insert_image(rect, filename=img_path)
    img_doc.close()
    if (i + 1) % 20 == 0 or (i + 1) == len(files):
        print(f'Added {i+1}/{len(files)} pages...')

doc.save(output_pdf)
doc.close()
print(f'PDF created successfully: {output_pdf}')
