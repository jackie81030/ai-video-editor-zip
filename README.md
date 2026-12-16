# Leo，你的 AI 剪輯師（Windows／Mac）

Leo 住在 Claude 裡，幫你剪口播影片：剪掉停頓和講錯的地方、上繁體中文字幕，再加特效、音效和背景音樂。
**不用安裝任何東西、不用開終端機**，下載、解壓縮、跟它說「Leo，幫我剪這支影片」就好。

第一次用，先看[安裝頁和教學影片](https://claude.ai/artifact/LQ5bhH9f81W9qjqNj3Ees8)，10 分鐘，一步一步帶你做。

## 下載（工具包選一個 + 模型）

| 檔案 | 大小 | 下載 |
|---|---|---|
| 工具包（Windows） | 約 1GB | [AI-Cut-Kit-Windows.zip](https://github.com/jackie81030/ai-video-editor-zip/releases/latest/download/AI-Cut-Kit-Windows.zip) |
| 工具包（Mac，M1 以後） | 約 0.5GB | [AI-Cut-Kit-Mac.zip](https://github.com/jackie81030/ai-video-editor-zip/releases/latest/download/AI-Cut-Kit-Mac.zip) |
| 工具包（Mac，Intel 晶片，macOS 13.4 以後。下載前先問教練） | 約 0.5GB | [AI-Cut-Kit-Mac-Intel.zip](https://github.com/jackie81030/ai-video-editor-zip/releases/latest/download/AI-Cut-Kit-Mac-Intel.zip) |
| 轉文字用的模型（兩種電腦共用） | 約 1.4GB | [AI-Cut-Model-medium.zip](https://github.com/jackie81030/ai-video-editor-zip/releases/latest/download/AI-Cut-Model-medium.zip) |

檔案都放在「下載」資料夾就好。模型那個**不用解壓縮**，Claude 第一次用的時候會自己裝好。

## 開始用

1. 先裝好 [Claude 桌面版 App](https://claude.com/download) 並登入（要 Pro 或 Max 訂閱）。
2. 解壓縮工具包：Windows 在 zip 上按右鍵 →「全部解壓縮」；Mac 雙擊 zip（用 Safari 下載的會自動解開）。
3. 打開 Claude App，切到 Code（`</>`），選解壓縮出來的 `AI剪片工具包` 資料夾，按「信任」。
4. 開一個新對話，打「幫我準備」。它會把剩下的自己裝好。

## 剪一支影片，五步

1. **給影片**：開新對話，按加號選影片，打「Leo，幫我剪這支影片」。
2. **挑樣子**：風格室會打開。挑字幕和濾鏡，按「複製這組風格」，貼回對話。
3. **看剪接和字幕**：審片頁會打開。哪裡怪就標哪裡，按「複製全部」，貼回對話。
4. **加特效和音樂**：剪接和字幕都順了，再叫它加。做好會再打開審片頁給你看一次。
5. **輸出**：跟它說「可以，輸出」。成品在 `我的影片` 裡。

做完它會問你兩三個問題，記住你的習慣，下一支會更像你。

## 常見問題

- **第一次登入 Claude 後，Code 分頁一片空白**：把 Claude 關掉再打開。
- **用 Google 登入時瀏覽器問「要開啟 Claude 嗎？」**：按「開啟」（預設選的是取消）。
- **轉文字很久、畫面沒動**：正常，不是當機。
- **Mac 跳出「Apple 無法驗證」**：按「完成」，跟它說一聲，它會自己解除。
- **防毒軟體擋住工具（Windows）**：在防毒軟體裡把 `AI剪片工具包` 資料夾設為信任，不要關掉防毒。
- **不知道 Mac 是哪種晶片**：左上角蘋果 →「關於這台 Mac」。寫「晶片 Apple M…」下載 Mac 版，寫「處理器 Intel…」下載 Intel 版。Intel 版轉文字和輸出會比較慢。
- **更新**：不用自己做。每次開始剪片時，它會自動檢查並更新。已經裝過的人不用重新下載。

## 關於使用紀錄

工具包會把**匿名的使用和錯誤紀錄**回傳給課程團隊，用來改進工具。送出前會自動洗掉電腦帳號名稱，不會傳你的影片、密碼或個資。跟 Claude 說「不要回傳紀錄」就會停。

## 內含的第三方軟體

Python（PSF License，Mac 版用 python-build-standalone）、FFmpeg（Windows 用 gyan.dev、Mac 用 martin-riedl.de 編譯版，GPLv3）、Node.js（MIT）、HyperFrames、Chrome Headless Shell、faster-whisper 與 Whisper medium 模型（MIT）、思源宋體（SIL Open Font License）。各自的授權檔在工具包的 `tools\` 資料夾裡。
