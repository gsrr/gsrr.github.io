# Family Hub — Enhancement Specification

版本：Draft 0.5 | 狀態：討論稿，待核准後實作

## 1. 範圍與相容性
以現有 MVP SPEC.md 為基準。本文件為增量規格，不覆寫原始檔案。保留 React / FastAPI / PostgreSQL / Nginx / Docker Compose 架構、家庭隔離、Notes 權限、週期日期規則及 Family Bank 虛擬帳本。以下數值除明確討論方向外均為建議初始設定。帳號管理（個人資料修改、密碼修改、帳號刪除及管理權移轉）暫不納入本次增強範圍，維持既有功能；註冊與驗證安全仍保留。

## 2. UI 與 RWD
- 網站背景低飽和、非純白；便利貼採較高飽和色，形成視覺層次。深色文字、足夠對比、適度圓角與陰影。
- 建議背景 #F0EDE6；卡片色彩：距今天 >7 天 #A8D9A5、4–7 天 #FFD09A、2–3 天 #FFE477、1 天 #F5B2CF、今天 #F3A09A、過期 #C9CDD2、無日期 #FFFFFF。色碼待確認；保留 Asia/Taipei 日期計算與原有排序。
- 手機一般雙欄、極窄單欄、平板三欄、桌面四欄；固定一致卡片高度，標題最多兩行、內容最多四行，超出以省略號呈現。點擊可讀完整內容；非擁有者維持唯讀。
- 保留四角圖示與直接操作方式。手機觸控、鍵盤操作、焦點管理及文字對比須測試；銀行交易列表手機單欄。實機測試仍待進行。

## 3. Family Notes 字數限制
取代原 MVP 標題 200 chars、內容 20000 chars 的新增及編輯限制。
- 標題必填：40 加權單位（約 20 中文字）；內容選填：200 加權單位（約 100 中文字）。
- 建議 ASCII 字元 1、其他 Unicode code point 2；空白及換行計入。這是簡化規則，不等同 X 的完整計數規則；emoji 組合字元可能計為多個單位。
- 前後端使用一致計數；顯示已用量/上限。鍵盤、貼上、語音、AI 產出皆受限制。中文 IME 組字期間不截斷，完成組字後驗證。超限不得儲存；API 回 422。既有超長資料保留可讀，不靜默截斷；編輯文字時提示縮短，單純 metadata 修改不受影響（建議）。

## 4. AI 快速新增（延後實作，待正式導入 LLM）
本階段僅預留可選的 AI provider/service interface、feature flag（預設關閉）及未來解析結果 schema；不得串接 LLM、呼叫外部 AI、要求 API Key 或顯示不可用的 AI 操作入口。以下為未來需求，非本階段驗收項目。
- 手動新增保持可用。使用者可透過裝置內建語音輸入或文字輸入自然語句，主動要求 AI 解析；不在每次鍵入或瀏覽時呼叫。
- AI 建議標題、內容、既有 category enum、日期、是否週期及 period_type。提供 Asia/Taipei 當日日期；無法判斷時不猜測，交由使用者確認。AI 結果先預覽再儲存；預設私人，不由 AI 決定分享或權限。
- 僅傳本次文字與必要分類規則，不傳歷史對話、家庭帳本、銀行資料或其他家庭成員資料。明示外部 AI 資料處理。輸出以 schema 驗證，日期與週期使用現有規則；禁止工具呼叫或任意外部操作。
- 文字 API 與語音辨識費用分開；裝置內建語音不保證離線或所有瀏覽器支援。模型及供應商待實測選擇，不固定未驗證的價格。
- 成本估算：每次 600 input + 100 output tokens；每人每日一張、30 日，1/10/100 人分別 30/300/3000 次，每月總 tokens 21,000/210,000/2,100,000。費用 = (input tokens × input 單價 + output tokens × output 單價)/1,000,000（單價以每百萬 tokens 計）；另計重試、推理、稅及匯率。實際用量須量測。

## 5. AI API 財務安全
Phase 4 僅建立與供應商無關的安全基礎，可用 mock 驗證額度與熔斷；實際供應商串接及付費請求待 LLM 導入後另行核准。
- 獨立專案與 API Key；不使用任職公司資源。測試與正式分離，Key 僅 backend secrets，禁止出現在 frontend、Git、log。限制供應商權限與模型，預付及關閉自動儲值若供應商支援；供應商預算通知不是硬上限。
- 建議每帳號每日 10 次、每分鐘 3 次；input 上限 1000 tokens（含 prompt）、output 上限 200（含可計費推理量，若模型支援）；全站並行 5 次；最多一次重試且須重新預扣。每日 NT$10、每月 NT$150–300（最終待確認）。
- PostgreSQL 原子交易同時檢查每日/月預算、帳號/家庭額度與並行上限；送出前按最大可能成本預扣，回傳後依 usage 結算。逾時或未知計費不得立即釋放全部預扣，待核對。所有重試均計費與限流；冪等鍵避免重複提交。使用固定精度金額及保守匯率/費率，未知費率或無法驗證額度時拒絕 AI 請求。
- 全站預算達上限或緊急開關關閉時停止新 AI 請求，手動 Notes / Bank 照常運作。管理員可看用量、預扣、異常、失敗與告警，不記錄敏感原文。Key 外洩可能繞過本地上限，需供應商側限制及撤銷機制。
- AI 權限獨立於註冊：初期僅自己及核准家庭；公開後可採家庭共用試用額度或付費方案。曾討論驗證後每日 3 次、正常使用 7 日後 10 次、付費 50 次，均未定案；不因新建帳號或家庭自動無限發放額度。

## 6. Registration Security（Phase 3）
本階段只實作 Canvas Game 與 Email Verification。其他註冊安全模組不實作、不預留 interface、設定或 UI；既有家庭加入邀請功能不受影響。AI 額度及預算控制不受此變更影響。

### 6.1 設定與流程
```yaml
registration:
  enabled: true
  security_modules:
    - canvas_game
    - email_verification
  canvas_game:
    selection_mode: random
    games:
      - moving_ball
      - whack_a_mole
      - number_sequence
      - shape_matching
      - odd_one_out
      - bubble_pop
    required_games: 1
    challenge_expiry: 60
    max_attempts: 5
  email_verification:
    expiry_seconds: 600
```
- security_modules 控制兩項驗證是否啟用；games 控制可抽選遊戲。所有啟用模組均須通過。基本欄位、密碼及唯一性驗證不可關閉。Backend 為設定權威，前端依設定顯示；未知 ID 或啟用遊戲但清單為空時拒絕錯誤設定，不靜默跳過。第一版使用 YAML，不開發設定後台。
- 流程：填寫註冊資料 → Backend 隨機抽選遊戲 → 遊戲驗證 → 一次性通關憑證 → Email 驗證 → 建立帳號。停用的模組跳過；保留原 username/password/display name，新增 Email 欄位。可用待註冊資料保存驗證狀態，不讓未完成驗證的使用者取得正式 session。

### 6.2 六款 Canvas 遊戲（全部實作）
| ID | 遊戲 | 建議通關條件 |
|---|---|---|
| moving_ball | 捕捉移動圓球 | 命中 5 次 |
| whack_a_mole | 打地鼠 | 命中 5 次 |
| number_sequence | 數字順序 | 依序點擊 1–9 |
| shape_matching | 相同圖形配對 | 完成 3 組 |
| odd_one_out | 找出異類 | 找出唯一不同形狀或顏色，答對 5 次 |
| bubble_pop | 戳破泡泡 | 戳破 10 顆 |

- 統一 HTML5 Canvas、Click/Tap，禁止拖曳、迷宮、拼圖及主觀分類題。目標 5–15 秒通關；關卡有效 60 秒、單關最多 5 次嘗試為建議值。提供清楚指示、足夠觸控面積及不單靠顏色的辨識方式；無障礙替代操作方案待確認。
- 共用 Game Engine：rendering、animation、mouse/touch input、collision detection、score、responsive canvas、random challenge、game interface。每款可獨立啟停，Backend 從啟用清單隨機抽選一款。
- Backend 產生不可預測 Challenge ID、關卡參數、有效期，綁定註冊流程；驗證操作座標、時序、順序、關卡狀態、重複命中及有效期，不信任前端分數。使用一致座標系統並考慮網路延遲。成功後原子消耗關卡，發放短效一次性通關憑證；建立帳號時原子消耗憑證。

### 6.3 Email Verification
- 短效隨機憑證、雜湊儲存、一次性使用，綁定待註冊 Email 與流程；驗證成功後才能完成註冊（啟用此模組時）。重送使舊憑證失效，避免帳號枚舉；過期待註冊資料清理。Email 供應商及既有帳號相容策略待確認，不強制鎖定既有帳號。
- 不實作 IP Rate Limit、Global Rate Limit、Disposable Email Block、Turnstile、網站註冊 Invite Code、SMS Verification 或 OAuth，也不預留上述模組。保留單關有效期限、嘗試次數及一次性憑證。Canvas 與 Email 不能保證真人或防止大量請求、郵件濫用；公開營運前須評估剩餘風險及郵件供應商成本。

## 7. Family Finance（長期構想，不在本次實作）
與現有 Family Bank 虛擬帳本分離。V1 手動銀行/證券/貸款餘額；V2 CSV 匯入；V3 經合法合作的 Open Banking 唯讀同步；金融交易不在目前範圍。永不收集網銀密碼或 OTP；由銀行官方授權，最小權限、可撤銷、加密、稽核、MFA、私人預設。不得因同家庭自動分享金融資料。台灣銀行合作資格、法規、資安認證及成本須另行查證。未授權前不串接真實帳戶。

## 8. 建議資料模型及 API 增量（非最終介面）
- users: email、email_verified_at；email_verifications；registration_challenges；registration_grants；ai_entitlements；ai_usage/reservations；budget_windows；system_feature_flags。憑證雜湊、有效期、消耗狀態、唯一鍵、必要索引；Alembic 非破壞性 migration。
- POST /api/auth/challenges、POST /api/auth/challenges/{id}/verify、POST /api/auth/register（驗證已啟用模組的憑證）、POST /api/auth/email/verify、POST /api/auth/email/resend；POST /api/families/{fid}/notes/ai-parse（驗證 membership、模組與 AI 權限）。AI parse API 僅預留規格，不在本階段開放。管理端 API 須有獨立系統管理權限，不等同家庭 admin。
- 401 未登入、403 無權限、422 格式/字數錯誤、429 限流/額度耗盡；外部服務故障回可理解錯誤並允許手動操作。具體錯誤碼及 schema 待實作設計。

## 9. 驗收與實作順序
1. UI / 字數：手機與桌面、中文 IME、混合字元、emoji、貼上、API 超限、舊資料、私人/共享權限及週期回歸測試。
2. 註冊：正常通關、錯誤操作、偽造分數、過期、重放、並行消耗、直接呼叫註冊 API、Email 重送、兩個安全模組獨立啟停、六款遊戲獨立啟停、隨機抽選、空清單與未知 ID、無障礙替代及手機實測。
3. AI（現階段僅安全架構 mock 測試；智慧便利貼功能驗收延後）：先 mock provider；schema、日期/週期、超限、跨家庭、prompt injection、預算並行競爭、重試/逾時、緊急停用、手動降級；正式導入 LLM 後才進行小額封閉測試。不得以真實大量付費請求做壓力測試。
4. Family Location：依第 11 節驗收，不依賴 LLM。
5. Family Finance：獨立需求及合規評估，不列入近期開發。

## 10. 待決策
最終配色、字元計數細節、遊戲難度及替代驗證、Email 供應商及既有帳號相容策略、AI 模型與費率、每日/月預算及家庭付費額度。未經核准不得自動啟用付費 API 或修改現有部署。


## 11. Family Location（新增模組，網頁版 V1）
### 11.1 功能與介面
- Family Home 新增獨立 Family Location 卡片；沿用既有家庭 membership 與 RWD。地圖顯示已同意共享的成員名稱、最後回報位置、定位精度（公尺）及更新時間。不得將最後位置標示為即時位置。
- 預設不共享；成員主動開啟並授予瀏覽器定位權限，可選擇共享家庭，隨時停止或撤銷。家庭管理員不得代為開啟。多家庭成員不得因加入其他家庭而自動共享。兒童使用須另行確認監護及隱私要求。
- 顯示定位中、權限拒絕、定位失敗、停止共享及資料過期狀態；建議超過 5 分鐘未回報顯示過期（待確認）。停止共享後立即禁止其他成員查詢，清除該共享範圍的位置資料。

### 11.2 前端定位及更新
- HTML5 Geolocation API，優先 watchPosition；搭配計時器定期取得新位置或回報狀態。建議移動超過 50 公尺或距上次成功回報 60 秒時更新；參數可調整。避免重複並行定位及上傳，失敗採有限退避重試。
- 不將快取座標當作新定位：保存實際定位時間與伺服器接收時間；心跳不得刷新座標的取得時間。網頁恢復前景時重新取得位置。停止共享、登出或切換家庭時清除 watch 及 timer。
- 正式部署須 HTTPS；localhost 開發例外，現有內網 HTTP 不保證可用。手機鎖屏、切換 App、背景分頁及關閉瀏覽器均可能停止或降頻；PWA 不保證背景定位。V1 不承諾全天候追蹤或緊急救援。
- 地圖建議 Leaflet + 合適的 OpenStreetMap 圖磚供應商；保留 attribution，商用前確認服務條款、流量及隱私。GPS API 本身不需 AI Token；圖磚、反向地理編碼、主機及網路可能有費用。V1 不要求地址反查。

### 11.3 Backend 與資料
- 建議 family_location_shares（family_id, user_id, enabled, updated_at）、family_member_locations（family_id, user_id, latitude, longitude, accuracy, captured_at, received_at），每家庭每成員唯一最新位置；不保存歷史軌跡。退出家庭、撤銷共享時刪除對應資料；備份保留期限待定。
- 建議 PUT /api/families/{fid}/location/sharing、PUT /api/families/{fid}/location/me、GET /api/families/{fid}/locations。所有操作驗證 session、membership、本人身分與共享狀態；讀取只回傳同家庭已授權成員。不得由 client 指定其他人的身分。驗證經緯度範圍、精度、時間及請求大小；拒絕較舊回報覆蓋新位置。撤銷與更新需避免競爭條件。
- HTTPS 傳輸、最小權限、避免位置出現在 log、第三方 AI 或分析服務；限制回報與查詢頻率。地圖查詢可定時 polling（建議 30–60 秒，待確認）。不宣稱可防止 GPS 偽造。
- 每人每分鐘一次上傳：100 人約 144,000 次/日、平均 1.67 requests/s；1000 人約 16.67 requests/s。未計入地圖查詢及尖峰；需實測，非效能保證。

### 11.4 驗收及後續
- 測試 HTTPS、授權/拒絕/撤銷、停止共享、跨家庭隔離、退出家庭、偽造他人 ID、過期及亂序回報、網路中斷、前景恢復、手機實機與桌面。驗證沒有背景定位時正確顯示最後位置與時間。
- V2 候選：Capacitor 包裝 React，搭配 Android/iOS 原生背景定位與權限；抵達/離開通知、地理圍欄、電量、SOS、歷史軌跡均另行評估，非 V1 驗收項目。歷史紀錄需另行同意與保存政策。

## 12. Family Hub Private / VVIP（商業構想，非近期實作）
- 建議產品線：Free 共用部署；Premium 建議 NT$99/月（AI 等進階功能）；VVIP 建議 NT$5,000/月/家庭，專屬 VPS、獨立 PostgreSQL、獨立 secrets、備份、網域及優先支援。VPS 非獨立實體伺服器；DB 可與應用程式位於同一 VPS，但不與其他客戶共用。價格與服務承諾待驗證。
- 沿用 Docker Compose 與共用 codebase，透過設定、feature flags、模組提供差異化；避免每戶永久獨立 Git branch。未來建立自動部署、更新、監控、備份及還原流程；客戶間隔離，維運存取須授權及稽核。獨立部署不代表營運者無法存取資料。
- 月費涵蓋標準維運及約定的小幅調整；通用需求優先評估，專屬新功能與大型整合另行報價。開發工時、SLA、備份保留、資料匯出與終止服務政策須先約定；不承諾無限客製化。
- 概算每戶基礎設施 NT$800–1,100/月，扣除後 NT$3,900–4,200，未扣人力、稅金、金流等；20 戶月營收 NT$100,000，非市場預測。先驗證 3–5 戶付費意願；實際雲端價格未查證。
- 定位為私人家庭資訊管理平台，而非銀行、代客理財或金融交易服務。未來 Family Finance、Property、Documents、Education、Assistant、Custom Module 均可獨立評估；真實銀行串接仍依第 7 節排除。敏感資料模組須另做安全及法規評估。

## 13. Draft 0.5 開發順序與待決策
1. UI / RWD；2. Notes 字數限制；3. Canvas Game + Email Verification；4. AI 安全架構（不串接 LLM）；5. Family Location 網頁版；6. AI 快速新增（延後，待正式導入 LLM 後另行核准；現階段僅預留介面）。
- VVIP 商業方案、原生 App、Family Finance 及其他未來模組不列入近期實作；帳號管理維持排除。註冊安全仍保留。
- 新增待決策：定位更新/過期頻率、共享介面、地圖供應商、HTTPS 部署、資料備份期限、VVIP 定價及客製化服務範圍。以上新增技術參數及 API 為建議設計，尚未實測或核准實作。
- 本文件只更新規格討論稿；不修改原始 SPEC.md、程式碼或現有部署，不自動啟用付費服務。

## 14. 實作 Roadmap

| Phase | 工作 | 狀態 |
|---|---|---|
| 1 | UI / UX 與 RWD | 實作 |
| 2 | Notes 文字限制 | 實作 |
| 3 | 六款 Canvas Game + Email Verification | 實作 |
| 4 | AI 安全基礎、Provider Interface、Mock | 預留，不串接 LLM |
| 5 | Family Location 網頁版 | 實作 |
| 6 | LLM 智慧便利貼 | 延後 |

每階段完成後執行回歸測試，保留既有資料及 Docker Compose 架構。
