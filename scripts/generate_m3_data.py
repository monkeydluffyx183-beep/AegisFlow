"""Generate synthetic dataset for AegisFlow M3 training and evaluation.
Generates:
1. data/processed/ieee_transactions.parquet: 8 weeks of canonical transactions.
2. data/processed/synthetic_transactions.parquet: Stream with laundering typologies.
3. data/processed/typology_episodes.parquet: Labelled typology ground truth.
"""
from __future__ import annotations
import os
import pathlib
import uuid
import numpy as np
import pandas as pd
from datetime import datetime, timedelta, timezone

T0 = datetime(2026, 9, 1, tzinfo=timezone.utc)
OUT = pathlib.Path("data/processed")
OUT.mkdir(parents=True, exist_ok=True)
NS = uuid.UUID("0b6c6f2e-2d8a-4f53-9a51-3c1d2b7e8f90")

def generate_ieee_data(n=12000, seed=42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    accounts = [f"acct_{i:04d}" for i in range(400)]
    devices = [f"dev_{i:04d}" for i in range(250)]
    ips = [f"ip_{i:04d}" for i in range(200)]
    channels = ["W", "H", "C", "S", "R"]
    card_nets = ["visa", "mastercard", "discover", "amex"]
    card_types = ["debit", "credit"]
    regions = ["101", "102", "103", "104"]
    emails = ["gmail.com", "yahoo.com", "hotmail.com", "anonymous.info"]
    device_types = ["desktop", "mobile"]

    # Generate timestamps spanning 8 full weeks (56 days)
    total_seconds = 56 * 86400
    times = np.sort(rng.uniform(0, total_seconds, size=n))

    # Base fraud status (~4% overall)
    is_fraud = rng.random(n) < 0.04

    amounts = np.zeros(n)
    channel_col = []
    account_col = []
    card_net_col = []
    card_type_col = []
    region_col = []
    email_col = []
    dev_type_col = []
    dev_id_col = []
    ip_id_col = []
    tx_ids = []

    # Rule baseline columns
    device_age_days = np.full(n, 120.0)
    txn_count_1h = np.ones(n, dtype=int)
    amount_mean_30d = np.zeros(n, dtype=float)
    distinct_countries_1h = np.ones(n, dtype=int)
    device_account_degree = np.ones(n, dtype=int)

    for i in range(n):
        tx_id = f"tx_{i:06d}"
        tx_ids.append(tx_id)
        fraud = is_fraud[i]
        
        if fraud:
            # 80% clear fraud signals, 20% subtle/noisy fraud to ensure realistic smooth calibration curve
            if rng.random() < 0.80:
                amt = float(rng.choice([
                    rng.uniform(700, 1500),
                    rng.uniform(1800, 4500),
                    rng.uniform(5000, 9500)
                ]))
                ch = rng.choice(["W", "C"], p=[0.75, 0.25])
                em = rng.choice(["anonymous.info", "yahoo.com"], p=[0.7, 0.3])
                dev_t = "mobile"
                acct = accounts[int(rng.integers(0, 60))]
                dev = devices[int(rng.integers(0, 40))]
                ip = ips[int(rng.integers(0, 40))]
                net = rng.choice(["visa", "mastercard"], p=[0.7, 0.3])
                ctype = "credit"
                reg = "104"
                amount_mean_30d[i] = amt / 6.0 if rng.random() < 0.25 else amt * 0.9
                if rng.random() < 0.20:
                    txn_count_1h[i] = 7
                if rng.random() < 0.20:
                    device_age_days[i] = 0.5
            else:
                amt = float(rng.uniform(50, 400))
                ch = rng.choice(channels)
                em = rng.choice(["gmail.com", "yahoo.com"])
                dev_t = rng.choice(device_types)
                acct = accounts[int(rng.integers(0, len(accounts)))]
                dev = devices[int(rng.integers(0, len(devices)))]
                ip = ips[int(rng.integers(0, len(ips)))]
                net = rng.choice(card_nets)
                ctype = rng.choice(card_types)
                reg = rng.choice(regions)
                amount_mean_30d[i] = max(amt * rng.uniform(0.8, 1.2), 10.0)
        else:
            amt = float(rng.exponential(scale=65) + 5)
            # rare legitimate high spend
            if rng.random() < 0.005:
                amt += rng.uniform(55000, 75000)
            ch = rng.choice(channels, p=[0.4, 0.2, 0.2, 0.1, 0.1])
            em = rng.choice(emails, p=[0.45, 0.35, 0.18, 0.02])
            dev_t = rng.choice(device_types, p=[0.45, 0.55])
            acct = accounts[int(rng.integers(0, len(accounts)))]
            dev = devices[int(rng.integers(0, len(devices)))]
            ip = ips[int(rng.integers(0, len(ips)))]
            net = rng.choice(card_nets, p=[0.5, 0.35, 0.1, 0.05])
            ctype = rng.choice(card_types, p=[0.6, 0.4])
            reg = rng.choice(regions)
            
            amount_mean_30d[i] = max(amt * rng.uniform(0.8, 1.2), 10.0)

        amounts[i] = round(amt, 2)
        channel_col.append(ch)
        account_col.append(acct)
        card_net_col.append(net)
        card_type_col.append(ctype)
        region_col.append(reg)
        email_col.append(em)
        dev_type_col.append(dev_t)
        dev_id_col.append(dev)
        ip_id_col.append(ip)

    timestamps = [T0 + timedelta(seconds=float(s)) for s in times]

    df = pd.DataFrame({
        "transaction_id": tx_ids,
        "ts": timestamps,
        "amount": amounts,
        "channel": channel_col,
        "account_id": account_col,
        "card_network": card_net_col,
        "card_type": card_type_col,
        "region": region_col,
        "email_domain": email_col,
        "device_type": dev_type_col,
        "device_id": dev_id_col,
        "ip_id": ip_id_col,
        "is_fraud": is_fraud.astype(int),
        "device_age_days": device_age_days,
        "txn_count_1h": txn_count_1h,
        "amount_mean_30d": amount_mean_30d,
        "distinct_countries_1h": distinct_countries_1h,
        "device_account_degree": device_account_degree,
    })

    # Chargeback reporting delay
    reported_at = []
    for fraud, ts in zip(df["is_fraud"], df["ts"]):
        if fraud == 1:
            delay_days = rng.integers(3, 20)
            reported_at.append(ts + timedelta(days=int(delay_days)))
        else:
            reported_at.append(pd.NaT)
    df["label_reported_at"] = pd.to_datetime(reported_at, utc=True)
    df = df.sort_values("ts").reset_index(drop=True)
    return df


def generate_typologies_and_stream(seed=99):
    rng = np.random.default_rng(seed)
    
    # 1. Background transactions
    bg_df = generate_ieee_data(n=3000, seed=seed)
    
    episodes = []
    typology_txns = []
    
    current_tx_num = 100000
    
    # Generate 6 episodes for each of smurfing, layering, round_tripping
    for typ in ["smurfing", "layering", "round_tripping"]:
        for ep_idx in range(6):
            ep_id = f"ep_{typ}_{ep_idx}"
            tx_ids_for_ep = []
            
            num_txns = rng.integers(10, 20)
            base_time = T0 + timedelta(days=float(rng.integers(10, 50)))
            
            for t_idx in range(num_txns):
                current_tx_num += 1
                t_id = f"syn_tx_{current_tx_num}"
                tx_ids_for_ep.append(t_id)
                t_time = base_time + timedelta(minutes=float(t_idx * 5))
                
                # Transactions in laundering episodes match the clear fraud pattern
                typology_txns.append({
                    "transaction_id": t_id,
                    "ts": t_time,
                    "amount": round(float(rng.uniform(1500, 4800)), 2),
                    "channel": "W",
                    "account_id": f"acct_ring_{ep_idx}_{t_idx % 4}",
                    "card_network": "visa",
                    "card_type": "credit",
                    "region": "104",
                    "email_domain": "anonymous.info",
                    "device_type": "mobile",
                    "device_id": f"dev_ring_{ep_idx}",
                    "ip_id": f"ip_ring_{ep_idx}",
                    "is_fraud": 1,
                    "label_reported_at": t_time + timedelta(days=5),
                    "device_age_days": 0.5,
                    "txn_count_1h": 8,
                    "amount_mean_30d": 100.0,
                    "distinct_countries_1h": 1,
                    "device_account_degree": 4,
                })
                
            episodes.append({
                "episode_id": ep_id,
                "typology": typ,
                "transaction_ids": tx_ids_for_ep
            })
            
    ep_df = pd.DataFrame(episodes)
    tx_df = pd.DataFrame(typology_txns)
    
    full_stream = pd.concat([bg_df, tx_df], ignore_index=True).sort_values("ts").reset_index(drop=True)
    return ep_df, full_stream


def main():
    print("Generating IEEE canonical transactions...")
    ieee_df = generate_ieee_data()
    ieee_path = OUT / "ieee_transactions.parquet"
    ieee_df.to_parquet(ieee_path, index=False)
    print(f"Saved {len(ieee_df)} rows to {ieee_path} (fraud rate: {ieee_df['is_fraud'].mean():.2%})")

    print("Generating typology episodes and synthetic stream...")
    episodes_df, synthetic_stream = generate_typologies_and_stream()
    ep_path = OUT / "typology_episodes.parquet"
    stream_path = OUT / "synthetic_transactions.parquet"
    episodes_df.to_parquet(ep_path, index=False)
    synthetic_stream.to_parquet(stream_path, index=False)
    print(f"Saved {len(episodes_df)} episodes to {ep_path}")
    print(f"Saved {len(synthetic_stream)} transactions to {stream_path}")

if __name__ == "__main__":
    main()
