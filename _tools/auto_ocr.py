"""网关自动 OCR 模块。被 feishu_gateway.py 调用。"""
import os
import io
from datetime import datetime
from pathlib import Path

def auto_ocr_card(filepath: Path, urls: list[str]):
    """自动下载 mmbiz 图片并 OCR，结果写回卡片正文。"""
    mmbiz_urls = [u for u in urls if "mmbiz.qpic.cn" in u]
    if not mmbiz_urls:
        return

    os.environ["TESSDATA_PREFIX"] = str(ROOT / "_tools" / "tessdata")
    from PIL import Image
    import pytesseract, io
    pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

    ocr_parts = []
    for i, url in enumerate(mmbiz_urls[:5]):
        try:
            rsp = requests.get(url, timeout=15)
            img = Image.open(io.BytesIO(rsp.content))
            text = pytesseract.image_to_string(img, lang="chi_sim+eng").strip()
            if text:
                ocr_parts.append(f"### OCR 图{i+1}\n{text}")
        except Exception as e:
            log(f"  OCR image {i+1} failed: {e}")

    if not ocr_parts:
        return

    ocr_block = "\n\n---\n\n".join(ocr_parts)
    card_text = filepath.read_text(encoding="utf-8")
    placeholder = "###  Core Architecture & Deep Substance Extractions"
    replacement = f"###  自动 OCR 提取 ({datetime.now().strftime('%H:%M')})\n\n{ocr_block}"

    if placeholder in card_text:
        card_text = card_text.replace(placeholder, replacement)
    else:
        card_text += f"\n\n{replacement}"

    card_text += f"\n\n>  自动 OCR 于 {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
    filepath.write_text(card_text, encoding="utf-8")
    log(f"  OCR: {len(ocr_parts)}/{len(mmbiz_urls)} images")