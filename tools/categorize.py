"""商品分類：官網分類路徑 → 人工指定 → 高準確關鍵字 → 來源分類 → 一般關鍵字。

各爬蟲與 build_site 共用，避免「明明看得出來卻被分到其他」。
"""
import json
import os
import re

OTHER = "📦 其他"
FRESH, FOOD, DRINK = "🥩 生鮮冷藏／冷凍", "🍪 食品零食", "☕ 飲料咖啡"
HOME, BEAUTY, HEALTH = "🧻 日用品清潔", "🧴 美妝個人護理", "💊 保健用品"
TECH, KITCHEN, WEAR = "💻 3C家電", "🍳 廚房居家", "👕 服飾運動"
KIDS, CAR, PET, JEWEL = "👶 母嬰兒童", "🚗 汽車用品", "🐶/🐱 寵物用品", "💍 珠寶手錶"

OVERRIDE_FILE = os.path.join(os.path.dirname(__file__), "manual", "category_overrides.json")

# 不論來源分類，名稱一看就知道的（今購 WP 分類、舊關鍵字常把這些放錯）
STRONG = [
    (JEWEL, r"24K|22K|18K|K金|黃金|金條|金幣|金飾|PAMP|999\.9|鑽石|鑽戒|項鍊|戒指|手鍊|耳環|墜飾"),
    (PET, r"寵物|犬|貓(?!頭鷹)|(?<!熱)狗(?!狗玩偶)|\bPET\b|CESAR|PURINA|ZIWI|MON PETIT|飼料"),
    (DRINK, r"威士忌|白蘭地|干邑|啤酒|葡萄酒|紅酒(?!杯)|白酒(?!杯)|利口酒|伏特加|清酒|香檳(?!杯)|琴酒|蘭姆酒|高粱|氣泡酒|梅酒|調酒"
            r"|(?<!料理)(?<!米)酒(?!精|杯|器|櫃|架|瓶)"),
]

# 一般關鍵字：由上往下第一個符合者（順序有意義：家電複合詞→衣物→冷凍→飲品→零食→生鮮…）
KEYWORDS = [
    (TECH, r"麵包機|咖啡機|洗碗機|製冰機|電鍋|溫控壺|快煮壺|電熱水瓶|旅充|轉接座|攝影機|冷凍櫃|冰箱|吹風|直髮|捲髮|筆記型電腦|電腦|筆電"
           r"|清潔機|洗地機|吸塵器|除濕機|清淨機|電動牙刷|沖牙機|微波爐|烤箱|氣炸"),
    (KIDS, r"兒童|大童|幼童|童裝|嬰|寶寶|幫寶適|拉拉褲|晚安褲|尿布|紙尿褲|LEGO|樂高|玩具|積木|玩偶|絨毛|點讀|桌遊|骰子|拼圖"),
    (WEAR, r"襪|上衣|毛衣|外套|褲(?!架)|鞋(?!櫃|架)|帽|背包|後背包|側背|托特|旅行袋|行李箱|背心|睡衣|內衣|圍巾|手套|折傘|雨傘"),
    (FRESH, r"冷凍|冷藏|雪糕|雪酥|冰淇淋|冰棒"),
    (HEALTH, r"維生素|維他命|魚油|益生菌|葉黃素|膠囊|錠|保健|中藥|勝昌|散(?=\s|$|[\d（(])|藥膏|金絲膏|貼布|痠痛|酸痛|萬金油|雞精|隱形眼鏡|隱型眼鏡|紅麴|納豆|口罩|乳清|蛋白粉|葡萄糖胺"),
    (DRINK, r"牛奶|鮮奶|豆漿|果汁|優酪乳|發酵乳|乳飲|飲(?!食)|氣泡水|礦泉水|可樂|汽水|拿鐵|奶茶|蔓越莓汁|椰子水"),
    (HOME, r"衛生紙|廚房紙巾|紙巾|濕紙巾|濕巾|洗衣|清潔|洗碗|垃圾袋|保鮮膜|鋁箔|柔軟精|漂白|除臭|除濕盒|電池|洗手乳|去漬"),
    (BEAUTY, r"洗面|洗臉|潔顏|潔膚|美白|洗髮|潤髮|沐浴|乳液|霜|精華|安瓶|面膜|化妝|彩妝|口紅|香水|防曬|牙膏|牙線|牙刷|刮鬍|身體乳|護手|卸妝|香氛|擴香|蠟燭|融蠟"
             r"|AVEDA|衛生棉|安睡褲|髮"),
    (FOOD, r"肉乾|肉鬆|魚鬆|肉酥|洋芋片|餅乾|巧克力|糖果|軟糖|堅果|果乾|泡麵|罐頭|穀物|燕麥|麥片|麵包|吐司|蛋糕|可頌|貝果|甜甜圈|麻糬|鬆餅|夾心捲"
           r"|白飯|白米|糙米|胚芽米|米果|米粉|麵(?!膜)|餅|醬|調味|蜂蜜|零嘴|零食|爆米花|海苔|花生|杏仁|腰果|核桃"),
    (FRESH, r"蘋果|香蕉|草莓|(?<!紅)葡萄(?!酒|乾|柚汁)|奇異果|藍莓|櫻桃|柳橙|柑|橘|芭樂|酪梨|番茄|蕃茄|鳳梨|芒果|西瓜|哈密瓜|水梨|柿"
            r"|馬鈴薯|地瓜|洋蔥|高麗菜|白菜|蔬菜|生菜|沙拉|菇|玉米|雞蛋|鮮蛋"
            r"|和牛|牛排|牛肉|豬|雞|鴨|羊(?!毛)|(?<!桂)肉|魚|鮭|鮪|鯛|蝦|蟹|干貝|扇貝|蚵|海鮮|下巴|生魚片|壽司"
            r"|優格|乳酪|起司|乾酪|奶油|火腿|培根|香腸|熱狗|泡菜|水餃|煎餃|餃|包子|蘿蔔糕|豆腐|橄欖|便當|餐盒|慕斯|布丁"),
    (DRINK, r"咖啡|茶(?!壺|杯|几|具)"),
    (CAR, r"汽車|車用|全車|車貼|輪胎|胎壓|機油|救車|頭盔|安全帽|雨刷|行車記錄"),
    (JEWEL, r"錶(?!帶)"),
    (TECH, r"(?<!有)(?<!手)機|燈|揚聲器|喇叭|耳機|螢幕|顯示器|電視|鍵盤|滑鼠|相機|充電|延長線|電源|手電筒|清淨|除濕"
           r"|吸塵|掃地|洗地|投影|PS5|SWITCH|IPAD|IPHONE|手機|平板|體重計|智慧鎖|電子鎖|電暖|風扇|音響"),
    (WEAR, r"衣(?!架|櫃)|鞋|運動|滑板|自行車|單車|高爾夫|球|瑜珈|傘"),
    (KITCHEN, r"砧板|推車|瓦斯|鍋|餐具|碗|盤|瀝水|椅|沙發|床|枕|被|毯|收納|置物|刀|杯|壺|墊|櫃|桌|馬桶|架|盆栽|花瓶|毛巾|浴巾|窗簾|地毯"
              r"|工具|螺絲|保鮮盒|盒|聖誕|裝飾|包裝紙|緞帶"),
]
STRONG = [(c, re.compile(p, re.I)) for c, p in STRONG]
KEYWORDS = [(c, re.compile(p, re.I)) for c, p in KEYWORDS]

_overrides = None


def overrides():
    global _overrides
    if _overrides is None:
        try:
            with open(OVERRIDE_FILE, encoding="utf-8") as f:
                _overrides = {str(k): v for k, v in json.load(f).items() if not k.startswith("_")}
        except FileNotFoundError:
            _overrides = {}
    return _overrides


def strong(name):
    for cat, rx in STRONG:
        if rx.search(name or ""):
            return cat
    return None


def keyword(name):
    for cat, rx in KEYWORDS:
        if rx.search(name or ""):
            return cat
    return None


def explain(name):
    for kind, rules in (("strong", STRONG), ("kw", KEYWORDS)):
        for cat, rx in rules:
            m = rx.search(name or "")
            if m:
                return kind, cat, m.group(0)
    return None


def classify(name, path_cat=None, hint=None, code=None):
    """path_cat：官網分類路徑對應結果（最可信）；hint：來源網站分類（今購 WP 等，可信度較低）。"""
    ov = overrides().get(str(code)) if code else None
    if ov:
        return ov
    if path_cat and path_cat != OTHER:
        # 官網把冷藏飲品（豆漿、優酪乳、瓶裝咖啡）放在冷藏區，這裡改歸飲料
        if path_cat == FRESH and keyword(name) == DRINK:
            return DRINK
        return path_cat
    return strong(name) or (hint if hint and hint != OTHER else None) or keyword(name) or OTHER


def refine(item):
    """建站時補救：人工指定優先；仍是「其他」的再用名稱判斷一次（不打 API）。"""
    ov = overrides().get(str(item.get("item_no")))
    if ov:
        return ov
    cat = item.get("category") or OTHER
    if cat == OTHER:
        cat = strong(item.get("product_name")) or keyword(item.get("product_name")) or OTHER
    return cat
