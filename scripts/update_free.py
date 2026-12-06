#!/usr/bin/env python3
"""免費公開資料源增量更新腳本（FinMind 期貨日K + Yahoo Finance 台股/指數，.csv.gz 壓縮儲存）。"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
import pandas as pd

TW_TZ = timezone(timedelta(hours=8))
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT_DIR, "data", "free")
os.makedirs(DATA_DIR, exist_ok=True)
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) tw-kline-data"}


def http_get_json(url, timeout=30, retries=3):
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            last_err = e
            time.sleep(1.5 * (attempt + 1))
    raise last_err


def merge_and_save_gz(new_df, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        old_df = pd.read_csv(path)
        merged = pd.concat([old_df, new_df], ignore_index=True)
        merged = merged.drop_duplicates(subset=["datetime"], keep="last").sort_values("datetime").reset_index(drop=True)
    else:
        merged = new_df.drop_duplicates(subset=["datetime"], keep="last").sort_values("datetime").reset_index(drop=True)
    merged.to_csv(path, index=False, compression="gzip")
    return merged


def parse_yahoo_chart(data):
    results = data.get("chart", {}).get("result")
    if not results:
        return pd.DataFrame()
    res = results[0]
    ts = res.get("timestamp") or []
    quote_list = res.get("indicators", {}).get("quote") or []
    if not ts or not quote_list:
        return pd.DataFrame()
    q = quote_list[0]
    df = pd.DataFrame({
        "ts": ts, "open": q.get("open"), "high": q.get("high"),
        "low": q.get("low"), "close": q.get("close"), "volume": q.get("volume"),
    }).dropna(subset=["open", "high", "low", "close"])
    if df.empty:
        return pd.DataFrame()
    dt = pd.to_datetime(df["ts"], unit="s", utc=True).dt.tz_convert("Asia/Taipei")
    df["datetime"] = dt.dt.strftime("%Y-%m-%d %H:%M:%S")
    df["volume"] = df["volume"].fillna(0)
    return df[["datetime", "open", "high", "low", "close", "volume"]].drop_duplicates(subset=["datetime"]).sort_values("datetime").reset_index(drop=True)


def fetch_yahoo(symbol, interval, rng=None):
    enc = urllib.parse.quote(symbol)
    params = {"interval": interval, "includePrePost": "false", "range": rng}
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}?{urllib.parse.urlencode(params)}"
    return parse_yahoo_chart(http_get_json(url))


def update_yahoo(symbol, folder):
    print(f"\n=== Yahoo {folder} ({symbol}) ===", flush=True)
    out_dir = os.path.join(DATA_DIR, folder)
    for interval, rng in [("1m", "7d"), ("2m", "15d"), ("5m", "30d"), ("15m", "30d"), ("30m", "30d"), ("60m", "60d"), ("1d", "3mo")]:
        try:
            df = fetch_yahoo(symbol, interval, rng=rng)
            if df.empty:
                continue
            if interval == "1d":
                df["datetime"] = df["datetime"].str.slice(0, 10)
            merged = merge_and_save_gz(df, os.path.join(out_dir, f"{folder}_{interval}.csv.gz"))
            print(f"  {interval}: {len(merged)} bars -> {merged['datetime'].iloc[-1]}", flush=True)
            if interval == "1m":
                tmp = merged.copy()
                tmp["dt"] = pd.to_datetime(tmp["datetime"])
                agg = tmp.set_index("dt").resample("3min", origin="start_day", label="left", closed="left").agg({
                    "open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"
                }).dropna(subset=["open", "close"]).reset_index()
                agg["datetime"] = agg["dt"].dt.strftime("%Y-%m-%d %H:%M:%S")
                m3 = merge_and_save_gz(agg[["datetime", "open", "high", "low", "close", "volume"]], os.path.join(out_dir, f"{folder}_3m.csv.gz"))
                print(f"  3m: {len(m3)} bars -> {m3['datetime'].iloc[-1]}", flush=True)
        except Exception as e:
            print(f"  [warn] {folder} {interval}: {e}", flush=True)
        time.sleep(0.3)


def update_finmind(futures_id, folder, days=60):
    print(f"\n=== FinMind {futures_id} ===", flush=True)
    now = datetime.now(TW_TZ)
    start_str = (now - timedelta(days=days)).strftime("%Y-%m-%d")
    end_str = now.strftime("%Y-%m-%d")
    params = urllib.parse.urlencode({
        "dataset": "TaiwanFuturesDaily", "data_id": futures_id,
        "start_date": start_str, "end_date": end_str,
    })
    try:
        data = http_get_json(f"https://api.finmindtrade.com/api/v4/data?{params}", timeout=30)
        rows = data.get("data") or []
        if not rows:
            print(f"  no rows for {futures_id}", flush=True)
            return
        raw = pd.DataFrame(rows)
        df = raw[~raw["contract_date"].astype(str).str.contains("/", na=False)].copy()
        df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0)
        df = df[df["volume"] > 0]
        out_dir = os.path.join(DATA_DIR, folder)
        for sess, tag in [("position", "day"), ("after_market", "night")]:
            sub = df[df["trading_session"] == sess].copy()
            if sub.empty:
                continue
            sub = sub.sort_values(["date", "volume"], ascending=[True, False])
            front = sub.drop_duplicates(subset=["date"], keep="first").sort_values("date")
            out = pd.DataFrame({
                "datetime": front["date"], "contract": front["contract_date"],
                "open": front["open"], "high": front["max"], "low": front["min"],
                "close": front["close"], "volume": front["volume"], "open_interest": front["open_interest"],
            }).reset_index(drop=True)
            merged = merge_and_save_gz(out, os.path.join(out_dir, f"{futures_id}_{tag}_1d.csv.gz"))
            print(f"  {futures_id}_{tag}_1d: {len(merged)} bars -> {merged['datetime'].iloc[-1]}", flush=True)
    except Exception as e:
        print(f"  [warn] FinMind {futures_id}: {e}", flush=True)


def main():
    for sym, folder in [("^TWII", "TWII"), ("0050.TW", "0050"), ("2330.TW", "2330")]:
        update_yahoo(sym, folder)
    for fid, folder in [("TX", "TX_FinMind"), ("MTX", "MTX_FinMind"), ("TMF", "TMF_FinMind")]:
        update_finmind(fid, folder, days=60)
        time.sleep(0.5)
    return 0


if __name__ == "__main__":
    sys.exit(main())
