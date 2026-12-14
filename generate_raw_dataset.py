"""Deterministic synthetic credit card transaction generator.

Creates realistic banking transaction data (~25,000 rows) with:
- Realistic class imbalance (~1.8% fraud rate)
- Embedded fraud patterns (velocity bursts, midnight cross-day bursts,
  amount outliers, impossible geographic travel, high-risk midnight MCC)
- Explicit Data Quality & Key Test Cases:
  1. Exact duplicate transaction rows & sub-5s retry duplicates
  2. Missing / null merchant_category, device_id, and amount values
  3. Negative and zero transaction amounts (reversals / corrupt records)
  4. Inconsistent timestamp formats & whitespace/casing issues
  5. Midnight boundary bursts (23:55 -> 00:05 across day boundaries)
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path
import numpy as np
import pandas as pd


SEED = 42
BASE_DIR = Path(__file__).resolve().parent
RAW_DIR = BASE_DIR / "raw"



MERCHANT_CATEGORIES = [
    ("Groceries", 0.22, (180, 4500), False),
    ("Fuel & Transport", 0.14, (250, 5500), False),
    ("Dining & Food", 0.18, (150, 3800), False),
    ("Utilities & Bills", 0.10, (400, 12000), False),
    ("Apparel & Retail", 0.12, (600, 18000), False),
    ("Travel & Airlines", 0.06, (2500, 55000), False),
    ("Electronics", 0.08, (2000, 75000), True),
    ("Digital Goods & Gaming", 0.05, (300, 22000), True),
    ("Crypto & Wire Transfer", 0.03, (5000, 120000), True),
    ("Luxury Jewelry", 0.02, (8000, 150000), True),
]
COUNTRIES = ["IN", "IN", "IN", "IN", "IN", "US", "AE", "SG", "GB", "DE"]
CHANNELS = ["POS", "ONLINE_CNP", "CONTACTLESS", "ATM"]
CARD_NETWORKS = ["VISA", "MASTERCARD", "RUPAY"]
CARD_TIERS = ["CLASSIC", "GOLD", "PLATINUM", "SIGNATURE"]


def generate_cards(rng: np.random.Generator, n_cards: int = 1200) -> pd.DataFrame:
    """Generate cardholder master dimension."""
    card_ids = [f"CARD_{i:05d}" for i in range(1, n_cards + 1)]
    customer_ids = [f"CUST_{rng.integers(1000, 1950):04d}" for _ in range(n_cards)]
    tiers = rng.choice(CARD_TIERS, size=n_cards, p=[0.40, 0.30, 0.20, 0.10])
    limit_map = {
        "CLASSIC": (30000, 75000),
        "GOLD": (75000, 180000),
        "PLATINUM": (180000, 400000),
        "SIGNATURE": (400000, 900000),
    }
    credit_limits = [
        round(float(rng.integers(limit_map[t][0], limit_map[t][1]) // 1000 * 1000), 2)
        for t in tiers
    ]
    home_countries = rng.choice(["IN", "AE", "SG", "US"], size=n_cards, p=[0.88, 0.05, 0.04, 0.03])
    networks = rng.choice(CARD_NETWORKS, size=n_cards, p=[0.50, 0.35, 0.15])
    age_groups = rng.choice(["18-25", "26-35", "36-50", "51+"], size=n_cards, p=[0.18, 0.38, 0.30, 0.14])
    return pd.DataFrame(
        {
            "card_id": card_ids,
            "customer_id": customer_ids,
            "card_network": networks,
            "card_tier": tiers,
            "credit_limit_inr": credit_limits,
            "home_country": home_countries,
            "age_group": age_groups,
        }
    )


def generate_merchants(rng: np.random.Generator, n_merchants: int = 240) -> pd.DataFrame:
    """Generate merchant master dimension."""
    cat_names = [c[0] for c in MERCHANT_CATEGORIES]
    cat_probs = [c[1] for c in MERCHANT_CATEGORIES]
    high_risk_map = {c[0]: c[3] for c in MERCHANT_CATEGORIES}

    rows = []
    for i in range(1, n_merchants + 1):
        cat = str(rng.choice(cat_names, p=cat_probs))
        country = str(rng.choice(["IN", "US", "AE", "SG", "GB"], p=[0.78, 0.08, 0.06, 0.04, 0.04]))
        rows.append(
            {
                "merchant_id": f"MERCH_{i:04d}",
                "merchant_name": f"{cat.split()[0]}_Merchant_{i:03d}",
                "merchant_category": cat,
                "merchant_country": country,
                "is_high_risk_mcc": int(high_risk_map[cat]),
            }
        )
    return pd.DataFrame(rows)

def generate_transactions(
    rng: np.random.Generator, cards: pd.DataFrame, merchants: pd.DataFrame, n_legit: int = 24200
) -> pd.DataFrame:
    """Generate normal + fraudulent + dirty test-case transactions over Q3 2026."""
    start_dt = datetime(2026, 7, 1, 0, 0, 0)
    total_seconds = 92 * 86400  # Jul 1 - Sep 30, 2026

    cat_range = {c[0]: c[2] for c in MERCHANT_CATEGORIES}
    card_records = cards.to_dict("records")
    merch_records = merchants.to_dict("records")

    txns = []
    txn_counter = 1

    # 1. Legitimate baseline transactions
    # Hour weights: peak daytime 09:00-22:00, low overnight 00:00-05:00
    hour_probs = np.array(
        [
            0.008, 0.005, 0.004, 0.004, 0.006, 0.012,
            0.025, 0.040, 0.055, 0.068, 0.072, 0.075,
            0.078, 0.072, 0.068, 0.065, 0.068, 0.074,
            0.078, 0.074, 0.060, 0.042, 0.024, 0.013,
        ]
    )
    hour_probs = hour_probs / hour_probs.sum()    
    for _ in range(n_legit):
        card = card_records[int(rng.integers(0, len(card_records)))]
        merch = merch_records[int(rng.integers(0, len(merch_records)))]
        day_offset = int(rng.integers(0, 92))
        hour = int(rng.choice(24, p=hour_probs))
        minute = int(rng.integers(0, 60))
        second = int(rng.integers(0, 60))
        ts = start_dt + timedelta(days=day_offset, hours=hour, minutes=minute, seconds=second)

        lo, hi = cat_range[merch["merchant_category"]]
        # Log-normal-ish realistic skew within category bounds
        raw_amt = rng.lognormal(mean=np.log((lo + hi) / 6.0), sigma=0.55)
        amt = round(float(np.clip(raw_amt, lo, min(hi, card["credit_limit_inr"] * 0.35))), 2)

        channel = str(rng.choice(CHANNELS, p=[0.42, 0.33, 0.18, 0.07]))
        is_intl = int(merch["merchant_country"] != card["home_country"])
        if is_intl and rng.random() < 0.75:
            # Most legitimate transactions happen in home country
            home_merchs = [m for m in merch_records if m["merchant_country"] == card["home_country"]]
            if home_merchs:
                merch = home_merchs[int(rng.integers(0, len(home_merchs)))]
                is_intl = 0

        txns.append(
            {
                "transaction_id": f"TXN_{txn_counter:07d}",
                "card_id": card["card_id"],
                "customer_id": card["customer_id"],
                "merchant_id": merch["merchant_id"],
                "merchant_category": merch["merchant_category"],
                "merchant_country": merch["merchant_country"],
                "transaction_ts": ts.strftime("%Y-%m-%d %H:%M:%S"),
                "amount_inr": amt,
                "channel": channel,
                "device_id": f"DEV_{card['card_id'][-4:]}_{rng.integers(1, 3)}",
                "is_international": is_intl,
                "is_fraud_label": 0,
            }
        )
        txn_counter += 1

            # 2. Fraud Pattern A: Card-testing / Velocity Burst (including explicit midnight wrap-around bursts)
    velocity_cards = rng.choice(len(card_records), size=65, replace=False)
    for idx, c_idx in enumerate(velocity_cards):
        card = card_records[int(c_idx)]
        day_offset = int(rng.integers(1, 90))
        # First 15 bursts cross midnight (23:53 to 00:08) as key test cases!
        if idx < 15:
            base_ts = start_dt + timedelta(days=day_offset, hours=23, minutes=int(rng.integers(52, 58)), seconds=int(rng.integers(0, 60)))
        else:
            base_ts = start_dt + timedelta(days=day_offset, hours=int(rng.integers(0, 23)), minutes=int(rng.integers(0, 45)))

        burst_len = int(rng.integers(3, 6))
        for b in range(burst_len):
            ts = base_ts + timedelta(minutes=int(b * rng.integers(2, 4)), seconds=int(rng.integers(5, 50)))
            merch = merch_records[int(rng.integers(0, len(merch_records)))]
            amt = round(float(rng.uniform(1200, 14500)), 2)            
            txns.append(
                {
                    "transaction_id": f"TXN_{txn_counter:07d}",
                    "card_id": card["card_id"],
                    "customer_id": card["customer_id"],
                    "merchant_id": merch["merchant_id"],
                    "merchant_category": merch["merchant_category"],
                    "merchant_country": merch["merchant_country"],
                    "transaction_ts": ts.strftime("%Y-%m-%d %H:%M:%S"),
                    "amount_inr": amt,
                    "channel": "ONLINE_CNP",
                    "device_id": f"DEV_FRAUD_{rng.integers(100, 999)}",
                    "is_international": int(merch["merchant_country"] != card["home_country"]),
                    "is_fraud_label": 1,
                }
            )
            txn_counter += 1

    # 3. Fraud Pattern B: High-Amount Outlier + Midnight High-Risk MCC
    high_risk_merchs = [m for m in merch_records if m["is_high_risk_mcc"] == 1]
    outlier_cards = rng.choice(len(card_records), size=110, replace=False)
    for c_idx in outlier_cards:
        card = card_records[int(c_idx)]
        merch = high_risk_merchs[int(rng.integers(0, len(high_risk_merchs)))]
        day_offset = int(rng.integers(1, 91))
        hour = int(rng.integers(0, 5))  # 00:00 - 04:59
        ts = start_dt + timedelta(days=day_offset, hours=hour, minutes=int(rng.integers(0, 60)), seconds=int(rng.integers(0, 60)))
        amt = round(float(card["credit_limit_inr"] * rng.uniform(0.45, 0.92)), 2)

        txns.append(
            {
                "transaction_id": f"TXN_{txn_counter:07d}",
                "card_id": card["card_id"],
                "customer_id": card["customer_id"],
                "merchant_id": merch["merchant_id"],
                "merchant_category": merch["merchant_category"],
                "merchant_country": merch["merchant_country"],
                "transaction_ts": ts.strftime("%Y-%m-%d %H:%M:%S"),
                "amount_inr": amt,
                "channel": "ONLINE_CNP",
                "device_id": f"DEV_ANON_{rng.integers(100, 999)}",
                "is_international": int(merch["merchant_country"] != card["home_country"]),
                "is_fraud_label": 1,
            }
        )
        txn_counter += 1

    # 4. Fraud Pattern C: Impossible Geographic Travel (home country -> foreign country within 30 mins)
    foreign_merchs = [m for m in merch_records if m["merchant_country"] in ("US", "GB", "AE")]
    geo_cards = rng.choice(len(card_records), size=55, replace=False)
    for c_idx in geo_cards:
        card = card_records[int(c_idx)]
        home_merchs = [m for m in merch_records if m["merchant_country"] == card["home_country"]]
        if not home_merchs or not foreign_merchs:
            continue
        m1 = home_merchs[int(rng.integers(0, len(home_merchs)))]
        m2 = foreign_merchs[int(rng.integers(0, len(foreign_merchs)))]
        ts1 = start_dt + timedelta(days=int(rng.integers(2, 90)), hours=int(rng.integers(8, 20)), minutes=int(rng.integers(0, 60)))        
        ts2 = ts1 + timedelta(minutes=int(rng.integers(12, 55)))
        # Legitimate-looking anchor swipe at home
        txns.append(
            {
                "transaction_id": f"TXN_{txn_counter:07d}",
                "card_id": card["card_id"],
                "customer_id": card["customer_id"],
                "merchant_id": m1["merchant_id"],
                "merchant_category": m1["merchant_category"],
                "merchant_country": m1["merchant_country"],
                "transaction_ts": ts1.strftime("%Y-%m-%d %H:%M:%S"),
                "amount_inr": round(float(rng.uniform(350, 2200)), 2),
                "channel": "POS",
                "device_id": f"DEV_{card['card_id'][-4:]}_1",
                "is_international": 0,
                "is_fraud_label": 0,
            }
        )
        txn_counter += 1
        # Fraudulent overseas transaction minutes later
        txns.append(
            {
                "transaction_id": f"TXN_{txn_counter:07d}",
                "card_id": card["card_id"],
                "customer_id": card["customer_id"],
                "merchant_id": m2["merchant_id"],
                "merchant_category": m2["merchant_category"],
                "merchant_country": m2["merchant_country"],
                "transaction_ts": ts2.strftime("%Y-%m-%d %H:%M:%S"),
                "amount_inr": round(float(rng.uniform(18000, 68000)), 2),
                "channel": "ONLINE_CNP",
                "device_id": f"DEV_SPOOF_{rng.integers(100, 999)}",                
                "is_international": 1,
                "is_fraud_label": 1,
            }
        )
        txn_counter += 1

    # 5. Realistic False Positives (legitimate high spend / travel bursts to keep precision realistic)
    fp_cards = rng.choice(len(card_records), size=30, replace=False)
    for c_idx in fp_cards:
        card = card_records[int(c_idx)]
        home_merchs = [m for m in merch_records if m["merchant_country"] == card["home_country"]]
        pool = home_merchs if home_merchs else merch_records
        ts1 = start_dt + timedelta(days=int(rng.integers(5, 85)), hours=14, minutes=10)
        for b in range(3):
            merch = pool[int(rng.integers(0, len(pool)))]
            txns.append(
                {
                    "transaction_id": f"TXN_{txn_counter:07d}",
                    "card_id": card["card_id"],
                    "customer_id": card["customer_id"],
                    "merchant_id": merch["merchant_id"],
                    "merchant_category": merch["merchant_category"],
                    "merchant_country": merch["merchant_country"],
                    "transaction_ts": (ts1 + timedelta(minutes=b * 3)).strftime("%Y-%m-%d %H:%M:%S"),
                    "amount_inr": round(float(rng.uniform(400, 3200)), 2),
                    "channel": "POS",
                    "device_id": f"DEV_{card['card_id'][-4:]}_1",
                    "is_international": 0,
                    "is_fraud_label": 0,
                }            
                )
            txn_counter += 1

    df = pd.DataFrame(txns)

    # 6. Inject Dirty Data Test Cases for Data Quality Pipeline
    # 6a. Exact duplicate rows (45 rows)
    dup_sample = df.sample(n=45, random_state=SEED)
    df = pd.concat([df, dup_sample], ignore_index=True)

    # 6b. Near-duplicate retry rows (same card, merchant, amount within 3 seconds, different TXN id) - 20 rows
    retry_sample = df.iloc[:20].copy()
    retry_sample["transaction_id"] = [f"TXN_{txn_counter + i:07d}" for i in range(20)]
    retry_sample["transaction_ts"] = (
        pd.to_datetime(retry_sample["transaction_ts"]) + pd.to_timedelta(2, unit="s")
    ).dt.strftime("%Y-%m-%d %H:%M:%S")
    df = pd.concat([df, retry_sample], ignore_index=True)
    txn_counter += 20

    # 6c. Negative / zero amounts (18 rows)
    neg_idx = rng.choice(df.index, size=18, replace=False)
    df.loc[neg_idx[:12], "amount_inr"] = -df.loc[neg_idx[:12], "amount_inr"]
    df.loc[neg_idx[12:], "amount_inr"] = 0.0

    # 6d. Null merchant_category (25 rows) & null amount (10 rows) & null device_id (30 rows)
    null_cat_idx = rng.choice(df.index, size=25, replace=False)
    df.loc[null_cat_idx, "merchant_category"] = np.nan
    null_amt_idx = rng.choice(df.index, size=10, replace=False)
    df.loc[null_amt_idx, "amount_inr"] = np.nan
    null_dev_idx = rng.choice(df.index, size=30, replace=False)
    df.loc[null_dev_idx, "device_id"] = np.nan    
    # 6e. Alternate timestamp formats & whitespace/casing inconsistencies (40 rows)
    fmt_idx = rng.choice(df.index, size=40, replace=False)
    df.loc[fmt_idx[:25], "transaction_ts"] = pd.to_datetime(
        df.loc[fmt_idx[:25], "transaction_ts"]
    ).dt.strftime("%d/%m/%Y %H:%M:%S")
    df.loc[fmt_idx[25:], "channel"] = df.loc[fmt_idx[25:], "channel"].str.lower() + "  "

    # Shuffle raw feed
    df = df.sample(frac=1.0, random_state=SEED).reset_index(drop=True)
    return df


def main() -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)

    cards = generate_cards(rng)
    merchants = generate_merchants(rng)
    txns = generate_transactions(rng, cards, merchants)

    cards.to_csv(RAW_DIR / "cards_master.csv", index=False)
    merchants.to_csv(RAW_DIR / "merchants_master.csv", index=False)
    txns.to_csv(RAW_DIR / "credit_card_transactions_raw.csv", index=False)

    print(f"Generated cards_master.csv: {len(cards):,} rows")
    print(f"Generated merchants_master.csv: {len(merchants):,} rows")
    print(f"Generated credit_card_transactions_raw.csv: {len(txns):,} rows")
    print(f"Raw fraud labels count: {int(txns['is_fraud_label'].sum()):,} ({txns['is_fraud_label'].mean()*100:.2f}%)")


if __name__ == "__main__":
    main()
