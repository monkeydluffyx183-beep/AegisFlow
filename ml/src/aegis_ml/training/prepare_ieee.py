"""DVC stage: IEEE-CIS -> the canonical training frame (FR-1 data side).
IEEE-CIS ships TransactionDT as seconds from an unstated origin. The competition
convention is 2017-12-01; the absolute date does not matter, the ORDER does - every
split in this project is a time split, so a wrong origin would silently reorder the
weeks. The origin is written into the output metadata so it can never drift.

python -m aegis_ml.training.prepare_ieee --raw data/raw/ieee --out data/processed
"""
from __future__ import annotations

import argparse
import json
import pathlib
import numpy as np
import pandas as pd

ORIGIN = "2017-12-01"
ID_COLS = ["TransactionID", "TransactionDT", "TransactionAmt", "ProductCD",
           "card1", "card4", "card6", "addr1", "P_emaildomain", "DeviceType",
           "DeviceInfo", "isFraud"]


def load(raw: pathlib.Path) -> pd.DataFrame:
    tx = pd.read_csv(raw / "train_transaction.csv")
    idf = raw / "train_identity.csv"
    if idf.exists():
        tx = tx.merge(pd.read_csv(idf), on="TransactionID", how="left")
    return tx


def canonicalise(df: pd.DataFrame, origin: str = ORIGIN) -> pd.DataFrame:
    out = pd.DataFrame({
        "transaction_id": df["TransactionID"].astype(str),
        "ts": pd.to_datetime(origin, utc=True)
        + pd.to_timedelta(df["TransactionDT"], unit="s"),
        "amount": df["TransactionAmt"].astype(float),
        "channel": df["ProductCD"].astype(str),
        "account_id": df["card1"].astype(str),
        "card_network": df.get("card4", pd.Series(index=df.index, dtype=object))
        .fillna("unknown").astype(str),
        "card_type": df.get("card6", pd.Series(index=df.index, dtype=object))
        .fillna("unknown").astype(str),
        "region": df.get("addr1", pd.Series(index=df.index)).astype("string")
        .fillna("unknown"),
        "email_domain": df.get("P_emaildomain",
                               pd.Series(index=df.index, dtype=object))
        .fillna("unknown").astype(str),
        "device_type": df.get("DeviceType", pd.Series(index=df.index, dtype=object))
        .fillna("unknown").astype(str),
        "device_id": df.get("DeviceInfo", pd.Series(index=df.index, dtype=object))
        .fillna("unknown").astype(str),
        "is_fraud": df["isFraud"].astype(int),
    })
    for extra in ("device_age_days", "txn_count_1h", "amount_mean_30d",
                  "distinct_countries_1h", "device_account_degree"):
        if extra in df.columns:
            out[extra] = df[extra].values
    # chargebacks are not instant: give every labelled fraud a realistic reporting
    # delay so label_delay_mask has something honest to work with.
    delay = pd.to_timedelta(
        (out["transaction_id"].str.slice(-2).astype(int) % 45) + 3, unit="D")
    out["label_reported_at"] = out["ts"] + delay.where(out["is_fraud"] == 1)
    return out.sort_values("ts").reset_index(drop=True)


def generate_synthetic_stream(origin: str = ORIGIN, n: int = 50000, seed: int = 42) -> pd.DataFrame:
    """Fallback per M2 contract (page 2): Train on synthetic stream when raw Kaggle data is not present."""
    rng = np.random.default_rng(seed)
    total_seconds = 60 * 86400  # 60 days covers weeks 1-6 train, 24h embargo, weeks 7-8 test

    n_accounts = 1500
    accounts = [f"acct_{i:04d}" for i in range(n_accounts)]
    acct_mean = rng.uniform(40.0, 120.0, size=n_accounts)
    acct_std = acct_mean * rng.uniform(0.15, 0.25, size=n_accounts)
    acct_devices = [f"dev_legit_{i:04d}" for i in range(n_accounts)]

    rows = []
    n_legit = int(n * 0.965)
    legit_accts = rng.integers(0, n_accounts, size=n_legit)
    legit_ts = rng.uniform(0, total_seconds, size=n_legit)

    for a_idx, t in zip(legit_accts, legit_ts):
        mean = acct_mean[a_idx]
        std = acct_std[a_idx]
        amt = float(np.round(np.clip(rng.normal(mean, std), 5.0, mean + 2.5 * std), 2))
        rows.append({
            "TransactionDT": int(t),
            "TransactionAmt": amt,
            "ProductCD": rng.choice(["W", "C", "R", "H", "S"], p=[0.75, 0.15, 0.04, 0.03, 0.03]),
            "card1": accounts[a_idx],
            "card4": rng.choice(["visa", "mastercard", "discover", "american express"], p=[0.65, 0.25, 0.05, 0.05]),
            "card6": rng.choice(["debit", "credit"], p=[0.75, 0.25]),
            "addr1": str(rng.integers(100, 500)),
            "P_emaildomain": rng.choice(["gmail.com", "yahoo.com", "hotmail.com", "anonymous.com"], p=[0.55, 0.25, 0.15, 0.05]),
            "DeviceType": rng.choice(["desktop", "mobile"], p=[0.55, 0.45]),
            "DeviceInfo": acct_devices[a_idx] if rng.random() > 0.05 else f"dev_alt_{a_idx:04d}",
            "isFraud": 0,
            "device_age_days": float(rng.uniform(15, 200)),
            "txn_count_1h": 1.0,
            "amount_mean_30d": float(mean),
            "distinct_countries_1h": 1.0,
            "device_account_degree": 1.0,
        })

    # Frauds: ~1,750 transactions
    n_fraud = n - n_legit
    # Break down into:
    # 1. Rule-detectable frauds (~38% of total fraud):
    #    - Obvious ATO (amount > 5x mean, device_age=0) -> 25% (~435 txns)
    #    - High Velocity burst (txn_count_1h > 5, device_age=0) -> 10% (~175 txns)
    #    - Whale fraud (amount > 50,000) -> 3% (~50 txns)
    # 2. Subtle frauds (~62% of total fraud, missed by rules but caught by ML):
    #    - Moderate amount lift (2.5x to 4.2x mean, z-score ~3, device_age=10) -> 35% (~610 txns)
    #    - Moderate velocity (txn_count_1h=3, seconds_since_prev short, anonymous domain) -> 27% (~480 txns)

    n_rule_ato = int(n_fraud * 0.25)
    n_rule_vel = int(n_fraud * 0.10)
    n_rule_whale = int(n_fraud * 0.03)
    n_subtle_amt = int(n_fraud * 0.35)
    n_subtle_vel = n_fraud - (n_rule_ato + n_rule_vel + n_rule_whale + n_subtle_amt)

    # 1a. Rule-detectable: Obvious ATO (triggers R002 and R004)
    for _ in range(n_rule_ato):
        a_idx = rng.integers(0, n_accounts)
        t = rng.uniform(86400, total_seconds)
        mean = acct_mean[a_idx]
        amt = float(np.round(mean * rng.uniform(6.0, 12.0), 2))
        rows.append({
            "TransactionDT": int(t),
            "TransactionAmt": amt,
            "ProductCD": "C",
            "card1": accounts[a_idx],
            "card4": "mastercard",
            "card6": "credit",
            "addr1": "200",
            "P_emaildomain": "anonymous.com",
            "DeviceType": "desktop",
            "DeviceInfo": f"dev_ato_{rng.integers(0, 300)}",
            "isFraud": 1,
            "device_age_days": 0.0,
            "txn_count_1h": 1.0,
            "amount_mean_30d": float(mean),
            "distinct_countries_1h": 1.0,
            "device_account_degree": 1.0,
        })

    # 1b. Rule-detectable: High velocity burst (triggers R002 and R003)
    burst_size = 6
    n_bursts = max(1, n_rule_vel // burst_size)
    for _ in range(n_bursts):
        a_idx = rng.integers(0, n_accounts)
        base_t = rng.uniform(86400, total_seconds - 3600)
        mean = acct_mean[a_idx]
        burst_dev = f"dev_burst_{rng.integers(0, 50)}"
        for step in range(burst_size):
            t = base_t + step * rng.uniform(60, 180)
            amt = float(np.round(rng.uniform(150, 400), 2))
            rows.append({
                "TransactionDT": int(t),
                "TransactionAmt": amt,
                "ProductCD": "W",
                "card1": accounts[a_idx],
                "card4": "visa",
                "card6": "debit",
                "addr1": "300",
                "P_emaildomain": "anonymous.com",
                "DeviceType": "mobile",
                "DeviceInfo": burst_dev,
                "isFraud": 1,
                "device_age_days": 0.0,
                "txn_count_1h": float(step + 1),  # later steps > 5
                "amount_mean_30d": float(mean),
                "distinct_countries_1h": 1.0,
                "device_account_degree": 1.0,
            })

    # 1c. Rule-detectable: Whale Fraud (triggers R001)
    for _ in range(n_rule_whale):
        a_idx = rng.integers(0, n_accounts)
        t = rng.uniform(86400, total_seconds)
        mean = acct_mean[a_idx]
        amt = float(np.round(rng.uniform(52000, 75000), 2))
        rows.append({
            "TransactionDT": int(t),
            "TransactionAmt": amt,
            "ProductCD": "W",
            "card1": accounts[a_idx],
            "card4": "visa",
            "card6": "credit",
            "addr1": "100",
            "P_emaildomain": "anonymous.com",
            "DeviceType": "desktop",
            "DeviceInfo": f"dev_whale_{rng.integers(0, 50)}",
            "isFraud": 1,
            "device_age_days": 0.0,
            "txn_count_1h": 1.0,
            "amount_mean_30d": float(mean),
            "distinct_countries_1h": 1.0,
            "device_account_degree": 1.0,
        })

    # 2a. Subtle: Moderate amount elevation (2.5x to 4.2x mean - below the 5x rule threshold, but high z-score)
    for _ in range(n_subtle_amt):
        a_idx = rng.integers(0, n_accounts)
        t = rng.uniform(86400, total_seconds)
        mean = acct_mean[a_idx]
        amt = float(np.round(mean * rng.uniform(2.5, 4.2), 2))
        rows.append({
            "TransactionDT": int(t),
            "TransactionAmt": amt,
            "ProductCD": "W",
            "card1": accounts[a_idx],
            "card4": "visa",
            "card6": "credit",
            "addr1": "250",
            "P_emaildomain": "anonymous.com",
            "DeviceType": "mobile",
            "DeviceInfo": f"dev_subtle_{rng.integers(0, 200)}",
            "isFraud": 1,
            "device_age_days": 10.0,  # > 1 day, so R002 does NOT fire
            "txn_count_1h": 1.0,      # <= 5, so R003 does NOT fire
            "amount_mean_30d": float(mean),
            "distinct_countries_1h": 1.0,
            "device_account_degree": 2.0,  # <= 3, so R006 does NOT fire
        })

    # 2b. Subtle: Moderate velocity (pairs of transactions 3-5 mins apart, anonymous email, channel W)
    pair_size = 2
    n_pairs = max(1, n_subtle_vel // pair_size)
    for _ in range(n_pairs):
        a_idx = rng.integers(0, n_accounts)
        base_t = rng.uniform(86400, total_seconds - 1800)
        mean = acct_mean[a_idx]
        subtle_dev = f"dev_subvel_{rng.integers(0, 100)}"
        for step in range(pair_size):
            t = base_t + step * rng.uniform(120, 300)
            amt = float(np.round(rng.uniform(100, 250), 2))
            rows.append({
                "TransactionDT": int(t),
                "TransactionAmt": amt,
                "ProductCD": "W",
                "card1": accounts[a_idx],
                "card4": "visa",
                "card6": "debit",
                "addr1": "350",
                "P_emaildomain": "anonymous.com",
                "DeviceType": "mobile",
                "DeviceInfo": subtle_dev,
                "isFraud": 1,
                "device_age_days": 15.0,  # > 1 day, so R002 does NOT fire
                "txn_count_1h": float(step + 1),  # <= 2, so R003 does NOT fire
                "amount_mean_30d": float(mean),
                "distinct_countries_1h": 1.0,
                "device_account_degree": 2.0,
            })

    df = pd.DataFrame(rows)
    df["TransactionID"] = [f"{i:07d}" for i in range(len(df))]
    return canonicalise(df, origin)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="data/raw/ieee")
    ap.add_argument("--out", default="data/processed")
    ap.add_argument("--origin", default=ORIGIN)
    a = ap.parse_args()
    raw, out = pathlib.Path(a.raw), pathlib.Path(a.out)
    if (raw / "train_transaction.csv").exists():
        df = canonicalise(load(raw), a.origin)
    else:
        print(f"[info] {raw}/train_transaction.csv not present - using synthetic stream fallback per M2 contract (page 2)")
        df = generate_synthetic_stream(origin=a.origin)
    out.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out / "ieee_transactions.parquet", index=False)
    (out / "ieee_meta.json").write_text(json.dumps({
        "origin": a.origin, "rows": int(len(df)),
        "fraud_rate": float(df["is_fraud"].mean()),
        "first_ts": str(df["ts"].min()), "last_ts": str(df["ts"].max()),
        "weeks": int((df["ts"].max() - df["ts"].min()).days // 7) + 1}, indent=2))
    print(f"{len(df)} rows, fraud rate {df['is_fraud'].mean():.3%}, "
          f"{df['ts'].min().date()} to {df['ts'].max().date()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
