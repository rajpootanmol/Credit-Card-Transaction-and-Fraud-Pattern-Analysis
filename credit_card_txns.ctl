-- ============================================================================
-- SQL*Loader Control File for FACT_TRANSACTIONS
-- Usage: sqlldr userid=user/pass@orclpdb control=sql/credit_card_txns.ctl log=load_fact.log bad=bad_fact.bad
-- ============================================================================
OPTIONS (SKIP=1, DIRECT=FALSE, ERRORS=50)
LOAD DATA
INFILE '../data/processed/fact_transactions_clean.csv'
BADFILE 'bad_fact.bad'
DISCARDFILE 'discard_fact.dsc'
TRUNCATE
INTO TABLE FACT_TRANSACTIONS
FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '"'
TRAILING NULLCOLS
(
    transaction_id           CHAR(20),
    date_key                 INTEGER EXTERNAL,
    card_id                  CHAR(20),
    merchant_id              CHAR(20),
    txn_timestamp            TIMESTAMP "YYYY-MM-DD HH24:MI:SS",
    txn_hour                 INTEGER EXTERNAL,
    amount_inr               DECIMAL EXTERNAL,
    channel                  CHAR(20),
    device_id                CHAR(40),
    is_international         INTEGER EXTERNAL,
    is_midnight_window       INTEGER EXTERNAL,
    txns_in_15min_window     INTEGER EXTERNAL,
    pct_credit_limit         DECIMAL EXTERNAL,
    r1_velocity_burst        INTEGER EXTERNAL,
    r2_amount_outlier        INTEGER EXTERNAL,
    r3_impossible_geo        INTEGER EXTERNAL,
    r4_midnight_highrisk_mcc INTEGER EXTERNAL,
    rules_triggered_count    INTEGER EXTERNAL,
    risk_score               INTEGER EXTERNAL,
    risk_tier                CHAR(12),
    is_flagged_any           INTEGER EXTERNAL,
    is_fraud_label           INTEGER EXTERNAL
)
