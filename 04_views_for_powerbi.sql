-- ============================================================================
-- Project 7: Credit Card Transaction and Fraud Pattern Analysis
-- Script 04: Reporting Views for Power BI Dashboard Consumption
-- ============================================================================

-- 1. Executive KPI Summary View
CREATE OR REPLACE VIEW VW_PBI_KPI_SUMMARY AS
SELECT
    COUNT(*)                                                                  AS total_transactions,
    ROUND(SUM(amount_inr), 2)                                                 AS total_spend_inr,
    SUM(is_fraud_label)                                                       AS labelled_fraud_count,
    ROUND(AVG(is_fraud_label) * 100, 3)                                       AS labelled_fraud_rate_pct,
    SUM(is_flagged_any)                                                       AS flagged_count,
    ROUND(AVG(is_flagged_any) * 100, 3)                                       AS flagged_rate_pct,
    SUM(CASE WHEN is_fraud_label = 1 AND is_flagged_any = 1 THEN 1 ELSE 0 END) AS true_positives,
    SUM(CASE WHEN is_fraud_label = 0 AND is_flagged_any = 1 THEN 1 ELSE 0 END) AS false_positives,
    SUM(CASE WHEN is_fraud_label = 1 AND is_flagged_any = 0 THEN 1 ELSE 0 END) AS false_negatives,
    ROUND(
        SUM(CASE WHEN is_fraud_label = 1 AND is_flagged_any = 1 THEN 1 ELSE 0 END)
        / NULLIF(SUM(is_flagged_any), 0) * 100, 2
    ) AS precision_pct,
    ROUND(
        SUM(CASE WHEN is_fraud_label = 1 AND is_flagged_any = 1 THEN 1 ELSE 0 END)
        / NULLIF(SUM(is_fraud_label), 0) * 100, 2
    ) AS recall_pct,
    ROUND(SUM(CASE WHEN is_fraud_label = 1 THEN amount_inr ELSE 0 END), 2)    AS total_fraud_exposure_inr,
    ROUND(SUM(CASE WHEN is_fraud_label = 1 AND is_flagged_any = 1 THEN amount_inr ELSE 0 END), 2) AS fraud_amount_captured_inr
FROM FACT_TRANSACTIONS;

-- 2. Flagged Transaction Investigator View (Power BI Drill-Down Table)
CREATE OR REPLACE VIEW VW_PBI_FLAGGED_TRANSACTIONS AS
SELECT
    f.transaction_id,
    f.txn_timestamp,
    d.full_date,
    d.month_name,
    d.day_of_week,
    f.txn_hour,
    f.card_id,
    c.customer_id,
    c.card_network,
    c.card_tier,
    c.credit_limit_inr,
    c.home_country,
    m.merchant_id,
    m.merchant_name,
    m.merchant_category,
    m.merchant_country,
    m.is_high_risk_mcc,
    f.channel,
    f.amount_inr,
    f.pct_credit_limit,
    f.txns_in_15min_window,
    f.r1_velocity_burst,
    f.r2_amount_outlier,
    f.r3_impossible_geo,
    f.r4_midnight_highrisk_mcc,
    f.rules_triggered_count,
    f.risk_score,
    f.risk_tier,
    f.is_flagged_any,
    f.is_fraud_label,
    CASE
        WHEN f.is_fraud_label = 1 AND f.is_flagged_any = 1 THEN 'True Positive'
        WHEN f.is_fraud_label = 0 AND f.is_flagged_any = 1 THEN 'False Positive'
        WHEN f.is_fraud_label = 1 AND f.is_flagged_any = 0 THEN 'False Negative (Missed)'
        ELSE 'True Negative'
    END AS evaluation_outcome
FROM FACT_TRANSACTIONS f
JOIN DIM_DATE     d ON f.date_key = d.date_key
JOIN DIM_CARD     c ON f.card_id = c.card_id
JOIN DIM_MERCHANT m ON f.merchant_id = m.merchant_id;

-- 3. Rule-Level Precision & Recall Scorecard View
CREATE OR REPLACE VIEW VW_PBI_RULE_PERFORMANCE AS
SELECT
    'R1: 15-Min Velocity Burst' AS rule_name,
    SUM(r1_velocity_burst) AS flagged_count,
    SUM(CASE WHEN r1_velocity_burst = 1 AND is_fraud_label = 1 THEN 1 ELSE 0 END) AS true_positives,
    SUM(CASE WHEN r1_velocity_burst = 1 AND is_fraud_label = 0 THEN 1 ELSE 0 END) AS false_positives,
    ROUND(SUM(CASE WHEN r1_velocity_burst = 1 AND is_fraud_label = 1 THEN 1 ELSE 0 END) / NULLIF(SUM(r1_velocity_burst), 0) * 100, 2) AS precision_pct,
    ROUND(SUM(CASE WHEN r1_velocity_burst = 1 AND is_fraud_label = 1 THEN 1 ELSE 0 END) / NULLIF(SUM(is_fraud_label), 0) * 100, 2) AS recall_pct
FROM FACT_TRANSACTIONS
UNION ALL
SELECT
    'R2: Amount Outlier',
    SUM(r2_amount_outlier),
    SUM(CASE WHEN r2_amount_outlier = 1 AND is_fraud_label = 1 THEN 1 ELSE 0 END),
    SUM(CASE WHEN r2_amount_outlier = 1 AND is_fraud_label = 0 THEN 1 ELSE 0 END),
    ROUND(SUM(CASE WHEN r2_amount_outlier = 1 AND is_fraud_label = 1 THEN 1 ELSE 0 END) / NULLIF(SUM(r2_amount_outlier), 0) * 100, 2),
    ROUND(SUM(CASE WHEN r2_amount_outlier = 1 AND is_fraud_label = 1 THEN 1 ELSE 0 END) / NULLIF(SUM(is_fraud_label), 0) * 100, 2)
FROM FACT_TRANSACTIONS
UNION ALL
SELECT
    'R3: Impossible Geo Travel',
    SUM(r3_impossible_geo),
    SUM(CASE WHEN r3_impossible_geo = 1 AND is_fraud_label = 1 THEN 1 ELSE 0 END),
    SUM(CASE WHEN r3_impossible_geo = 1 AND is_fraud_label = 0 THEN 1 ELSE 0 END),
    ROUND(SUM(CASE WHEN r3_impossible_geo = 1 AND is_fraud_label = 1 THEN 1 ELSE 0 END) / NULLIF(SUM(r3_impossible_geo), 0) * 100, 2),
    ROUND(SUM(CASE WHEN r3_impossible_geo = 1 AND is_fraud_label = 1 THEN 1 ELSE 0 END) / NULLIF(SUM(is_fraud_label), 0) * 100, 2)
FROM FACT_TRANSACTIONS
UNION ALL
SELECT
    'R4: Midnight High-Risk MCC',
    SUM(r4_midnight_highrisk_mcc),
    SUM(CASE WHEN r4_midnight_highrisk_mcc = 1 AND is_fraud_label = 1 THEN 1 ELSE 0 END),
    SUM(CASE WHEN r4_midnight_highrisk_mcc = 1 AND is_fraud_label = 0 THEN 1 ELSE 0 END),
    ROUND(SUM(CASE WHEN r4_midnight_highrisk_mcc = 1 AND is_fraud_label = 1 THEN 1 ELSE 0 END) / NULLIF(SUM(r4_midnight_highrisk_mcc), 0) * 100, 2),
    ROUND(SUM(CASE WHEN r4_midnight_highrisk_mcc = 1 AND is_fraud_label = 1 THEN 1 ELSE 0 END) / NULLIF(SUM(is_fraud_label), 0) * 100, 2)
FROM FACT_TRANSACTIONS;

-- 4. Hourly & Midnight Window Trend View
CREATE OR REPLACE VIEW VW_PBI_HOURLY_PATTERN AS
SELECT
    txn_hour,
    is_midnight_window,
    COUNT(*)                         AS total_txns,
    SUM(is_fraud_label)              AS labelled_fraud_txns,
    SUM(is_flagged_any)              AS flagged_txns,
    ROUND(AVG(is_fraud_label) * 100, 2) AS fraud_rate_pct,
    ROUND(SUM(amount_inr), 2)        AS total_spend_inr
FROM FACT_TRANSACTIONS
GROUP BY txn_hour, is_midnight_window;

-- 5. Merchant Category & Channel Risk Matrix View
CREATE OR REPLACE VIEW VW_PBI_MERCHANT_RISK AS
SELECT
    m.merchant_category,
    f.channel,
    m.is_high_risk_mcc,
    COUNT(*)                            AS total_txns,
    ROUND(SUM(f.amount_inr), 2)         AS total_spend_inr,
    SUM(f.is_fraud_label)               AS fraud_txns,
    SUM(f.is_flagged_any)               AS flagged_txns,
    ROUND(AVG(f.is_fraud_label) * 100, 2) AS fraud_rate_pct,
    ROUND(AVG(f.risk_score), 1)         AS avg_risk_score
FROM FACT_TRANSACTIONS f
JOIN DIM_MERCHANT m ON f.merchant_id = m.merchant_id
GROUP BY m.merchant_category, f.channel, m.is_high_risk_mcc;
