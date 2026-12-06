#!/usr/bin/env python3
"""永豐金 Shioaji 歷史 K 線增量更新腳本（雲端 GitHub Actions / 本機皆可用）。
- 預設讀取環境變數 SHIOAJI_API_KEY 與 SHIOAJI_SECRET_KEY（不印出任何金鑰）。
- 增量模式（預設 --days 21）：只抓最近 N 天 1 分 K，與既有 data/shioaji/{name}/{name}_1m.csv.gz
  合併去重後，依台灣期貨（日盤 08:45、夜盤 15:00）與台股（09:00）規則重新合成
  3m / 5m / 15m / 30m / 60m / 1d，全數以 .csv.gz 壓縮格式儲存。
"""
import argparse
import os
import sys
import time
from datetime import datetime, timedelta, timezone
import pandas as pd
import shioaji as sj

TW_TZ = timezone(timedelta(hours=8))
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT_DIR, "data", "shioaji")
os.makedirs(DATA_DIR, exist_ok=True)


def get_contract(api, target_type, code):
    if target_type == "future":
        fut_group = getattr(api.Contracts.Futures, code[:3])
        c = fut_group[code] if hasattr(fut_group, "__getitem__") else getattr(fut_group, code)
        if c is None:
            raise ValueError(f"找不到期貨合約: {code}")
        return c
    if target_type == "index":
        for _ in range(10):
            try:
                if len(api.Contracts.Indexs.TSE) > 0:
                    break
            except Exception:
                pass
            time.sleep(0.5)
        for candidate in [code, code.replace("TSE", ""), "001", "IX0001"]:
            try:
                c = api.Contracts.Indexs.TSE[candidate]
                if c is not None:
                    return c
            except Exception:
                pass
        for c in api.Contracts.Indexs.TSE:
            if getattr(c, "code", "") in ("001", "TSE001", "IX0001") or "加權" in getattr(c, "name", ""):
                return c
        raise ValueError(f"找不到指數合約: {code}")
    if target_type == "stock":
        c = api.Contracts.Stocks[code]
        if c is None:
            raise ValueError(f"找不到股票合約: {code}")
        return c
    raise ValueError(f"Unknown target_type: {target_type}")


def fetch_kbars_range(api, contract, start_date, end_date):
    s_str = start_date.strftime("%Y-%m-%d")
    e_str = end_date.strftime("%Y-%m-%d")
    print(f"  fetching {contract.code} {s_str} ~ {e_str} ...", flush=True)
    for attempt in range(3):
        try:
            kbars = api.kbars(contract=contract, start=s_str, end=e_str, timeout=60000)
            df = pd.DataFrame({**kbars})
            if df.empty:
                print("    -> 0 bars", flush=True)
                return pd.DataFrame()
            df["ts"] = pd.to_datetime(df["ts"])
            df = df.drop_duplicates(subset=["ts"]).sort_values("ts").reset_index(drop=True)
            out = pd.DataFrame({
                "datetime": df["ts"].dt.strftime("%Y-%m-%d %H:%M:%S"),
                "open": df["Open"],
                "high": df["High"],
                "low": df["Low"],
                "close": df["Close"],
                "volume": df["Volume"],
            })
            print(f"    -> {len(out)} bars ({out['datetime'].iloc[0]} ~ {out['datetime'].iloc[-1]})", flush=True)
            return out
        except Exception as e:
            print(f"    -> [warn attempt {attempt + 1}] {e}", flush=True)
            time.sleep(2 * (attempt + 1))
    return pd.DataFrame()


def detect_bar_end_timestamp(df_1m, is_future=True):
    dt = pd.to_datetime(df_1m["datetime"])
    hm = dt.dt.hour * 100 + dt.dt.minute
    if is_future:
        return int((hm == 846).sum()) > int((hm == 845).sum())
    return int((hm == 901).sum()) > int((hm == 900).sum())


def resample_session_bars(df_1m, rule, session_origin="08:45:00", is_end_ts=True):
    if df_1m.empty:
        return pd.DataFrame()
    tmp = df_1m.copy()
    tmp["dt"] = pd.to_datetime(tmp["datetime"])
    origin_ts = pd.Timestamp(f"2000-01-01 {session_origin}")
    tmp = tmp.set_index("dt")
    closed_side = "right" if is_end_ts else "left"
    agg = tmp.resample(rule, origin=origin_ts, closed=closed_side, label="left").agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum",
    }).dropna(subset=["open", "close"])
    agg = agg.reset_index()
    agg["datetime"] = agg["dt"].dt.strftime("%Y-%m-%d %H:%M:%S")
    return agg[["datetime", "open", "high", "low", "close", "volume"]]


def split_futures_sessions(df_1m, is_end_ts=True):
    dt = pd.to_datetime(df_1m["datetime"])
    hm = dt.dt.hour * 100 + dt.dt.minute
    is_day = ((hm >= 846) & (hm <= 1345)) if is_end_ts else ((hm >= 845) & (hm <= 1344))
    return df_1m[is_day].copy(), df_1m[~is_day].copy()


def save_gz(df, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    df.to_csv(path, index=False, compression="gzip")


def build_and_save_timeframes(df_1m, out_dir, name, is_future=True):
    os.makedirs(out_dir, exist_ok=True)
    is_end_ts = detect_bar_end_timestamp(df_1m, is_future=is_future)
    save_gz(df_1m, os.path.join(out_dir, f"{name}_1m.csv.gz"))

    rules = [("3m", "3min"), ("5m", "5min"), ("15m", "15min"), ("30m", "30min"), ("60m", "60min")]
    if is_future:
        df_day, df_night = split_futures_sessions(df_1m, is_end_ts=is_end_ts)
        if not df_day.empty:
            save_gz(df_day, os.path.join(out_dir, f"{name}_day_1m.csv.gz"))
        for tf, rule in rules:
            r_day = resample_session_bars(df_day, rule, "08:45:00", is_end_ts=is_end_ts)
            r_night = resample_session_bars(df_night, rule, "15:00:00", is_end_ts=is_end_ts)
            r_all = pd.concat([r_day, r_night], ignore_index=True).sort_values("datetime").reset_index(drop=True)
            if not r_all.empty:
                save_gz(r_all, os.path.join(out_dir, f"{name}_{tf}.csv.gz"))
            if not r_day.empty:
                save_gz(r_day, os.path.join(out_dir, f"{name}_day_{tf}.csv.gz"))
        if not df_day.empty:
            tmp = df_day.copy()
            tmp["date"] = tmp["datetime"].str.slice(0, 10)
            d1 = tmp.groupby("date", as_index=False).agg(
                open=("open", "first"), high=("high", "max"), low=("low", "min"),
                close=("close", "last"), volume=("volume", "sum"),
            ).rename(columns={"date": "datetime"})
            save_gz(d1, os.path.join(out_dir, f"{name}_day_1d.csv.gz"))
    else:
        for tf, rule in rules:
            r = resample_session_bars(df_1m, rule, "09:00:00", is_end_ts=is_end_ts)
            if not r.empty:
                save_gz(r, os.path.join(out_dir, f"{name}_{tf}.csv.gz"))
        tmp = df_1m.copy()
        tmp["date"] = tmp["datetime"].str.slice(0, 10)
        d1 = tmp.groupby("date", as_index=False).agg(
            open=("open", "first"), high=("high", "max"), low=("low", "min"),
            close=("close", "last"), volume=("volume", "sum"),
        ).rename(columns={"date": "datetime"})
        save_gz(d1, os.path.join(out_dir, f"{name}_1d.csv.gz"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=21, help="增量回補天數（預設 21 天）")
    args = parser.parse_args()

    api_key = os.environ.get("SHIOAJI_API_KEY", "").strip()
    secret_key = os.environ.get("SHIOAJI_SECRET_KEY", "").strip()
    if not (api_key and secret_key):
        print("ERROR: SHIOAJI_API_KEY / SHIOAJI_SECRET_KEY 未設定", flush=True)
        return 1

    now = datetime.now(TW_TZ)
    start_dt = now - timedelta(days=args.days)

    api = sj.Shioaji()
    print("Logging into Shioaji...", flush=True)
    api.login(api_key=api_key, secret_key=secret_key, subscribe_trade=False)
    print("Login success!", flush=True)

    targets = [
        ("future", "TXFR1", "TXFR1", True),
        ("future", "MXFR1", "MXFR1", True),
        ("future", "TMFR1", "TMFR1", True),
        ("index", "TSE001", "TSE001", False),
        ("stock", "0050", "0050", False),
        ("stock", "2330", "2330", False),
    ]

    ok_count = 0
    try:
        for ttype, code, name, is_fut in targets:
            print(f"\n=== Updating {name} ({code}) ===", flush=True)
            try:
                out_dir = os.path.join(DATA_DIR, name)
                p1m = os.path.join(out_dir, f"{name}_1m.csv.gz")
                old_df = pd.read_csv(p1m) if os.path.exists(p1m) else pd.DataFrame()
                contract = get_contract(api, ttype, code)
                new_df = fetch_kbars_range(api, contract, start_dt, now)
                if new_df.empty:
                    print(f"  no new bars for {name}, keep existing", flush=True)
                    continue
                if not old_df.empty:
                    merged = pd.concat([old_df, new_df], ignore_index=True)
                    merged = merged.drop_duplicates(subset=["datetime"], keep="last").sort_values("datetime").reset_index(drop=True)
                else:
                    merged = new_df
                if not old_df.empty and len(merged) == len(old_df) and merged["datetime"].iloc[-1] == old_df["datetime"].iloc[-1]:
                    print(f"  {name} already up to date ({merged['datetime'].iloc[-1]})", flush=True)
                    ok_count += 1
                    continue
                build_and_save_timeframes(merged, out_dir, name, is_future=is_fut)
                print(f"  saved {name}: {len(merged)} 1m bars -> {merged['datetime'].iloc[-1]}", flush=True)
                ok_count += 1
            except Exception as e:
                print(f"  [error] {name}: {e}", flush=True)
            time.sleep(0.8)
    finally:
        try:
            api.logout()
        except Exception:
            pass

    print(f"\nDone: {ok_count}/{len(targets)} symbols updated.", flush=True)
    return 0 if ok_count > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
