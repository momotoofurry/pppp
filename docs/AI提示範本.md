# 給 AI 的提示範本（Claude、GPT、Gemini）

複製後把〔〕裡的換掉。所有範本都假設 AI 能讀到這個 repo：在 `~/model-leaf` 啟動的 Claude Code／Codex／Gemini CLI，或給它 GitHub 網址的網頁版。

## 寫提示的原則
1. **一次一件事**，說清楚「要做什麼、做到什麼程度算完成」。
2. **要它先查證**：建議和數字都要附上出處（檔案:行號、report 節次），沒查到的要說沒查到。
3. **限制寫明**：不改凍結的東西、不自己填論文數字、push 前先問。
4. **要它先給計畫再動手**，大的改動尤其如此。

## 1. 開始一個新的工作階段（每次換 AI 或換帳號的第一句）

```
請先讀 AGENTS.md，再讀 claude/memory/MEMORY.md 和它列出的每個檔案，最後讀 docs/接續工作指南.md 第 3 節。
讀完後用繁體中文告訴我：(1) 你理解的研究目標；(2) 目前做到哪裡；(3) 下一步有哪些。先不要改任何檔案。
```

**網頁版的 ChatGPT／Gemini**（不能直接讀本機檔案）：
```
這是我的碩論專案：https://github.com/momotoofurry/pppp
請先讀 AGENTS.md、claude/memory/MEMORY.md、docs/接續工作指南.md。之後的回答都要根據 repo 的內容，引用時附上檔案路徑或 report 節次；repo 裡查不到的，請明說是推測。
```
讀不到網址時，就上傳這三個檔案，加上和問題有關的檔案。

## 2. S7 錄完之後的分析

```
我錄完了 S7 的兩天：〔T00_d1_S〕和〔T00_d2_S〕，在 D:\selftest_data\T00\。
請照 docs/接續工作指南.md 第 3 節的順序跑：
(1) 凍結判定（selftest_quality、selftest_s7_prereg、selftest9_analysis --sets S7）；
(2) R16 取對數的確認；
(3) R19 60 Hz 閘門（不加 --dev）。
判準都已經寫死，只照判準報結果，不要調參數。每一項給我：數字、通過或不通過、結果檔的路徑。
最後把結果寫成 report 的新一節並 commit，但先不要 push。
```

## 3. 請另一家 AI 做審查（第二意見）

```
請審查〔src/c/rt_lda.c 的 range_update〕〔或：report 35.103〕。
要求：
- 每個問題都要指出檔案:行號，並說明在什麼輸入或時序下會出錯；
- 先確認 repo 裡是否已經處理過（AGENTS.md、report、測試），已處理的請標明「已處理，見 …」；
- 分成「真的錯誤」「可以改進」「只是風格」三類；
- 不要改檔案，只要報告。
```

拿到外部的建議（例如另一家 AI 的評論）時：
```
以下是別人對這個專案的建議。請逐條對照 repo 查證：已經做了的（附出處）、部分做了的、真的沒做的、前提不成立的。
真的沒做而且值得做的，排出優先順序並估工作量。先不要動手。
〔貼上建議〕
```

## 4. 動手改程式

```
目標：〔例如：把 35.103 的雙緩衝和 35.104 的 seqlock 做成下一版韌體〕。
完成的條件：〔例如：PC 的 check_* 全部逐位元相同；firmware/build_fw.sh 編得過；寫出 RAM／Flash 用量〕。
限制：板子上的 rtl_task_s7f 不燒；凍結的判準不改；CRLF 的檔案保留換行；每個階段 commit，不要 push。
請先給我計畫（要改哪些檔案、怎麼驗證），我同意後再做。
```

## 5. 寫論文

```
請幫我寫〔第 3 章方法的 3.x 節：…〕。
規則（claude/memory/thesis-writing-rules.md）：只引用 docs/ 裡已有的文獻，格式（作者，年份）；缺文獻寫【此處需補文獻】；
自我測試的數字寫【待填】；模擬數字只能用 report 裡有的，並標〔35.xx〕。
內容依據 report 的〔35.xx–35.yy〕。先給大綱，我確認後再寫全文。
```

## 6. Kinova 實機當天

```
今天要做 Kinova 實機，照 lab_kit/SOP_Kinova_R21.md。
請先陪我做第 1 節的上機前檢查（loop_jitter 300、單元測試、假硬體測試），每一項告訴我通過條件和實際結果。
實驗中請用 tools/local-monitor 即時監看 ~/kinova_k〔1〕，有 high 等級的警示就立刻告訴我。
你只能讀紀錄、不能送指令給手臂；安全由協助者和急停負責。
```

## 7. 結束一個工作階段

```
請整理這次做了什麼：改了哪些檔案、commit 的雜湊、還沒做完的事、需要我決定的事。
把新的決定或進度寫進 claude/memory/（照現有格式，並更新 MEMORY.md 的索引），然後 commit。
```

## 8. 論文文獻搜尋（2026-12 更新：雙速語意—神經共享自主架構）

適用於 Claude／GPT／Gemini（含 Deep Research）做文獻盤點、確認新穎性空白與補齊論文引用。

```
請針對我的碩論最新定案方向進行系統性文獻搜尋，產出一份結構化文獻整理（比照 docs/literature/文獻搜尋_2026-11-13.md 的嚴謹格式）。

【我的研究定案摘要】
- 目標族群：生醫／化學實驗室、無塵室或無接觸隔離作業區的健康操作員（戴手套防汙染不可碰搖桿螢幕、班次間頻繁穿脫、多品項層架取放；Discussion 再預留延伸至上肢失能輔具）。
- 系統架構（Walk-Up-and-Use Dual-Rate Semantic-Neuromotor Shared Autonomy）：
  1. 前端穿戴（快迴路 <50 ms）：4-ch 前臂 sEMG（STM32H753 片上 Centered Log-Euclidean 跨穿戴／跨姿勢自校準，靜態 RAM < 100 KB）＋ 1 顆前臂 IMU 相對歸零離合（防 Midas Touch，360° 連續指向；5 類直覺手勢：Pinch 離合 / Fist 夾 / HandOpen 放 / WristExt 否決退回 / Rest 煞停）。
  2. 高層語意（慢迴路 1–3 s）：LLM Structured JSON 輸出多物件與空架機率分布先驗（含雙瓶歧義均分）。
  3. 核心融合層（C2）：信心門控之對數先驗退火（高信心 sEMG 偏離時 200–400 ms 平滑覆寫錯誤 LLM 先驗，低信心跨穿戴雜訊不誤毀有效先驗；Mode 2 100 ms 即時中止覆寫；不確定性耦合預測滑入閘門與無感雙模式 0 碰撞控制）。
  4. 無標記感知與自動抓取：腕部 RGB-D 純深度聚類（免 AprilTag、免 GPU）＋ 3D PCA 主軸估計，依層板淨空與 Kinova Gen3 可達範圍自動切換直立側夾 / 桌面俯抓 / 遠架斜俯 / 架內斜俯夾（Robotiq 2F-85）並以 SO(3) SLERP 平滑轉腕。

【請分 5 大主題搜尋（優先 2023–2026 頂會／期刊：IEEE RA-L, T-RO, TNSRE, TBME, ICRA, IROS, RSS, JNER, CHI, Nature 系列）】
1. 新穎性威脅與跨穿戴／跨姿勢 sEMG 自校準：
   - 追蹤 Campbell et al. (2024) CIIL (doi:10.1186/s12984-024-01355-4) 之後的最新引用與續作。
   - 搜尋 <=4 通道、Riemannian / Log-Euclidean、MCU 邊緣部署（STM32 / Cortex-M）、跨穿戴（cross-donning / electrode shift）＋ 抬臂肢體姿勢效應（limb-position effect）之免重錄線上自校準。
2. LLM / 語意先驗 × 即時生理／肌電覆寫共享自主（核心賣點檢核）：
   - 搜尋「LLM / language-guided robot manipulation + shared autonomy + human override / conflict resolution / ambiguity / uncertainty-aware blending」。
   - 特別查明：是否已有論文將穿戴式 sEMG 作為 LLM 機械臂的毫秒級安全覆寫與控制權（agency）介面？
3. 少通道 sEMG ＋ 前臂 IMU 離合器控制多自由度機械臂：
   - 搜尋「sEMG + IMU」「relative clutching / Midas touch」「contactless / sterile / hands-free teleoperation」「Kinova / 7-DoF」。
   - 記錄手勢類別數、通道數消融（2/3/4/8 ch）、受試者人數、與主觀指標（NASA-TLX、SUS、Perceived Agency & Trust）。
4. 腕部 RGB-D 無標記輕量抓取姿態（直立＋躺姿＋層架受限空間）：
   - 搜尋免標記、免重型深度網路之點雲 PCA / OBB 抓取姿態選擇，特別關注層架夾層（shelf ceiling clearance）之 top-down vs pitched-pinch 策略。
5. 實機驗證基準與指標定義：
   - 整理各篇之驗證層級（必須明確標註「實機」「模擬」或「虛擬環境」）、任務成功率、碰撞數、覆寫延遲（override latency）、休息誤觸率（false activation/min）、軌跡頓挫（jerk）、以及健康受試者實驗規模與安全規範。

【嚴格輸出與誠實規則（務必遵守）】
- 每篇必附：完整作者、年份、期刊／會議、DOI 或連結、同儕審查與否、驗證層級（實機／模擬／虛擬環境）、與本碩論之差異與威脅程度（高／中／低）。
- 嚴格標記資料來源：「（全文）」「（摘要）」「【未確認】」；沒打開原文就明說，絕不捏造 DOI、作者或實驗數字。
- 最後請總結：(1) 我們這套架構目前最不可替代的 3 個研究空白（Gap）；(2) 論文實驗最該引用的 5–8 篇核心基準文獻與指標定義。
```
