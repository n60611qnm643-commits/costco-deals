"""測試共用：假資料（synthetic fixtures）。商品名稱、貨號都是虛構的，不含任何真實個資。"""
import io
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from PIL import Image  # noqa: E402


def fake_jpeg(path, size=(800, 600), color=(200, 30, 30)):
    """產生一張假照片：上半紅、下半白（方便檢查裁切位置）。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im = Image.new("RGB", size, (255, 255, 255))
    im.paste(Image.new("RGB", (size[0], size[1] // 2), color), (0, 0))
    im.save(path, "JPEG", quality=90)
    return path


def jpeg_bytes(size=(400, 300)):
    b = io.BytesIO()
    Image.new("RGB", size, (10, 120, 200)).save(b, "JPEG")
    return b.getvalue()


def tmp_root():
    d = tempfile.mkdtemp(prefix="costco-test-")
    os.makedirs(os.path.join(d, "data"))
    return d


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
