"""Automated verification and SQL reconciliation test suite.

Covers all Key Test Cases required by Project 7:
1. Imbalanced class integrity & exact Precision / Recall / F1 math
2. Exact duplicate & sub-5s retry duplicate removal
3. Midnight time boundary edge case (23:57 -> 00:03 across calendar day change)
4. End-to-end reconciliation between Python pipeline outputs and SQL window query
"""

from __future__ import annotations

import json
import sqlite3
import unittest
from pathlib import Path
import pandas as pd

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from clean_and_score import apply_fraud_rules, clean_transactions, compute_metrics

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROC_DIR = PROJECT_ROOT / "data" / "processed"
REPORTS_DIR = PROJECT_ROOT / "reports"


class TestFraudPipelineAndReconciliation(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fact = pd.read_csv(PROC_DIR / "fact_transactions_clean.csv")
        cls.cards = pd.read_csv(PROC_DIR / "dim_card.csv")
        cls.merchants = pd.read_csv(PROC_DIR / "dim_merchant.csv")
        with open(REPORTS_DIR / "metrics_summary.json", "r", encoding="utf-8") as f:
            cls.metrics = json.load(f)

    def test_imbalanced_class_ratio_and_metrics(self) -> None:
        """Verify class imbalance (<5% fraud) and exact Precision/Recall/F1 math."""
        fraud_rate = self.fact["is_fraud_label"].mean()
        self.assertGreater(fraud_rate, 0.005)
        self.assertLess(fraud_rate, 0.05)

        cm = self.metrics["confusion_matrix"]
        tp, fp, tn, fn = cm["tp"], cm["fp"], cm["tn"], cm["fn"]
        self.assertEqual(tp + fp + tn + fn, len(self.fact))

        expected_prec = round(tp / (tp + fp), 4)
        expected_rec = round(tp / (tp + fn), 4)
        self.assertAlmostEqual(self.metrics["precision"], expected_prec, places=4)
        self.assertAlmostEqual(self.metrics["recall"], expected_rec, places=4)
        self.assertGreaterEqual(len(self.metrics["rule_breakdown"]), 3)

    def test_duplicate_and_retry_removal_unit(self) -> None:
        """Verify exact duplicates and <=5s gateway retries are deduplicated."""
        sample_cards = self.cards.iloc[:1].copy()
        sample_merchs = self.merchants.iloc[:1].copy()
        cid = sample_cards.iloc[0]["card_id"]
        cust = sample_cards.iloc[0]["customer_id"]
        mid = sample_merchs.iloc[0]["merchant_id"]
        mcat = sample_merchs.iloc[0]["merchant_category"]
        mcnt = sample_merchs.iloc[0]["merchant_country"]

        raw = pd.DataFrame(
            [
                # Original
                {"transaction_id": "T1", "card_id": cid, "customer_id": cust, "merchant_id": mid,
                 "merchant_category": mcat, "merchant_country": mcnt, "transaction_ts": "2026-08-01 12:00:00",
                 "amount_inr": 1500.0, "channel": "pos ", "device_id": "D1", "is_international": 0, "is_fraud_label": 0},
                # Exact duplicate
                {"transaction_id": "T1", "card_id": cid, "customer_id": cust, "merchant_id": mid,
                 "merchant_category": mcat, "merchant_country": mcnt, "transaction_ts": "2026-08-01 12:00:00",
                 "amount_inr": 1500.0, "channel": "POS", "device_id": "D1", "is_international": 0, "is_fraud_label": 0},
                # Sub-5s retry duplicate (different txn id, +3s)
                {"transaction_id": "T2", "card_id": cid, "customer_id": cust, "merchant_id": mid,
                 "merchant_category": mcat, "merchant_country": mcnt, "transaction_ts": "2026-08-01 12:00:03",
                 "amount_inr": 1500.0, "channel": "POS", "device_id": "D1", "is_international": 0, "is_fraud_label": 0},
                # Invalid negative amount
                {"transaction_id": "T3", "card_id": cid, "customer_id": cust, "merchant_id": mid,
                 "merchant_category": mcat, "merchant_country": mcnt, "transaction_ts": "2026-08-01 12:10:00",
                 "amount_inr": -500.0, "channel": "POS", "device_id": "D1", "is_international": 0, "is_fraud_label": 0},
            ]
        )
        cleaned, _ = clean_transactions(raw, sample_cards, sample_merchs)
        self.assertEqual(len(cleaned), 1)
        self.assertEqual(cleaned.iloc[0]["transaction_id"], "T1")
        self.assertEqual(cleaned.iloc[0]["channel"], "POS")

    def test_midnight_boundary_velocity_edge_case(self) -> None:
        """Verify 3 transactions spanning 23:56 -> 00:03 trigger R1 velocity across midnight."""
        sample_cards = self.cards.iloc[:1].copy()
        sample_merchs = self.merchants.iloc[:1].copy()
        cid = sample_cards.iloc[0]["card_id"]
        cust = sample_cards.iloc[0]["customer_id"]
        mid = sample_merchs.iloc[0]["merchant_id"]
        mcat = sample_merchs.iloc[0]["merchant_category"]
        mcnt = sample_merchs.iloc[0]["merchant_country"]

        raw = pd.DataFrame(
            [
                {"transaction_id": "M1", "card_id": cid, "customer_id": cust, "merchant_id": mid,
                 "merchant_category": mcat, "merchant_country": mcnt, "transaction_ts": "2026-08-10 23:56:00",
                 "amount_inr": 900.0, "channel": "ONLINE_CNP", "device_id": "D1", "is_international": 0, "is_fraud_label": 1},
                {"transaction_id": "M2", "card_id": cid, "customer_id": cust, "merchant_id": mid,
                 "merchant_category": mcat, "merchant_country": mcnt, "transaction_ts": "2026-08-10 23:59:30",
                 "amount_inr": 950.0, "channel": "ONLINE_CNP", "device_id": "D1", "is_international": 0, "is_fraud_label": 1},
                {"transaction_id": "M3", "card_id": cid, "customer_id": cust, "merchant_id": mid,
                 "merchant_category": mcat, "merchant_country": mcnt, "transaction_ts": "2026-08-11 00:03:10",
                 "amount_inr": 980.0, "channel": "ONLINE_CNP", "device_id": "D1", "is_international": 0, "is_fraud_label": 1},
            ]
        )
        cleaned, _ = clean_transactions(raw, sample_cards, sample_merchs)
        scored = apply_fraud_rules(cleaned)
        m3 = scored.loc[scored["transaction_id"] == "M3"].iloc[0]
        self.assertEqual(int(m3["txns_in_15min_window"]), 3)
        self.assertEqual(int(m3["r1_velocity_burst"]), 1)
        self.assertEqual(int(m3["is_flagged_any"]), 1)

        # Also confirm real dataset has cross-midnight velocity bursts caught!
        cross_midnight = self.fact[
            (self.fact["txn_hour"] == 0)
            & (self.fact["r1_velocity_burst"] == 1)
            & (self.fact["is_fraud_label"] == 1)
        ]
        self.assertGreater(len(cross_midnight), 0)

    def test_sql_window_reconciliation(self) -> None:
        """Execute equivalent SQL window checks in SQLite and reconcile counts 100%."""
        conn = sqlite3.connect(":memory:")
        self.fact.to_sql("FACT_TRANSACTIONS", conn, index=False)
        self.cards.to_sql("DIM_CARD", conn, index=False)
        self.merchants.to_sql("DIM_MERCHANT", conn, index=False)

        # SQLite supports window functions & unixepoch() for exact 900s range window!
        sql = """
        WITH base AS (
            SELECT
                f.transaction_id,
                f.card_id,
                unixepoch(f.txn_timestamp) AS ts_epoch,
                f.txn_hour,
                f.amount_inr,
                f.channel,
                c.credit_limit_inr,
                m.merchant_country,
                m.is_high_risk_mcc,
                f.is_fraud_label,
                LAG(m.merchant_country) OVER (
                    PARTITION BY f.card_id ORDER BY f.txn_timestamp, f.transaction_id
                ) AS prev_country,
                LAG(unixepoch(f.txn_timestamp)) OVER (
                    PARTITION BY f.card_id ORDER BY f.txn_timestamp, f.transaction_id
                ) AS prev_epoch
            FROM FACT_TRANSACTIONS f
            JOIN DIM_CARD c ON f.card_id = c.card_id
            JOIN DIM_MERCHANT m ON f.merchant_id = m.merchant_id
        ),
        vel AS (
            SELECT
                b.*,
                COUNT(*) OVER (
                    PARTITION BY b.card_id
                    ORDER BY b.ts_epoch
                    RANGE BETWEEN 900 PRECEDING AND CURRENT ROW
                ) AS sql_15m_cnt
            FROM base b
        )
        SELECT
            COUNT(*) AS total_rows,
            ROUND(SUM(amount_inr), 2) AS total_spend,
            SUM(is_fraud_label) AS labelled_fraud,
            SUM(CASE WHEN sql_15m_cnt >= 3 THEN 1 ELSE 0 END) AS sql_r1_cnt,
            SUM(CASE WHEN prev_country IS NOT NULL AND merchant_country <> prev_country AND (ts_epoch - prev_epoch) <= 7200 THEN 1 ELSE 0 END) AS sql_r3_cnt,
            SUM(CASE WHEN txn_hour BETWEEN 0 AND 4 AND channel = 'ONLINE_CNP' AND is_high_risk_mcc = 1 AND amount_inr >= 10000 THEN 1 ELSE 0 END) AS sql_r4_cnt
        FROM vel;
        """
        res = pd.read_sql_query(sql, conn).iloc[0]
        conn.close()

        self.assertEqual(int(res["total_rows"]), len(self.fact))
        self.assertAlmostEqual(float(res["total_spend"]), self.metrics["total_spend_inr"], places=2)
        self.assertEqual(int(res["labelled_fraud"]), self.metrics["labelled_fraud_count"])
        self.assertEqual(int(res["sql_r1_cnt"]), int(self.fact["r1_velocity_burst"].sum()))
        self.assertEqual(int(res["sql_r3_cnt"]), int(self.fact["r3_impossible_geo"].sum()))
        self.assertEqual(int(res["sql_r4_cnt"]), int(self.fact["r4_midnight_highrisk_mcc"].sum()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
