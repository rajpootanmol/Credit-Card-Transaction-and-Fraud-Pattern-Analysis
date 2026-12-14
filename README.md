# Project 7: Credit Card Transaction & Fraud Pattern Analysis

**Domain:** Banking & Finance (Data Analyst / Cyber Analyst Track)  
**Tech Stack:** Python (`pandas`, `numpy`, `matplotlib`, `seaborn`) &bull; Oracle SQL (Window Functions & Star Schema) &bull; Power BI (DAX & Interactive Drill-Down)

---

## Executive Summary
An industry-grade end-to-end fraud analytics pipeline built to detect fraudulent credit card activity under severe class imbalance (`1.753%` fraud rate). The system cleans noisy raw feeds, applies **4 deterministic fraud rules** (including midnight-safe rolling velocity checks), reconciles rule flags against labelled fraud in both **Python** and **Oracle SQL**, and feeds a **Power BI** investigation dashboard.

### Verified Benchmark Results
| Metric | Value |
|---|---|
| Raw -> Clean Transactions | `24,844` -> `24,751` (`93` invalid/duplicate rows quarantined) |
| Total Clean Spend | `₹11,74,98,828.34` (`₹11.75 Cr`) |
| Labelled Fraud Cases | `434` (`1.753%`) |
| Rule-Engine Flagged Alerts | `858` (`3.467%`) |
| Confusion Matrix | `TP = 328` \| `FP = 530` \| `TN = 23,787` \| `FN = 106` |
| **Precision / Recall / F1** | **38.23%** / **75.58%** / **50.77%** |
| **Fraud Value Captured** | **95.02%** (`₹1.70 Cr` of `₹1.79 Cr` total fraud exposure) |
| **Midnight Fraud Rate (`00:00–04:59`)** | **22.68%** vs. `1.08%` daytime (~21x risk) |

---

## Repository Structure
```text
credit-card-fraud-pattern-analysis/
├── README.md
├── data/
│   ├── generate_raw_dataset.py       # Deterministic raw dataset + dirty test-case generator
│   ├── raw/                          # Raw CSV feeds (cards, merchants, transactions)
│   └── processed/                    # Clean star-schema CSVs + DQ audit log
├── src/
│   ├── clean_and_score.py            # Cleaning, 4-rule scoring, metrics & chart generation
│   ├── verify_reconciliation.py      # Automated test cases (imbalance, duplicates, midnight, SQL parity)
│   └── build_dashboard_preview.py    # Generates standalone interactive HTML dashboard preview
├── notebooks/
│   └── 01_eda_and_fraud_analysis.ipynb
├── sql/
│   ├── 01_ddl_schema.sql             # Oracle Star-Schema DDL (PK, FK, CHECK, Indexes)
│   ├── 02_load_data.sql              # Post-load reconciliation & orphan checks
│   ├── credit_card_txns.ctl          # Oracle SQL*Loader control file
│   ├── 03_fraud_velocity_and_rules.sql # Window functions (RANGE 15m, LAG, AVG/STDDEV)
│   └── 04_views_for_powerbi.sql      # Power BI reporting views
├── powerbi/
│   ├── dax_measures.dax              # Complete DAX measures library
│   └── powerbi_build_guide.md        # Step-by-step .pbix build, slicers & drill-down guide
├── dashboard_preview/
│   └── index.html                    # Zero-dependency interactive browser dashboard preview
├── docs/
│   ├── problem_statement_and_kpis.md
│   ├── er_star_schema.md
│   ├── data_quality_report.md
│   ├── insights_summary.md
│   └── demo_video_script.md
└── reports/
    ├── metrics_summary.json
    └── figures/                      # 5 analytical charts (.png)
```

---

## Quick Start (Reproduce Locally)
```bash
# 1. Generate raw dataset with embedded fraud patterns & dirty test cases
python3 data/generate_raw_dataset.py

# 2. Run cleaning, 4-rule scoring, star-schema export & figure generation
python3 src/clean_and_score.py

# 3. Run automated verification & SQL window reconciliation tests
python3 src/verify_reconciliation.py

# 4. Build interactive HTML dashboard preview (open dashboard_preview/index.html in browser)
python3 src/build_dashboard_preview.py
```

---

## Oracle SQL & Power BI Setup
1. **Oracle SQL:** Run `sql/01_ddl_schema.sql`, load CSVs from `data/processed/` via SQL*Loader (`sql/credit_card_txns.ctl`) or SQL Developer, then execute `sql/02_load_data.sql`, `sql/03_fraud_velocity_and_rules.sql`, and `sql/04_views_for_powerbi.sql`.
2. **Power BI Desktop (`.pbix`):** Follow `powerbi/powerbi_build_guide.md` and paste measures from `powerbi/dax_measures.dax`. You can preview the exact dashboard layout immediately via `dashboard_preview/index.html`.
