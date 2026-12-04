"""把同型號、只差尺寸／度數／坪數／顏色的官網商品歸成一組。

做法：從品名拿掉「規格」部分（坪數、kW、吋數、度數、型號代碼、英文款式名、尾端顏色），
剩下的部分當作型號；同分類、同型號、至少兩筆就歸成一組。被拿掉的部分當作該規格的標籤。
"""
import re

SPEC_PATTERNS = [
    r"\d+(?:\.\d+)?\s*-\s*\d+(?:\.\d+)?\s*坪",   # 2.3 - 3.1坪
    r"\d+(?:\.\d+)?\s*坪",
    r"\d+(?:\.\d+)?\s*kW",
    r"\d+(?:\.\d+)?\s*吋",
    r"\d+\s*度",
    r"(?<![A-Za-z0-9])(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{6,}(?![A-Za-z0-9])",  # 型號代碼，例如 QA55QN70HAXXZW、55A400M
    r"(?<![A-Za-z0-9])[A-Z]{3,}(?![A-Za-z0-9])(?:\s*(?:抗藍光|金屬))?",              # 英文款式名，例如 COLE、KYNE、MCKAY 抗藍光
]
COLORS = ["薄荷綠", "薰衣草紫", "黑色", "白色", "灰色", "藍色", "粉色", "紅色", "綠色", "米色", "棕色", "黑", "白", "灰", "藍", "粉"]
# 這些英文字是品名的一部分，不當作款式拿掉
KEEP_WORDS = {"LED", "QLED", "QNED", "OLED", "AI", "MINI", "NEO", "DHA", "SPF", "PA", "LG", "TCL", "BOSCH", "SMS", "THE", "CO"}


def split_spec(name):
    """回傳 (型號字串, 規格標籤)。"""
    spec = []
    base = name

    def take(m):
        word = m.group(0)
        if word.strip().upper() in KEEP_WORDS:
            return word
        spec.append(word.strip())
        return " "

    for pat in SPEC_PATTERNS:
        base = re.sub(pat, take, base)
    for c in COLORS:
        if base.rstrip().endswith(" " + c):
            base = base.rstrip()[: -len(c)]
            spec.append(c)
            break
    base = re.sub(r"\s+", " ", base).strip(" -")
    return base, " ".join(spec)


def first_number(label):
    m = re.search(r"\d+(?:\.\d+)?", label)
    return float(m.group(0)) if m else 0.0


def group_items(items):
    """回傳列表，元素為單一商品 dict，或 {"group": True, "model": ..., "variants": [...]}。保持原順序。"""
    keyed = {}
    order = []
    for it in items:
        model, label = split_spec(it["product_name"])
        key = (it["category"], model.lower()) if label else None
        if key is None:
            order.append(("single", it))
            continue
        if key not in keyed:
            keyed[key] = []
            order.append(("key", key))
        keyed[key].append(dict(it, variant_label=label))
    out = []
    for kind, val in order:
        if kind == "single":
            out.append(val)
            continue
        vs = keyed[val]
        if len(vs) == 1:
            v = dict(vs[0])
            v.pop("variant_label", None)
            out.append(v)
        else:
            vs.sort(key=lambda v: (first_number(v["variant_label"]), v["variant_label"]))
            out.append({"group": True, "model": split_spec(vs[0]["product_name"])[0], "category": val[0], "variants": vs})
    return out
