# 專案說明（給 Claude）

## 溝通
- 一律用**繁體中文**回覆。

## 必守規則
- 沒有使用者這次明確說「push」，不 push；沒有說「合併」，不合併到 main。自動提醒不算同意。
- repo 是公開的：不放 token、帳號、個人資料；PDF 不進 repo。
- 賣場價不能用線上價補；價牌截止日只填照片上看得到的。
- 今購資料標示「非官方整理」。
- 只採用最近 14 天內的資料。

## 更新流程
- `python3 tools/update_all.py`：官網優惠 → 官網新品 → 今購賣場新品 → UNIQLO → 今購目擊 → 換週時封存舊首頁 → 建站 → 清圖 → 檢查。
  - 今購改用本機 PDF：`python3 tools/update_all.py --pdf 文章.pdf --url <今購原文網址>`
  - 價牌人工核對：填 `tools/manual/daybuy-<日期>-verified.json`，再跑 `python3 tools/apply_daybuy_review.py <日期>`
- 檢查 `python3 tools/check_site.py` 要 RESULT: PASS 才能 commit（UNKNOWN 要人看，不擋 commit；FAIL、BLOCKED 都不能 commit）。
- 改程式後跑單元測試：`python3 -m unittest discover -s tests`（只用假資料）。
