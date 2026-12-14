"""Data cleaning, feature engineering, fraud rule scoring, and visualization pipeline.

Implements:
1. Data Quality remediation & audit logging (duplicates, retries, nulls, negatives, timestamps)
2. 4 interpretable industry fraud rules (including midnight-safe rolling velocity checks)
3. Model-free rule evaluation vs labelled fraud (Precision, Recall, F1, Confusion Matrix)
4. Star-schema CSV exports for Oracle SQL*Loader and Power BI
5. Publication-grade analytical figures
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import numpy as np
import pandas as pd

# Use writable temp dir for matplotlib cache in sandboxed environments
os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib_cache")
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import seaborn as sns


PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"
PROC_DIR = PROJECT_ROOT / "data" / "processed"
REPORTS_DIR = PROJECT_ROOT / "reports"
FIGURES_DIR = REPORTS_DIR / "figures"

HIGH_RISK_CATEGORIES = {
    "Electronics",
    "Digital Goods & Gaming",
    "Crypto & Wire Transfer",
    "Luxury Jewelry",
}

def parse_mixed_timestamps(series: pd.Series) -> tuple[pd.Series, int]:
    """Parse ISO (%Y-%m-%d %H:%M:%S) and DD/MM/YYYY formats safely."""
    iso_parsed = pd.to_datetime(series, format="%Y-%m-%d %H:%M:%S", errors="coerce")
    fallback_mask = iso_parsed.isna()
    reformatted_count = int(fallback_mask.sum())
    if reformatted_count > 0:
        iso_parsed.loc[fallback_mask] = pd.to_datetime(
            series.loc[fallback_mask], format="%d/%m/%Y %H:%M:%S", errors="coerce"
        )
    return iso_parsed, reformatted_count


def clean_transactions(
    raw_txns: pd.DataFrame, cards: pd.DataFrame, merchants: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Clean raw transaction feed and return (cleaned_df, dq_audit_df)."""
    audit_rows: list[dict] = []
    df = raw_txns.copy()
    initial_count = len(df)

    # 1. Normalize string casing and strip whitespace
    df["channel"] = df["channel"].astype(str).str.strip().str.upper()
    df["merchant_country"] = df["merchant_country"].astype(str).str.strip().str.upper()
    audit_rows.append(
        {
            "check_name": "Whitespace & Case Normalization",
            "records_affected": int((raw_txns["channel"].astype(str) != df["channel"]).sum()),
            "action_taken": "Trimmed trailing spaces and uppercased channel/country codes",
            "severity": "LOW",
        }
    )    
    # 2. Parse mixed timestamp formats
    parsed_ts, reformatted_count = parse_mixed_timestamps(df["transaction_ts"])
    df["txn_timestamp"] = parsed_ts
    invalid_ts = int(df["txn_timestamp"].isna().sum())
    if invalid_ts > 0:
        df = df[df["txn_timestamp"].notna()].copy()
    audit_rows.append(
        {
            "check_name": "Mixed Timestamp Format Standardization",
            "records_affected": reformatted_count,
            "action_taken": "Converted DD/MM/YYYY HH:MM:SS entries to standard ISO datetime",
            "severity": "MEDIUM",
        }
    )

    # 3. Exact duplicate removal (same transaction_id & payload)
    before_exact = len(df)
    df = df.drop_duplicates(subset=["transaction_id"], keep="first").copy()
    exact_dups = before_exact - len(df)
    audit_rows.append(
        {
            "check_name": "Exact Duplicate Transaction IDs",
            "records_affected": exact_dups,
            "action_taken": "Removed exact duplicate transaction_id records (kept first)",
            "severity": "HIGH",
        }
    )

    # 4. Null / Negative / Zero amount removal
    null_amt = int(df["amount_inr"].isna().sum())
    neg_or_zero = int((df["amount_inr"].fillna(0) <= 0).sum()) - null_amt
    # Wait: compute cleanly without overlap
    is_null_amt = df["amount_inr"].isna()
    is_non_pos_amt = (~is_null_amt) & (df["amount_inr"] <= 0)    
    null_amt_cnt = int(is_null_amt.sum())
    non_pos_cnt = int(is_non_pos_amt.sum())
    df = df[(~is_null_amt) & (~is_non_pos_amt)].copy()
    audit_rows.append(
        {
            "check_name": "Null Transaction Amounts",
            "records_affected": null_amt_cnt,
            "action_taken": "Quarantined and dropped rows with missing amount_inr",
            "severity": "HIGH",
        }
    )
    audit_rows.append(
        {
            "check_name": "Negative or Zero Transaction Amounts",
            "records_affected": non_pos_cnt,
            "action_taken": "Quarantined and dropped invalid <= 0 INR reversal/corrupt rows",
            "severity": "HIGH",
        }
    )

    # 5. Near-duplicate retry detection (same card_id + merchant_id + amount within <= 5s)
    df = df.sort_values(["card_id", "merchant_id", "amount_inr", "txn_timestamp"]).reset_index(drop=True)
    prev_ts = df.groupby(["card_id", "merchant_id", "amount_inr"])["txn_timestamp"].shift(1)
    retry_mask = (df["txn_timestamp"] - prev_ts).dt.total_seconds().le(5).fillna(False)
    retry_cnt = int(retry_mask.sum())
    df = df[~retry_mask].copy()
    audit_rows.append(
        {
            "check_name": "Sub-5s Gateway Retry Near-Duplicates",
            "records_affected": retry_cnt,
            "action_taken": "Deduplicated identical card+merchant+amount retries within 5 seconds",
            "severity": "MEDIUM",
        }
    )    
    # 6. Impute missing merchant_category from merchants_master & missing device_id
    null_cat_cnt = int(df["merchant_category"].isna().sum())
    merch_lookup = merchants.set_index("merchant_id")["merchant_category"].to_dict()
    df["merchant_category"] = df["merchant_category"].fillna(df["merchant_id"].map(merch_lookup))
    audit_rows.append(
        {
            "check_name": "Missing Merchant Category Backfill",
            "records_affected": null_cat_cnt,
            "action_taken": "Enriched missing merchant_category via merchant_id master lookup",
            "severity": "LOW",
        }
    )

    null_dev_cnt = int(df["device_id"].isna().sum())
    df["device_id"] = df["device_id"].fillna("UNKNOWN_DEVICE")
    audit_rows.append(
        {
            "check_name": "Missing Device ID Imputation",
            "records_affected": null_dev_cnt,
            "action_taken": "Imputed missing device_id as 'UNKNOWN_DEVICE'",
            "severity": "LOW",
        }
    )    
    # 7. Enrich with card & merchant attributes
    df = df.merge(
        cards[["card_id", "credit_limit_inr", "home_country", "card_tier", "card_network", "age_group"]],
        on="card_id",
        how="left",
    )
    df = df.merge(
        merchants[["merchant_id", "is_high_risk_mcc"]],
        on="merchant_id",
        how="left",
    )
    df["is_high_risk_mcc"] = df["is_high_risk_mcc"].fillna(
        df["merchant_category"].isin(HIGH_RISK_CATEGORIES).astype(int)
    ).astype(int)

    df = df.sort_values(["txn_timestamp", "transaction_id"]).reset_index(drop=True)
    audit_rows.append(
        {
            "check_name": "Final Clean Record Reconciliation",
            "records_affected": len(df),
            "action_taken": f"Retained {len(df):,} valid records out of {initial_count:,} raw records",
            "severity": "INFO",
        }
    )
    return df, pd.DataFrame(audit_rows)

def apply_fraud_rules(df: pd.DataFrame) -> pd.DataFrame:
    """Apply 4 deterministic fraud detection rules and compute composite risk score."""
    out = df.sort_values(["card_id", "txn_timestamp", "transaction_id"]).reset_index(drop=True)
    out["txn_hour"] = out["txn_timestamp"].dt.hour
    out["txn_date"] = out["txn_timestamp"].dt.strftime("%Y-%m-%d")
    out["date_key"] = out["txn_timestamp"].dt.strftime("%Y%m%d").astype(int)
    out["is_midnight_window"] = out["txn_hour"].between(0, 4).astype(int)

    # --- Rule 1: Rolling 15-minute velocity burst (>= 3 txns on same card in 900s) ---
    # Uses exact timestamp epoch arithmetic so midnight wrap-around (23:55 -> 00:05) is handled accurately!
    epochs = out["txn_timestamp"].astype("int64") // 10**9
    card_ids = out["card_id"].to_numpy()
    rolling_15m_counts = np.ones(len(out), dtype=int)

    start_idx = 0
    for i in range(len(out)):
        if card_ids[i] != card_ids[start_idx]:
            start_idx = i
        while epochs.iloc[i] - epochs.iloc[start_idx] > 900:
            start_idx += 1
        rolling_15m_counts[i] = i - start_idx + 1

    out["txns_in_15min_window"] = rolling_15m_counts
    out["r1_velocity_burst"] = (out["txns_in_15min_window"] >= 3).astype(int)

    # --- Rule 2: Amount Outlier (card z-score > 3 with min floor OR >= 40% credit limit) ---
    card_stats = out.groupby("card_id")["amount_inr"].agg(["mean", "std", "count"]).reset_index()
    card_stats.columns = ["card_id", "card_avg_amt", "card_std_amt", "card_txn_count"]
    out = out.merge(card_stats, on="card_id", how="left")    
    out["card_std_amt"] = out["card_std_amt"].fillna(0.0)
    out["pct_credit_limit"] = (out["amount_inr"] / out["credit_limit_inr"]).round(4)

    z_outlier = (
        (out["card_txn_count"] >= 4)
        & (out["card_std_amt"] > 0)
        & (out["amount_inr"] > out["card_avg_amt"] + 3.0 * out["card_std_amt"])
        & (out["amount_inr"] > 15000.0)
    )
    limit_outlier = out["pct_credit_limit"] >= 0.40
    out["r2_amount_outlier"] = (z_outlier | limit_outlier).astype(int)

    # --- Rule 3: Impossible Geographic Travel (country switch within <= 120 mins) ---
    out["prev_country"] = out.groupby("card_id")["merchant_country"].shift(1)
    out["prev_txn_ts"] = out.groupby("card_id")["txn_timestamp"].shift(1)
    out["mins_since_prev_txn"] = (
        (out["txn_timestamp"] - out["prev_txn_ts"]).dt.total_seconds() / 60.0
    ).round(2)
    out["r3_impossible_geo"] = (
        out["prev_country"].notna()
        & (out["merchant_country"] != out["prev_country"])
        & (out["mins_since_prev_txn"] <= 120.0)
    ).astype(int)

    # --- Rule 4: Midnight High-Risk MCC Card-Not-Present (00:00-04:59, ONLINE_CNP, high-risk MCC, >=10k) ---
    out["r4_midnight_highrisk_mcc"] = (
        (out["is_midnight_window"] == 1)
        & (out["channel"] == "ONLINE_CNP")
        & (out["is_high_risk_mcc"] == 1)
        & (out["amount_inr"] >= 10000.0)
    ).astype(int)    
    # Composite Risk Score (0-100) & Risk Tier
    raw_score = (
        out["r1_velocity_burst"] * 35
        + out["r2_amount_outlier"] * 30
        + out["r3_impossible_geo"] * 35
        + out["r4_midnight_highrisk_mcc"] * 25
        + (out["is_international"] == 1).astype(int) * 5
    )
    out["risk_score"] = np.clip(raw_score, 0, 100).astype(int)
    out["rules_triggered_count"] = (
        out["r1_velocity_burst"]
        + out["r2_amount_outlier"]
        + out["r3_impossible_geo"]
        + out["r4_midnight_highrisk_mcc"]
    )
    out["is_flagged_any"] = (out["rules_triggered_count"] >= 1).astype(int)

    out["risk_tier"] = np.select(
        [
            out["risk_score"] >= 60,
            out["risk_score"] >= 30,
            out["risk_score"] >= 10,
        ],
        ["CRITICAL", "HIGH", "MEDIUM"],
        default="LOW",
    )
    return out


def compute_metrics(df: pd.DataFrame) -> dict:
    """Compute confusion matrix, precision, recall, F1, and rule breakdown."""
    y_true = df["is_fraud_label"].to_numpy()
    y_pred = df["is_flagged_any"].to_numpy()    
    tp = int(((y_true == 1) & (y_pred == 1)).sum())
    fp = int(((y_true == 0) & (y_pred == 1)).sum())
    tn = int(((y_true == 0) & (y_pred == 0)).sum())
    fn = int(((y_true == 1) & (y_pred == 0)).sum())

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    fpr = fp / (fp + tn) if (fp + tn) else 0.0

    total_fraud_amt = float(df.loc[df["is_fraud_label"] == 1, "amount_inr"].sum())
    captured_fraud_amt = float(
        df.loc[(df["is_fraud_label"] == 1) & (df["is_flagged_any"] == 1), "amount_inr"].sum()
    )

    rule_cols = [
        ("r1_velocity_burst", "Rule 1: 15-Min Velocity Burst (>=3 txns)"),
        ("r2_amount_outlier", "Rule 2: Amount Outlier (Z>3 or >=40% Limit)"),
        ("r3_impossible_geo", "Rule 3: Impossible Geo Travel (<=120 min)"),
        ("r4_midnight_highrisk_mcc", "Rule 4: Midnight High-Risk CNP (>=10k)"),
    ]
    rule_metrics = []
    for col, label in rule_cols:
        rp = df[col].to_numpy()
        r_tp = int(((y_true == 1) & (rp == 1)).sum())
        r_fp = int(((y_true == 0) & (rp == 1)).sum())
        r_fn = int(((y_true == 1) & (rp == 0)).sum())
        r_prec = r_tp / (r_tp + r_fp) if (r_tp + r_fp) else 0.0
        r_rec = r_tp / (r_tp + r_fn) if (r_tp + r_fn) else 0.0
        r_f1 = (2 * r_prec * r_rec / (r_prec + r_rec)) if (r_prec + r_rec) else 0.0        
        rule_metrics.append(
            {
                "rule_id": col,
                "rule_name": label,
                "flagged_count": int(rp.sum()),
                "true_positives": r_tp,
                "false_positives": r_fp,
                "precision": round(r_prec, 4),
                "recall": round(r_rec, 4),
                "f1_score": round(r_f1, 4),
            }
        )

    midnight_mask = df["is_midnight_window"] == 1
    midnight_fraud_rate = float(df.loc[midnight_mask, "is_fraud_label"].mean())
    daytime_fraud_rate = float(df.loc[~midnight_mask, "is_fraud_label"].mean())

    return {
        "total_clean_transactions": int(len(df)),
        "total_spend_inr": round(float(df["amount_inr"].sum()), 2),
        "labelled_fraud_count": int(y_true.sum()),
        "labelled_fraud_rate_pct": round(float(y_true.mean() * 100), 3),
        "flagged_count": int(y_pred.sum()),
        "flagged_rate_pct": round(float(y_pred.mean() * 100), 3),
        "confusion_matrix": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1_score": round(f1, 4),
        "false_positive_rate": round(fpr, 5),
        "total_fraud_amount_inr": round(total_fraud_amt, 2),
        "captured_fraud_amount_inr": round(captured_fraud_amt, 2),
        "value_capture_rate_pct": round((captured_fraud_amt / total_fraud_amt * 100) if total_fraud_amt else 0.0, 2),
        "midnight_fraud_rate_pct": round(midnight_fraud_rate * 100, 2),
        "daytime_fraud_rate_pct": round(daytime_fraud_rate * 100, 2),        
        "rule_breakdown": rule_metrics,
    }


def export_star_schema(
    df: pd.DataFrame, cards: pd.DataFrame, merchants: pd.DataFrame, dq_audit: pd.DataFrame
) -> None:
    """Export normalized Star Schema CSVs for Oracle SQL*Loader and Power BI."""
    PROC_DIR.mkdir(parents=True, exist_ok=True)

    # dim_date
    dates = pd.DataFrame({"full_date": pd.to_datetime(df["txn_date"].unique())}).sort_values("full_date")
    dim_date = pd.DataFrame(
        {
            "date_key": dates["full_date"].dt.strftime("%Y%m%d").astype(int),
            "full_date": dates["full_date"].dt.strftime("%Y-%m-%d"),
            "year_num": dates["full_date"].dt.year,
            "month_num": dates["full_date"].dt.month,
            "month_name": dates["full_date"].dt.strftime("%b %Y"),
            "day_of_week": dates["full_date"].dt.day_name(),
            "is_weekend": dates["full_date"].dt.dayofweek.isin([5, 6]).astype(int),
        }
    )

    fact_cols = [
        "transaction_id",
        "date_key",
        "card_id",
        "merchant_id",
        "txn_timestamp",
        "txn_hour",
        "amount_inr",
        "channel",
        "device_id",        
        "is_international",
        "is_midnight_window",
        "txns_in_15min_window",
        "pct_credit_limit",
        "r1_velocity_burst",
        "r2_amount_outlier",
        "r3_impossible_geo",
        "r4_midnight_highrisk_mcc",
        "rules_triggered_count",
        "risk_score",
        "risk_tier",
        "is_flagged_any",
        "is_fraud_label",
    ]
    fact_df = df[fact_cols].copy()
    fact_df["txn_timestamp"] = fact_df["txn_timestamp"].dt.strftime("%Y-%m-%d %H:%M:%S")

    cards.to_csv(PROC_DIR / "dim_card.csv", index=False)
    merchants.to_csv(PROC_DIR / "dim_merchant.csv", index=False)
    dim_date.to_csv(PROC_DIR / "dim_date.csv", index=False)
    fact_df.to_csv(PROC_DIR / "fact_transactions_clean.csv", index=False)
    dq_audit.to_csv(PROC_DIR / "dq_audit_log.csv", index=False)


def generate_figures(df: pd.DataFrame, metrics: dict) -> None:
    """Create 5 clean analytical figures in reports/figures/."""
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    sns.set_theme(style="whitegrid", palette="deep")    
    
    # 1. Class Imbalance & Amount Distribution
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))
    counts = df["is_fraud_label"].value_counts().sort_index()
    bars = axes[0].bar(["Legitimate (0)", "Fraud (1)"], [counts.get(0, 0), counts.get(1, 0)], color=["#2563eb", "#dc2626"])
    axes[0].set_title("Severe Class Imbalance in Clean Transactions", fontsize=12, fontweight="bold")
    axes[0].set_ylabel("Transaction Count")
    for b in bars:
        axes[0].text(b.get_x() + b.get_width() / 2, b.get_height() + 250, f"{int(b.get_height()):,}", ha="center", fontweight="bold")

    sns.boxplot(data=df, x="is_fraud_label", y="amount_inr", ax=axes[1], hue="is_fraud_label", palette=["#2563eb", "#dc2626"], legend=False)
    axes[1].set_yscale("log")
    axes[1].set_xticks([0, 1])
    axes[1].set_xticklabels(["Legitimate (0)", "Fraud (1)"])
    axes[1].set_title("Transaction Amount Distribution (Log Scale)", fontsize=12, fontweight="bold")
    axes[1].set_xlabel("Class Label")
    axes[1].set_ylabel("Amount (INR, log scale)")
    plt.tight_layout()
    plt.savefig(FIGURES_DIR / "01_fraud_class_imbalance.png", dpi=160)
    plt.close()    
    
    # 2. Hourly & Midnight Fraud Rate Pattern
    hourly = df.groupby("txn_hour").agg(
        total=("transaction_id", "count"),
        fraud=("is_fraud_label", "sum"),
        flagged=("is_flagged_any", "sum"),
    ).reset_index()
    hourly["fraud_rate_pct"] = hourly["fraud"] / hourly["total"] * 100

    fig, ax1 = plt.subplots(figsize=(11, 4.8))
    ax1.bar(hourly["txn_hour"], hourly["total"], color="#cbd5e1", label="Total Volume", alpha=0.8)
    ax1.axvspan(-0.5, 4.5, color="#fee2e2", alpha=0.45, label="Midnight High-Risk Window (00:00-04:59)")
    ax1.set_xlabel("Hour of Day (0-23)")
    ax1.set_ylabel("Transaction Volume", color="#334155")
    ax1.set_xticks(range(24))

    ax2 = ax1.twinx()
    ax2.plot(hourly["txn_hour"], hourly["fraud_rate_pct"], color="#dc2626", marker="o", linewidth=2.4, label="Labelled Fraud Rate (%)")
    ax2.set_ylabel("Fraud Rate (%)", color="#dc2626")
    ax1.set_title("Hourly Transaction Volume vs. Midnight Fraud Spike", fontsize=12, fontweight="bold")
    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax1.legend(lines1 + lines2, labels1 + labels2, loc="upper right")
    plt.tight_layout()
    plt.savefig(FIGURES_DIR / "02_hourly_midnight_fraud_pattern.png", dpi=160)
    plt.close()    
    
    # 3. Rule Precision vs Recall
    rb = pd.DataFrame(metrics["rule_breakdown"])
    x = np.arange(len(rb))
    w = 0.28
    fig, ax = plt.subplots(figsize=(11, 5))
    ax.bar(x - w, rb["precision"] * 100, width=w, label="Precision (%)", color="#2563eb")
    ax.bar(x, rb["recall"] * 100, width=w, label="Recall (%)", color="#16a34a")
    ax.bar(x + w, rb["f1_score"] * 100, width=w, label="F1 Score (%)", color="#f59e0b")
    ax.set_xticks(x)
    ax.set_xticklabels(["R1: Velocity\n(15m >=3)", "R2: Amount\nOutlier", "R3: Impossible\nGeo Travel", "R4: Midnight\nHigh-Risk MCC"])
    ax.set_ylabel("Score (%)")
    ax.set_ylim(0, 108)
    ax.set_title("Fraud Rule Evaluation: Precision, Recall & F1-Score by Rule", fontsize=12, fontweight="bold")
    ax.legend()
    for container in ax.containers:
        ax.bar_label(container, fmt="%.1f%%", fontsize=8, padding=2)
    plt.tight_layout()
    plt.savefig(FIGURES_DIR / "03_rule_precision_recall.png", dpi=160)
    plt.close()

    # 4. Confusion Matrix Heatmap (Flagged vs Labelled Fraud)
    cm = metrics["confusion_matrix"]
    cm_arr = np.array([[cm["tn"], cm["fp"]], [cm["fn"], cm["tp"]]])
    fig, ax = plt.subplots(figsize=(6.4, 5.2))
    sns.heatmap(
        cm_arr,
        annot=True,        
        fmt=",d",
        cmap="Blues",
        cbar=False,
        xticklabels=["Not Flagged (0)", "Flagged (1)"],
        yticklabels=["Legitimate (0)", "Labelled Fraud (1)"],
        annot_kws={"size": 13, "weight": "bold"},
        ax=ax,
    )
    ax.set_xlabel("Rule Engine Prediction", fontweight="bold")
    ax.set_ylabel("Actual Label", fontweight="bold")
    ax.set_title(
        f"Flagged vs. Labelled Fraud\nPrecision: {metrics['precision']*100:.1f}% | Recall: {metrics['recall']*100:.1f}% | F1: {metrics['f1_score']*100:.1f}%",
        fontsize=11,
        fontweight="bold",
    )
    plt.tight_layout()
    plt.savefig(FIGURES_DIR / "04_flagged_vs_labelled_confusion.png", dpi=160)
    plt.close()

    # 5. Fraud Rate by Merchant Category & Channel
    mcc_df = df.groupby("merchant_category").agg(
        txns=("transaction_id", "count"),
        fraud_rate=("is_fraud_label", "mean"),
        flagged_rate=("is_flagged_any", "mean"),
    ).sort_values("fraud_rate", ascending=True).reset_index()

    fig, ax = plt.subplots(figsize=(10, 5.2))
    y = np.arange(len(mcc_df))
    ax.barh(y - 0.18, mcc_df["fraud_rate"] * 100, height=0.35, label="Labelled Fraud Rate (%)", color="#dc2626")
    ax.barh(y + 0.18, mcc_df["flagged_rate"] * 100, height=0.35, label="Rule Flagged Rate (%)", color="#2563eb")    
    ax.set_yticks(y)
    ax.set_yticklabels(mcc_df["merchant_category"])
    ax.set_xlabel("Rate (%)")
    ax.set_title("Labelled Fraud vs. Flagged Rate by Merchant Category", fontsize=12, fontweight="bold")
    ax.legend()
    plt.tight_layout()
    plt.savefig(FIGURES_DIR / "05_risk_by_mcc_channel.png", dpi=160)
    plt.close()


def main() -> None:
    cards = pd.read_csv(RAW_DIR / "cards_master.csv")
    merchants = pd.read_csv(RAW_DIR / "merchants_master.csv")
    raw_txns = pd.read_csv(RAW_DIR / "credit_card_transactions_raw.csv")

    clean_df, dq_audit = clean_transactions(raw_txns, cards, merchants)
    scored_df = apply_fraud_rules(clean_df)
    metrics = compute_metrics(scored_df)

    export_star_schema(scored_df, cards, merchants, dq_audit)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    with open(REPORTS_DIR / "metrics_summary.json", "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)

    generate_figures(scored_df, metrics)

    print("=== PIPELINE COMPLETE ===")
    print(f"Raw transactions:   {len(raw_txns):,}")
    print(f"Clean transactions: {metrics['total_clean_transactions']:,}")    
    print(f"Labelled fraud:     {metrics['labelled_fraud_count']:,} ({metrics['labelled_fraud_rate_pct']}%)")
    print(f"Flagged by rules:   {metrics['flagged_count']:,} ({metrics['flagged_rate_pct']}%)")
    print(f"Confusion Matrix:   {metrics['confusion_matrix']}")
    print(f"Precision / Recall / F1: {metrics['precision']:.4f} / {metrics['recall']:.4f} / {metrics['f1_score']:.4f}")
    print(f"Fraud Value Capture: {metrics['value_capture_rate_pct']}% (INR {metrics['captured_fraud_amount_inr']:,.2f} / INR {metrics['total_fraud_amount_inr']:,.2f})")


if __name__ == "__main__":
    main()


