-- ============================================================================
-- Project 7: Credit Card Transaction and Fraud Pattern Analysis
-- Script 01: Oracle Star-Schema DDL (Oracle 19c / 21c / 23c compatible)
-- ============================================================================

-- Drop tables in dependency order for idempotent re-runs
BEGIN
    FOR t IN (
        SELECT table_name FROM user_tables
        WHERE table_name IN (
            'FACT_TRANSACTIONS', 'DQ_AUDIT_LOG',
            'DIM_DATE', 'DIM_MERCHANT', 'DIM_CARD'
        )
    ) LOOP
        EXECUTE IMMEDIATE 'DROP TABLE ' || t.table_name || ' CASCADE CONSTRAINTS PURGE';
    END LOOP;
END;
/

-- 1. Dimension: Cardholder & Card Master
CREATE TABLE DIM_CARD (
    card_id           VARCHAR2(20)   CONSTRAINT pk_dim_card PRIMARY KEY,
    customer_id       VARCHAR2(20)   NOT NULL,
    card_network      VARCHAR2(20)   NOT NULL CONSTRAINT chk_card_net CHECK (card_network IN ('VISA', 'MASTERCARD', 'RUPAY')),
    card_tier         VARCHAR2(20)   NOT NULL CONSTRAINT chk_card_tier CHECK (card_tier IN ('CLASSIC', 'GOLD', 'PLATINUM', 'SIGNATURE')),
    credit_limit_inr  NUMBER(12, 2)  NOT NULL CONSTRAINT chk_credit_lim CHECK (credit_limit_inr > 0),
    home_country      CHAR(2)        NOT NULL,
    age_group         VARCHAR2(10)   NOT NULL
);

-- 2. Dimension: Merchant Master
CREATE TABLE DIM_MERCHANT (
    merchant_id        VARCHAR2(20)  CONSTRAINT pk_dim_merchant PRIMARY KEY,
    merchant_name      VARCHAR2(100) NOT NULL,
    merchant_category  VARCHAR2(50)  NOT NULL,
    merchant_country   CHAR(2)       NOT NULL,
    is_high_risk_mcc   NUMBER(1)     DEFAULT 0 NOT NULL CONSTRAINT chk_hr_mcc CHECK (is_high_risk_mcc IN (0, 1))
);

-- 3. Dimension: Calendar Date
CREATE TABLE DIM_DATE (
    date_key     NUMBER(8)     CONSTRAINT pk_dim_date PRIMARY KEY,
    full_date    DATE          NOT NULL,
    year_num     NUMBER(4)     NOT NULL,
    month_num    NUMBER(2)     NOT NULL,
    month_name   VARCHAR2(15)  NOT NULL,
    day_of_week  VARCHAR2(15)  NOT NULL,
    is_weekend   NUMBER(1)     NOT NULL CONSTRAINT chk_weekend CHECK (is_weekend IN (0, 1))
);

-- 4. Fact: Cleaned & Scored Credit Card Transactions
CREATE TABLE FACT_TRANSACTIONS (
    transaction_id          VARCHAR2(20)   CONSTRAINT pk_fact_txn PRIMARY KEY,
    date_key                NUMBER(8)      NOT NULL CONSTRAINT fk_txn_date REFERENCES DIM_DATE(date_key),
    card_id                 VARCHAR2(20)   NOT NULL CONSTRAINT fk_txn_card REFERENCES DIM_CARD(card_id),
    merchant_id             VARCHAR2(20)   NOT NULL CONSTRAINT fk_txn_merch REFERENCES DIM_MERCHANT(merchant_id),
    txn_timestamp           TIMESTAMP      NOT NULL,
    txn_hour                NUMBER(2)      NOT NULL CONSTRAINT chk_txn_hr CHECK (txn_hour BETWEEN 0 AND 23),
    amount_inr              NUMBER(12, 2)  NOT NULL CONSTRAINT chk_amt_pos CHECK (amount_inr > 0),
    channel                 VARCHAR2(20)   NOT NULL CONSTRAINT chk_channel CHECK (channel IN ('POS', 'ONLINE_CNP', 'CONTACTLESS', 'ATM')),
    device_id               VARCHAR2(40)   NOT NULL,
    is_international        NUMBER(1)      NOT NULL CONSTRAINT chk_intl CHECK (is_international IN (0, 1)),
    is_midnight_window      NUMBER(1)      NOT NULL CONSTRAINT chk_mid CHECK (is_midnight_window IN (0, 1)),
    txns_in_15min_window    NUMBER(5)      NOT NULL,
    pct_credit_limit        NUMBER(8, 4)   NOT NULL,
    r1_velocity_burst       NUMBER(1)      NOT NULL CONSTRAINT chk_r1 CHECK (r1_velocity_burst IN (0, 1)),
    r2_amount_outlier       NUMBER(1)      NOT NULL CONSTRAINT chk_r2 CHECK (r2_amount_outlier IN (0, 1)),
    r3_impossible_geo       NUMBER(1)      NOT NULL CONSTRAINT chk_r3 CHECK (r3_impossible_geo IN (0, 1)),
    r4_midnight_highrisk_mcc NUMBER(1)     NOT NULL CONSTRAINT chk_r4 CHECK (r4_midnight_highrisk_mcc IN (0, 1)),
    rules_triggered_count   NUMBER(2)      NOT NULL,
    risk_score              NUMBER(3)      NOT NULL CONSTRAINT chk_score CHECK (risk_score BETWEEN 0 AND 100),
    risk_tier               VARCHAR2(12)   NOT NULL CONSTRAINT chk_tier CHECK (risk_tier IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    is_flagged_any          NUMBER(1)      NOT NULL CONSTRAINT chk_flag CHECK (is_flagged_any IN (0, 1)),
    is_fraud_label          NUMBER(1)      NOT NULL CONSTRAINT chk_label CHECK (is_fraud_label IN (0, 1))
);

-- 5. Data Quality Audit Log
CREATE TABLE DQ_AUDIT_LOG (
    audit_id          NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    check_name        VARCHAR2(100) NOT NULL,
    records_affected  NUMBER(10)    NOT NULL,
    action_taken      VARCHAR2(250) NOT NULL,
    severity          VARCHAR2(10)  NOT NULL,
    logged_at         TIMESTAMP     DEFAULT SYSTIMESTAMP NOT NULL
);

-- Performance Indexes for Window Velocity & Power BI Slicers
CREATE INDEX idx_fact_card_ts     ON FACT_TRANSACTIONS (card_id, txn_timestamp);
CREATE INDEX idx_fact_date_key    ON FACT_TRANSACTIONS (date_key);
CREATE INDEX idx_fact_merchant    ON FACT_TRANSACTIONS (merchant_id);
CREATE INDEX idx_fact_risk_label  ON FACT_TRANSACTIONS (is_flagged_any, is_fraud_label, risk_tier);
