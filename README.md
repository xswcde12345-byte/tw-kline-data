# 台股與台指期歷史 K 線雲端資料庫（`tw-kline-data`）

本儲存庫存放透過 **永豐金 Shioaji API** 與 **免費公開資料源（FinMind / Yahoo Finance）** 抓取的歷史 K 線，全數以 **`.csv.gz`（Gzip 壓縮 CSV）** 儲存，方便手機雲端、Colab 或任何 Python 環境免開電腦直接讀取回測。

- **自動更新排程**：GitHub Actions 於每個交易日**日盤收盤後（台北 14:15）**與**夜盤收盤後（台北 05:30）**自動增量更新。
- **資料狀態索引**：[data/manifest.json](data/manifest.json)（記錄每檔最新日期與總筆數）。

---

## 常用台指期 K 線直連網址（Python `pandas.read_csv` 免解壓直讀）

```python
import pandas as pd

# 大台指期純日盤 3 分 K（2020-03 至今）
url = "https://raw.githubusercontent.com/xswcde12345-byte/tw-kline-data/main/data/shioaji/TXFR1/TXFR1_day_3m.csv.gz"
df = pd.read_csv(url)
print(df.tail())
```

### 1. 永豐 Shioaji 分 K 與日 K（`data/shioaji/`）
- **大台指期近月連續（`TXFR1`）**：
  - 純日盤：`TXFR1_day_1m.csv.gz`、`TXFR1_day_3m.csv.gz`、`TXFR1_day_5m.csv.gz`、`TXFR1_day_15m.csv.gz`、`TXFR1_day_30m.csv.gz`、`TXFR1_day_60m.csv.gz`、`TXFR1_day_1d.csv.gz`
  - 全盤（含夜盤）：`TXFR1_1m.csv.gz`、`TXFR1_3m.csv.gz`、`TXFR1_5m.csv.gz`、`TXFR1_15m.csv.gz`、`TXFR1_30m.csv.gz`、`TXFR1_60m.csv.gz`
- **小台指期（`MXFR1`）**、**微台指期（`TMFR1`）**：與大台相同結構（純日盤＋全盤）。
- **加權指數（`TSE001`）**、**元大台灣50（`0050`）**、**台積電（`2330`）**：`1m / 3m / 5m / 15m / 30m / 60m / 1d`。

### 2. 長歷史日 K 與免費資料源（`data/free/`）
- **大台（`TX_FinMind`）**：`TX_day_1d.csv.gz`（2000 至今）、`TX_night_1d.csv.gz`
- **小台（`MTX_FinMind`）**：`MTX_day_1d.csv.gz`（2001 至今）、`MTX_night_1d.csv.gz`
- **微台（`TMF_FinMind`）**：`TMF_day_1d.csv.gz`（2024 至今）、`TMF_night_1d.csv.gz`
- **加權指數（`TWII`）**、`0050`、`2330`：日 K（1997 至今）與各分 K。

---

## 回測注意事項
- `shioaji` 的 `1m` 時間戳記為 **Bar END**，`3m`～`60m` 為 **Bar START**。
- `TXFR1` / `MXFR1` / `TMFR1` 連續合約於月結算日（第三週三）13:30 換月會有跳空價差。
- `0050` 有未還原 1 拆 4 斷層（`shioaji` `2025-06-18`、`free` `2014-01-02`）。
