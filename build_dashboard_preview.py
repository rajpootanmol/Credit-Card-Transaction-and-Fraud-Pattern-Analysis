"""Generate a self-contained interactive HTML dashboard preview (zero external deps).

Embeds real aggregated records + flagged transactions from processed CSVs so
the dashboard opens in any browser via file:// with interactive slicers and drill-down.
"""

from __future__ import annotations

import json
from pathlib import Path
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROC_DIR = PROJECT_ROOT / "data" / "processed"
OUT_DIR = PROJECT_ROOT / "dashboard_preview"


def main() -> None:
    fact = pd.read_csv(PROC_DIR / "fact_transactions_clean.csv")
    cards = pd.read_csv(PROC_DIR / "dim_card.csv")
    merch = pd.read_csv(PROC_DIR / "dim_merchant.csv")
    dates = pd.read_csv(PROC_DIR / "dim_date.csv")

    df = (
        fact.merge(cards[["card_id", "card_tier", "card_network", "home_country"]], on="card_id", how="left")
        .merge(merch[["merchant_id", "merchant_category", "merchant_country"]], on="merchant_id", how="left")
        .merge(dates[["date_key", "month_name"]], on="date_key", how="left")
    )

    # Compact per-slice aggregation table so slicers recalculate KPIs & charts dynamically in browser!
    agg_cols = ["month_name", "channel", "merchant_category", "risk_tier"]
    summary = (
        df.assign(
            tp=((df["is_fraud_label"] == 1) & (df["is_flagged_any"] == 1)).astype(int),
            fp=((df["is_fraud_label"] == 0) & (df["is_flagged_any"] == 1)).astype(int),
            tn=((df["is_fraud_label"] == 0) & (df["is_flagged_any"] == 0)).astype(int),
            fn=((df["is_fraud_label"] == 1) & (df["is_flagged_any"] == 0)).astype(int),
            fraud_amt=df["amount_inr"].where(df["is_fraud_label"] == 1, 0.0),
            captured_amt=df["amount_inr"].where((df["is_fraud_label"] == 1) & (df["is_flagged_any"] == 1), 0.0),
        )
        .groupby(agg_cols, as_index=False)
        .agg(
            txns=("transaction_id", "count"),
            spend=("amount_inr", "sum"),
            fraud=("is_fraud_label", "sum"),
            flagged=("is_flagged_any", "sum"),
            tp=("tp", "sum"),
            fp=("fp", "sum"),
            tn=("tn", "sum"),
            fn=("fn", "sum"),
            fraud_amt=("fraud_amt", "sum"),
            captured_amt=("captured_amt", "sum"),
            r1=("r1_velocity_burst", "sum"),
            r2=("r2_amount_outlier", "sum"),
            r3=("r3_impossible_geo", "sum"),
            r4=("r4_midnight_highrisk_mcc", "sum"),
        )
    )

    hourly = (
        df.groupby(["txn_hour", "month_name", "channel"], as_index=False)
        .agg(txns=("transaction_id", "count"), fraud=("is_fraud_label", "sum"), flagged=("is_flagged_any", "sum"))
    )

    flagged_sample = (
        df[df["is_flagged_any"] == 1]
        .sort_values(["risk_score", "amount_inr"], ascending=[False, False])
        .head(120)[
            [
                "transaction_id", "txn_timestamp", "month_name", "card_id", "card_tier",
                "merchant_category", "merchant_country", "channel", "amount_inr",
                "txns_in_15min_window", "risk_score", "risk_tier", "is_fraud_label",
                "r1_velocity_burst", "r2_amount_outlier", "r3_impossible_geo", "r4_midnight_highrisk_mcc",
            ]
        ]
    )

    payload = {
        "summary": summary.round(2).to_dict(orient="records"),
        "hourly": hourly.to_dict(orient="records"),
        "flagged": flagged_sample.to_dict(orient="records"),
    }

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Credit Card Fraud Pattern Analysis — Power BI Prototype Dashboard</title>
<style>
  :root {{
    --bg: #0f172a; --card: #1e293b; --border: #334155;
    --text: #f8fafc; --muted: #94a3b8; --blue: #38bdf8;
    --red: #f87171; --green: #4ade80; --amber: #fbbf24;
  }}
  * {{ box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
  body {{ margin: 0; background: var(--bg); color: var(--text); padding: 20px; }}
  .header {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; margin-bottom: 18px; border-bottom: 1px solid var(--border); padding-bottom: 14px; }}
  .header h1 {{ margin: 0; font-size: 20px; }}
  .header p {{ margin: 4px 0 0; color: var(--muted); font-size: 13px; }}
  .badge {{ background: #1d4ed8; color: #dbeafe; padding: 5px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; }}
  .slicers {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-bottom: 18px; background: var(--card); padding: 14px; border-radius: 10px; border: 1px solid var(--border); }}
  .slicer label {{ display: block; font-size: 11px; text-transform: uppercase; color: var(--muted); margin-bottom: 5px; letter-spacing: 0.05em; }}
  .slicer select {{ width: 100%; background: #0f172a; color: var(--text); border: 1px solid var(--border); padding: 8px; border-radius: 6px; font-size: 13px; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin-bottom: 18px; }}
  .kpi {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 14px; }}
  .kpi .lbl {{ font-size: 11px; color: var(--muted); text-transform: uppercase; }}
  .kpi .val {{ font-size: 22px; font-weight: 700; margin-top: 6px; }}
  .kpi .sub {{ font-size: 12px; color: var(--muted); margin-top: 4px; }}
  .grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap: 16px; margin-bottom: 18px; }}
  .panel {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 16px; }}
  .panel h3 {{ margin: 0 0 12px; font-size: 14px; color: #e2e8f0; }}
  .bar-row {{ display: flex; align-items: center; gap: 10px; margin-bottom: 8px; font-size: 12px; }}
  .bar-label {{ width: 165px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: #cbd5e1; }}
  .bar-track {{ flex: 1; background: #0f172a; height: 14px; border-radius: 4px; overflow: hidden; display: flex; }}
  .bar-fill {{ height: 100%; }}
  .bar-val {{ width: 75px; text-align: right; color: var(--muted); font-variant-numeric: tabular-nums; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; }}
  th, td {{ padding: 8px 10px; border-bottom: 1px solid var(--border); text-align: left; }}
  th {{ color: var(--muted); font-weight: 600; position: sticky; top: 0; background: var(--card); }}
  .table-wrap {{ max-height: 320px; overflow: auto; }}
  .pill {{ padding: 2px 7px; border-radius: 4px; font-size: 11px; font-weight: 600; }}
  .CRITICAL {{ background: #7f1d1d; color: #fecaca; }}
  .HIGH {{ background: #7c2d12; color: #fed7aa; }}
  .MEDIUM {{ background: #713f12; color: #fef08a; }}
  .LOW {{ background: #1e3a8a; color: #bfdbfe; }}
  .tp {{ color: var(--green); font-weight: 600; }}
  .fp {{ color: var(--amber); font-weight: 600; }}
  svg {{ width: 100%; height: 220px; display: block; }}
</style>
</head>
<body>
  <div class="header">
    <div>
      <h1>Credit Card Transaction &amp; Fraud Pattern Analysis</h1>
      <p>Interactive Power BI Prototype Preview &bull; Python + Oracle SQL Star Schema + 4-Rule Velocity Engine</p>
    </div>
    <span class="badge">Project 7 &bull; HCLTech Data/Cyber Analyst</span>
  </div>

  <div class="slicers">
    <div class="slicer"><label>Month</label><select id="fMonth"><option value="ALL">All Months</option></select></div>
    <div class="slicer"><label>Channel</label><select id="fChannel"><option value="ALL">All Channels</option></select></div>
    <div class="slicer"><label>Merchant Category</label><select id="fCategory"><option value="ALL">All Categories</option></select></div>
    <div class="slicer"><label>Risk Tier</label><select id="fTier"><option value="ALL">All Tiers</option></select></div>
  </div>

  <div class="kpis" id="kpiRow"></div>

  <div class="grid-2">
    <div class="panel">
      <h3>Hourly Fraud Rate (%) &mdash; Midnight Risk Window (00:00&ndash;04:59)</h3>
      <svg id="hourlyChart" viewBox="0 0 600 220"></svg>
    </div>
    <div class="panel">
      <h3>Rule Triggers &amp; Flagged vs. Labelled Fraud by Category</h3>
      <div id="categoryBars"></div>
    </div>
  </div>

  <div class="grid-2">
    <div class="panel">
      <h3>4-Rule Engine Trigger Breakdown</h3>
      <div id="ruleBars"></div>
    </div>
    <div class="panel">
      <h3>Confusion Matrix (Rule Engine vs. Labelled Fraud)</h3>
      <div id="cmBox"></div>
    </div>
  </div>

  <div class="panel">
    <h3>Flagged Transaction Investigator (Top Alerts Matching Active Slicers)</h3>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Txn ID</th><th>Timestamp</th><th>Card ID</th><th>Category</th>
            <th>Channel</th><th>Amount (INR)</th><th>15m Vel</th><th>Risk Score</th>
            <th>Tier</th><th>Rules</th><th>Actual Label</th>
          </tr>
        </thead>
        <tbody id="alertRows"></tbody>
      </table>
    </div>
  </div>

<script>
const DATA = {json.dumps(payload)};

function populateSelect(id, values) {{
  const sel = document.getElementById(id);
  [...new Set(values)].sort().forEach(v => {{
    const opt = document.createElement("option");
    opt.value = v; opt.textContent = v;
    sel.appendChild(opt);
  }});
}}

populateSelect("fMonth", DATA.summary.map(r => r.month_name));
populateSelect("fChannel", DATA.summary.map(r => r.channel));
populateSelect("fCategory", DATA.summary.map(r => r.merchant_category));
populateSelect("fTier", ["CRITICAL", "HIGH", "MEDIUM", "LOW"]);

function fmtINR(n) {{
  if (n >= 1e7) return "₹" + (n / 1e7).toFixed(2) + " Cr";
  if (n >= 1e5) return "₹" + (n / 1e5).toFixed(2) + " L";
  return "₹" + Math.round(n).toLocaleString("en-IN");
}}

function render() {{
  const m = document.getElementById("fMonth").value;
  const ch = document.getElementById("fChannel").value;
  const cat = document.getElementById("fCategory").value;
  const tier = document.getElementById("fTier").value;

  const rows = DATA.summary.filter(r =>
    (m === "ALL" || r.month_name === m) &&
    (ch === "ALL" || r.channel === ch) &&
    (cat === "ALL" || r.merchant_category === cat) &&
    (tier === "ALL" || r.risk_tier === tier)
  );

  const tot = rows.reduce((a, r) => ({{
    txns: a.txns + r.txns, spend: a.spend + r.spend, fraud: a.fraud + r.fraud,
    flagged: a.flagged + r.flagged, tp: a.tp + r.tp, fp: a.fp + r.fp,
    tn: a.tn + r.tn, fn: a.fn + r.fn, fraud_amt: a.fraud_amt + r.fraud_amt,
    captured_amt: a.captured_amt + r.captured_amt,
    r1: a.r1 + r.r1, r2: a.r2 + r.r2, r3: a.r3 + r.r3, r4: a.r4 + r.r4
  }}), {{txns:0,spend:0,fraud:0,flagged:0,tp:0,fp:0,tn:0,fn:0,fraud_amt:0,captured_amt:0,r1:0,r2:0,r3:0,r4:0}});

  const prec = (tot.tp + tot.fp) ? (tot.tp / (tot.tp + tot.fp) * 100) : 0;
  const rec = (tot.tp + tot.fn) ? (tot.tp / (tot.tp + tot.fn) * 100) : 0;
  const valCap = tot.fraud_amt ? (tot.captured_amt / tot.fraud_amt * 100) : 0;

  document.getElementById("kpiRow").innerHTML = `
    <div class="kpi"><div class="lbl">Total Transactions</div><div class="val">${{tot.txns.toLocaleString()}}</div><div class="sub">Spend: ${{fmtINR(tot.spend)}}</div></div>
    <div class="kpi"><div class="lbl">Labelled Fraud</div><div class="val" style="color:var(--red)">${{tot.fraud.toLocaleString()}}</div><div class="sub">${{tot.txns ? (tot.fraud/tot.txns*100).toFixed(2) : "0.00"}}% base rate</div></div>
    <div class="kpi"><div class="lbl">Flagged Alerts</div><div class="val" style="color:var(--blue)">${{tot.flagged.toLocaleString()}}</div><div class="sub">${{tot.txns ? (tot.flagged/tot.txns*100).toFixed(2) : "0.00"}}% alert rate</div></div>
    <div class="kpi"><div class="lbl">Precision</div><div class="val" style="color:var(--amber)">${{prec.toFixed(1)}}%</div><div class="sub">TP ${{tot.tp}} / Flagged ${{tot.flagged}}</div></div>
    <div class="kpi"><div class="lbl">Recall (Detection)</div><div class="val" style="color:var(--green)">${{rec.toFixed(1)}}%</div><div class="sub">TP ${{tot.tp}} / Fraud ${{tot.fraud}}</div></div>
    <div class="kpi"><div class="lbl">Fraud Value Captured</div><div class="val" style="color:var(--green)">${{valCap.toFixed(1)}}%</div><div class="sub">${{fmtINR(tot.captured_amt)}} saved</div></div>
  `;

  // Category bars
  const byCat = {{}};
  rows.forEach(r => {{
    if (!byCat[r.merchant_category]) byCat[r.merchant_category] = {{txns:0, fraud:0, flagged:0}};
    byCat[r.merchant_category].txns += r.txns;
    byCat[r.merchant_category].fraud += r.fraud;
    byCat[r.merchant_category].flagged += r.flagged;
  }});
  const catList = Object.entries(byCat).map(([k, v]) => ({{
    cat: k, fraudRate: v.txns ? v.fraud / v.txns * 100 : 0, flagged: v.flagged, fraud: v.fraud
  }})).sort((a, b) => b.fraudRate - a.fraudRate);
  const maxRate = Math.max(1, ...catList.map(c => c.fraudRate));
  document.getElementById("categoryBars").innerHTML = catList.map(c => `
    <div class="bar-row">
      <div class="bar-label" title="${{c.cat}}">${{c.cat}}</div>
      <div class="bar-track"><div class="bar-fill" style="width:${{(c.fraudRate/maxRate*100).toFixed(1)}}%;background:var(--red)"></div></div>
      <div class="bar-val">${{c.fraudRate.toFixed(1)}}% (${{c.fraud}})</div>
    </div>
  `).join("");

  // Rule bars
  const rules = [
    {{name: "R1: 15-Min Velocity (>=3)", val: tot.r1, color: "#38bdf8"}},
    {{name: "R2: Amount Outlier (Z>3 / >=40%)", val: tot.r2, color: "#fbbf24"}},
    {{name: "R3: Impossible Geo Travel", val: tot.r3, color: "#a78bfa"}},
    {{name: "R4: Midnight High-Risk MCC", val: tot.r4, color: "#f87171"}}
  ];
  const maxR = Math.max(1, ...rules.map(r => r.val));
  document.getElementById("ruleBars").innerHTML = rules.map(r => `
    <div class="bar-row">
      <div class="bar-label">${{r.name}}</div>
      <div class="bar-track"><div class="bar-fill" style="width:${{(r.val/maxR*100).toFixed(1)}}%;background:${{r.color}}"></div></div>
      <div class="bar-val">${{r.val.toLocaleString()}} flags</div>
    </div>
  `).join("");

  // Confusion Matrix
  document.getElementById("cmBox").innerHTML = `
    <table>
      <tr><th></th><th>Not Flagged (0)</th><th>Flagged (1)</th></tr>
      <tr><th>Legitimate (0)</th><td style="color:#94a3b8">${{tot.tn.toLocaleString()}} (TN)</td><td class="fp">${{tot.fp.toLocaleString()}} (FP)</td></tr>
      <tr><th>Labelled Fraud (1)</th><td style="color:var(--red)">${{tot.fn.toLocaleString()}} (FN)</td><td class="tp">${{tot.tp.toLocaleString()}} (TP)</td></tr>
    </table>
  `;

  // Hourly SVG chart
  const hrAgg = Array.from({{length: 24}}, (_, h) => ({{h, txns:0, fraud:0}}));
  DATA.hourly.filter(r => (m === "ALL" || r.month_name === m) && (ch === "ALL" || r.channel === ch))
    .forEach(r => {{ hrAgg[r.txn_hour].txns += r.txns; hrAgg[r.txn_hour].fraud += r.fraud; }});
  const rates = hrAgg.map(x => x.txns ? x.fraud / x.txns * 100 : 0);
  const maxHr = Math.max(5, ...rates);
  const pts = rates.map((val, i) => `${{30 + i * 24}},${{190 - (val / maxHr) * 160}}`).join(" ");
  document.getElementById("hourlyChart").innerHTML = `
    <rect x="24" y="15" width="114" height="175" fill="rgba(248,113,113,0.12)" />
    <text x="32" y="30" fill="#fca5a5" font-size="10">Midnight Window</text>
    <polyline fill="none" stroke="#f87171" stroke-width="2.5" points="${{pts}}" />
    ${{rates.map((val, i) => `<circle cx="${{30 + i * 24}}" cy="${{190 - (val / maxHr) * 160}}" r="3" fill="#f87171" />`).join("")}}
    ${{hrAgg.filter((_, i) => i % 3 === 0).map(x => `<text x="${{25 + x.h * 24}}" y="208" fill="#94a3b8" font-size="10">${{String(x.h).padStart(2,'0')}}h</text>`).join("")}}
    <text x="4" y="25" fill="#94a3b8" font-size="10">${{maxHr.toFixed(0)}}%</text>
    <text x="4" y="192" fill="#94a3b8" font-size="10">0%</text>
  `;

  // Flagged transactions table
  const alertFiltered = DATA.flagged.filter(r =>
    (m === "ALL" || r.month_name === m) &&
    (ch === "ALL" || r.channel === ch) &&
    (cat === "ALL" || r.merchant_category === cat) &&
    (tier === "ALL" || r.risk_tier === tier)
  ).slice(0, 50);

  document.getElementById("alertRows").innerHTML = alertFiltered.map(r => {{
    const rulesHit = [
      r.r1_velocity_burst ? "R1" : "",
      r.r2_amount_outlier ? "R2" : "",
      r.r3_impossible_geo ? "R3" : "",
      r.r4_midnight_highrisk_mcc ? "R4" : ""
    ].filter(Boolean).join(", ");
    return `<tr>
      <td>${{r.transaction_id}}</td>
      <td>${{r.txn_timestamp}}</td>
      <td>${{r.card_id}}</td>
      <td>${{r.merchant_category}}</td>
      <td>${{r.channel}}</td>
      <td>₹${{Number(r.amount_inr).toLocaleString("en-IN")}}</td>
      <td>${{r.txns_in_15min_window}}</td>
      <td><strong>${{r.risk_score}}</strong></td>
      <td><span class="pill ${{r.risk_tier}}">${{r.risk_tier}}</span></td>
      <td>${{rulesHit}}</td>
      <td class="${{r.is_fraud_label ? 'tp' : 'fp'}}">${{r.is_fraud_label ? 'Fraud (TP)' : 'Legit (FP)'}}</td>
    </tr>`;
  }}).join("");
}}

["fMonth", "fChannel", "fCategory", "fTier"].forEach(id =>
  document.getElementById(id).addEventListener("change", render)
);
render();
</script>
</body>
</html>
"""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_file = OUT_DIR / "index.html"
    out_file.write_text(html, encoding="utf-8")
    print(f"Generated interactive dashboard preview: {out_file}")


if __name__ == "__main__":
    main()
