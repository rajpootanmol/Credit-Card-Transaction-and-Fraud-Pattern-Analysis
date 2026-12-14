-- ============================================================================
-- Project 7: Credit Card Transaction and Fraud Pattern Analysis
-- Script 03: Oracle Analytic Window Functions for Velocity & Fraud Rules
-- ============================================================================

-- 1. Independent SQL Verification of All 4 Fraud Rules using Window Functions
--    Notice: RANGE BETWEEN INTERVAL '15' MINUTE PRECEDING AND CURRENT ROW
--    uses exact TIMESTAMP arithmetic and handles midnight wrap-around (23:55 -> 00:05).
WITH sql_features AS (
    SELECT
        f.transaction_id,
        f.card_id,
        f.txn_timestamp,
        f.txn_hour,
        f.amount_inr,
        f.channel,
        c.credit_limit_inr,
        m.merchant_category,
        m.merchant_country,
        m.is_high_risk_mcc,
        f.is_fraud_label,

        -- Rule 1 feature: rolling 15-minute transaction count per card (midnight-safe)
        COUNT(*) OVER (
            PARTITION BY f.card_id
            ORDER BY f.txn_timestamp
            RANGE BETWEEN INTERVAL '15' MINUTE PRECEDING AND CURRENT ROW
        ) AS sql_txns_15min,

        -- Rule 2 features: cardholder historical mean & std dev
        AVG(f.amount_inr) OVER (PARTITION BY f.card_id)    AS card_avg_amt,
        STDDEV(f.amount_inr) OVER (PARTITION BY f.card_id) AS card_std_amt,
        COUNT(*) OVER (PARTITION BY f.card_id)             AS card_txn_cnt,

        -- Rule 3 features: previous merchant country & timestamp via LAG()
        LAG(m.merchant_country) OVER (PARTITION BY f.card_id ORDER BY f.txn_timestamp, f.transaction_id) AS prev_country,
        LAG(f.txn_timestamp)    OVER (PARTITION BY f.card_id ORDER BY f.txn_timestamp, f.transaction_id) AS prev_txn_ts
    FROM FACT_TRANSACTIONS f
    JOIN DIM_CARD     c ON f.card_id = c.card_id
    JOIN DIM_MERCHANT m ON f.merchant_id = m.merchant_id
),
sql_rules AS (
    SELECT
        sf.*,
        CASE WHEN sql_txns_15min >= 3 THEN 1 ELSE 0 END AS sql_r1_velocity,
        CASE
            WHEN (card_txn_cnt >= 4 AND card_std_amt > 0
                  AND amount_inr > card_avg_amt + (3 * card_std_amt)
                  AND amount_inr > 15000)
              OR (amount_inr / credit_limit_inr >= 0.40)
            THEN 1 ELSE 0
        END AS sql_r2_outlier,
        CASE
            WHEN prev_country IS NOT NULL
             AND merchant_country <> prev_country
             AND (CAST(txn_timestamp AS DATE) - CAST(prev_txn_ts AS DATE)) * 1440 <= 120
            THEN 1 ELSE 0
        END AS sql_r3_impossible_geo,
        CASE
            WHEN txn_hour BETWEEN 0 AND 4
             AND channel = 'ONLINE_CNP'
             AND is_high_risk_mcc = 1
             AND amount_inr >= 10000
            THEN 1 ELSE 0
        END AS sql_r4_midnight_mcc
    FROM sql_features sf
),
scored AS (
    SELECT
        sr.*,
        CASE
            WHEN (sql_r1_velocity + sql_r2_outlier + sql_r3_impossible_geo + sql_r4_midnight_mcc) >= 1
            THEN 1 ELSE 0
        END AS sql_flagged_any
    FROM sql_rules sr
)
-- 2. Confusion Matrix, Precision, Recall & F1-Score Reconciliation
SELECT
    COUNT(*)                                                                  AS total_transactions,
    SUM(is_fraud_label)                                                       AS labelled_fraud,
    SUM(sql_flagged_any)                                                      AS sql_flagged_total,
    SUM(CASE WHEN is_fraud_label = 1 AND sql_flagged_any = 1 THEN 1 ELSE 0 END) AS true_positives,
    SUM(CASE WHEN is_fraud_label = 0 AND sql_flagged_any = 1 THEN 1 ELSE 0 END) AS false_positives,
    SUM(CASE WHEN is_fraud_label = 0 AND sql_flagged_any = 0 THEN 1 ELSE 0 END) AS true_negatives,
    SUM(CASE WHEN is_fraud_label = 1 AND sql_flagged_any = 0 THEN 1 ELSE 0 END) AS false_negatives,
    ROUND(
        SUM(CASE WHEN is_fraud_label = 1 AND sql_flagged_any = 1 THEN 1 ELSE 0 END)
        / NULLIF(SUM(sql_flagged_any), 0), 4
    ) AS precision_score,
    ROUND(
        SUM(CASE WHEN is_fraud_label = 1 AND sql_flagged_any = 1 THEN 1 ELSE 0 END)
        / NULLIF(SUM(is_fraud_label), 0), 4
    ) AS recall_score
FROM scored;

-- 3. Midnight Boundary Velocity Test Case Query (23:50 - 00:15 bursts)
--    Demonstrates catching cross-midnight card testing bursts without date-partition truncation.
WITH seq AS (
    SELECT
        f.transaction_id,
        f.card_id,
        f.txn_timestamp,
        f.amount_inr,
        f.is_fraud_label,
        COUNT(*) OVER (
            PARTITION BY f.card_id
            ORDER BY f.txn_timestamp
            RANGE BETWEEN INTERVAL '15' MINUTE PRECEDING AND CURRENT ROW
        ) AS rolling_15m_cnt,
        LAG(f.txn_timestamp) OVER (PARTITION BY f.card_id ORDER BY f.txn_timestamp) AS prev_ts
    FROM FACT_TRANSACTIONS f
)
SELECT
    transaction_id,
    card_id,
    TO_CHAR(prev_ts, 'YYYY-MM-DD HH24:MI:SS')       AS prev_txn_ts,
    TO_CHAR(txn_timestamp, 'YYYY-MM-DD HH24:MI:SS') AS curr_txn_ts,
    rolling_15m_cnt,
    amount_inr,
    is_fraud_label
FROM seq
WHERE rolling_15m_cnt >= 3
  AND prev_ts IS NOT NULL
  AND EXTRACT(HOUR FROM prev_ts) = 23
  AND EXTRACT(HOUR FROM txn_timestamp) = 0
ORDER BY txn_timestamp;

-- 4. Top 15 High-Risk Cards by Flagged Fraud Volume & Risk Score
SELECT
    f.card_id,
    c.card_tier,
    c.home_country,
    COUNT(*)                                       AS total_txns,
    SUM(f.is_flagged_any)                          AS flagged_txns,
    SUM(f.is_fraud_label)                          AS confirmed_fraud_txns,
    ROUND(SUM(CASE WHEN f.is_flagged_any = 1 THEN f.amount_inr ELSE 0 END), 2) AS flagged_amount_inr,
    MAX(f.risk_score)                              AS max_risk_score
FROM FACT_TRANSACTIONS f
JOIN DIM_CARD c ON f.card_id = c.card_id
GROUP BY f.card_id, c.card_tier, c.home_country
HAVING SUM(f.is_flagged_any) >= 2
ORDER BY flagged_txns DESC, flagged_amount_inr DESC
FETCH FIRST 15 ROWS ONLY;
