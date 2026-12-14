-- ============================================================================
-- Project 7: Credit Card Transaction and Fraud Pattern Analysis
-- Script 02: Data Load & Post-Load Reconciliation Checks (Oracle SQL)
-- ============================================================================
-- Recommended Load Order (respecting Foreign Key constraints):
--   1. DIM_CARD          (from data/processed/dim_card.csv)
--   2. DIM_MERCHANT      (from data/processed/dim_merchant.csv)
--   3. DIM_DATE          (from data/processed/dim_date.csv)
--   4. FACT_TRANSACTIONS (from data/processed/fact_transactions_clean.csv)
--   5. DQ_AUDIT_LOG      (from data/processed/dq_audit_log.csv)
--
-- Note: You can load CSVs via SQL*Loader (see credit_card_txns.ctl) OR
-- Oracle SQL Developer Import Data Wizard. Below are post-load verification
-- and staging MERGE templates.
-- ============================================================================

-- Post-load row count & total spend reconciliation
SELECT 'DIM_CARD'          AS table_name, COUNT(*) AS row_count FROM DIM_CARD
UNION ALL
SELECT 'DIM_MERCHANT'      AS table_name, COUNT(*) AS row_count FROM DIM_MERCHANT
UNION ALL
SELECT 'DIM_DATE'          AS table_name, COUNT(*) AS row_count FROM DIM_DATE
UNION ALL
SELECT 'FACT_TRANSACTIONS' AS table_name, COUNT(*) AS row_count FROM FACT_TRANSACTIONS
UNION ALL
SELECT 'DQ_AUDIT_LOG'      AS table_name, COUNT(*) AS row_count FROM DQ_AUDIT_LOG;

-- Verify financial totals and referential integrity (expect 0 orphan rows)
SELECT
    COUNT(*)                                       AS total_clean_txns,
    ROUND(SUM(f.amount_inr), 2)                    AS total_spend_inr,
    SUM(f.is_fraud_label)                          AS labelled_fraud_count,
    SUM(f.is_flagged_any)                          AS flagged_count,
    SUM(CASE WHEN c.card_id IS NULL THEN 1 ELSE 0 END)     AS orphan_cards,
    SUM(CASE WHEN m.merchant_id IS NULL THEN 1 ELSE 0 END) AS orphan_merchants,
    SUM(CASE WHEN d.date_key IS NULL THEN 1 ELSE 0 END)    AS orphan_dates
FROM FACT_TRANSACTIONS f
LEFT JOIN DIM_CARD     c ON f.card_id = c.card_id
LEFT JOIN DIM_MERCHANT m ON f.merchant_id = m.merchant_id
LEFT JOIN DIM_DATE     d ON f.date_key = d.date_key;

