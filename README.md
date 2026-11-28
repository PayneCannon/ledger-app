# 個人本地記帳與資產視覺化系統（Local-First Personal Ledger）

> **100% 本地 SQLite 隱私優先、零付費 API 月費、支援 Telegram 隨手記帳與台灣電子發票離線解碼**

一套專為個人電腦打造的本地記帳與投資資產管理系統。全部帳務資料儲存在單一本機 `SQLite` 檔案（`data/ledger.db`）中，不開外網 Port、不依賴付費雲端服務，卻能同時享有視覺化收支儀表板、信用卡對帳、代墊款拆帳追蹤、投資組合試算、統一發票自動對獎與 Telegram 行動記帳體驗。

---

## 核心功能

1. **收支分析儀表板**
   - 支援任意日期區間、多幣別切換、YoY／MoM 同期比較、主／子分類圓餅圖與明細下鑽。
   - 一鍵「排除代墊收支」，還原真實個人生活開銷。
2. **明細與對帳中心**
   - 全歷史關鍵字／商家／發票號碼搜尋、編輯、跨幣別換匯與**代墊拆帳**。
   - 內建**信用卡對帳模式**：輸入帳單總額並逐筆勾選核對，即時計算差額。
3. **代墊款追蹤看板**
   - 依群組（專案、公司、朋友、代買等）追蹤未收回款項與已代墊天數，支援**一鍵批次合併核銷入帳**。
4. **投資理財與試算工作台（What-If Simulator）**
   - 管理股票／ETF（移動平均成本、配息、拆分、增資、已實現／未實現損益）、外幣、黃金存摺、定存單與貸款本利拆帳。
   - 支援即時報價與匯率純試算（不寫入資料庫）、歷史淨資產快照曲線、固定開支盤點與財務里程碑追蹤。
5. **帳戶基準與現金盤點**
   - 設定餘額起算基準日與期初餘額，支援**現金一鍵盤點**自動生成盤差校正紀錄。
6. **Telegram 行動快記 ＋ 台灣電子發票離線解碼與對獎**
   - 串接免費 Google Apps Script 暫存信箱（詳見 [`docs/PHASE2_GAS_TELEGRAM_GUIDE.md`](docs/PHASE2_GAS_TELEGRAM_GUIDE.md)），電腦關機也能隨時記帳，開機自動同步並清空雲端暫存。
   - 內建本機離線電子發票雙 QR Code 解析、OCR 與統一發票自動對獎中心。

---

## 技術架構

- **後端**：Python 3.10+、FastAPI、SQLAlchemy、SQLite、`zxing-cpp` + `OpenCV` + `RapidOCR`（離線發票辨識）
- **前端**：React 19、TypeScript、Vite、Tailwind CSS v4、Apache ECharts
- **行動暫存（選配）**：Google Apps Script (`gas/Code.gs`) ＋ Telegram Bot

---

## 快速開始（Windows）

### 環境需求
- **Python 3.10+**
- **Node.js 18+**（含 npm）

### 1. 初次安裝依賴與建置前端

直接雙擊執行：
```bat
scripts\首次環境安裝.bat
```

或於終端機手動執行：
```powershell
# 1. 建立後端虛擬環境並安裝依賴
cd backend
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt

# 2. 建置前端靜態檔
cd ..\frontend
npm install
npm run build
```

### 2. 載入內建範例資料庫（選配，推薦首次體驗）

本專案內附一份 100% 虛構去識別化的範例帳本（[`examples/demo_ledger.db`](examples/demo_ledger.db)），包含 2 年模擬收支、信用卡對帳、代墊款、ETF／台股／黃金／定存／貸款與電子發票對獎資料。

雙擊執行（若本機已有 `data/ledger.db` 會自動中止，絕不覆蓋真實帳本）：
```bat
scripts\載入範例資料庫.bat
```

若想重新產生範例資料庫，也可執行：
```powershell
cd backend
.\.venv\Scripts\python.exe seed_demo.py --output ..\examples\demo_ledger.db --force
```

### 3. 啟動系統

雙擊執行：
```bat
scripts\啟動記帳系統.bat
```
啟動後會自動開啟瀏覽器前往 `http://127.0.0.1:8000`。

---

## 隱私與安全設計

- **真實帳本永不進版控**：`.gitignore` 已預設排除 `data/*.db*`、`data/backups/`、`*.xlsx`、`*.csv`、`.env` 與個人化對應檔 `backend/mapping.local.json`。
- **零硬編碼密鑰**：Telegram Bot Token、User ID 與 GAS Sync Secret 皆透過網頁設定頁儲存在本機 SQLite 中，不會寫入任何程式碼檔案。
- **不對外開放 Port**：後端僅監聽 `127.0.0.1:8000`。

---

## 延伸閱讀

- [完整操作手冊](docs/USER_MANUAL.md)
- [Phase 1 使用說明](docs/PHASE1_GUIDE.md)
- [Phase 2：Telegram ＋ 免費 GAS 暫存信箱部署指南](docs/PHASE2_GAS_TELEGRAM_GUIDE.md)

## License

[MIT](LICENSE)
