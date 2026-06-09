"""
Bond Analytics Platform v2
===========================
Multi-transaction bonds + persistent portfolio history.
Run: streamlit run app.py
"""

import streamlit as st
import sys, os
sys.path.insert(0, os.path.dirname(__file__))

st.set_page_config(page_title="Bond Analytics Platform", page_icon="🏦", layout="wide",
                   initial_sidebar_state="expanded")

# ── CSS ────────────────────────────────────────────────────────────────────────
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
html,body,[class*="css"]{font-family:'Inter',sans-serif;}
#MainMenu,footer,header{visibility:hidden;}
.banner{background:linear-gradient(135deg,#1F4E79 0%,#2E75B6 100%);color:white;
  padding:1.2rem 1.8rem;border-radius:12px;margin-bottom:1.4rem;display:flex;align-items:center;gap:1rem;}
.banner h1{margin:0;font-size:1.45rem;font-weight:700;color:white;}
.banner p{margin:0;font-size:0.83rem;opacity:.85;}
.sec{font-size:.72rem;font-weight:700;letter-spacing:.08em;text-transform:uppercase;
  color:#2E75B6;border-bottom:2px solid #D6E4F0;padding-bottom:4px;margin:1rem 0 .7rem;}
.kcard{background:#F7FAFF;border:1px solid #D6E4F0;border-radius:10px;padding:.85rem 1rem;text-align:center;}
.kcard .v{font-size:1.45rem;font-weight:700;color:#1F4E79;}
.kcard .l{font-size:.75rem;color:#888;margin-top:2px;}
.badge{display:inline-block;padding:2px 10px;border-radius:20px;font-size:.74rem;font-weight:700;}
.disc{background:#FDECEA;color:#B71C1C;} .prem{background:#E8F5E9;color:#1B5E20;}
.par{background:#E3F2FD;color:#0D47A1;}
.bond-card{background:white;border:1px solid #D6E4F0;border-radius:10px;padding:1rem 1.2rem;
  margin-bottom:.6rem;cursor:pointer;transition:all .15s;}
.bond-card:hover{border-color:#2E75B6;box-shadow:0 2px 10px rgba(46,117,182,.12);}
.tx-buy{background:#D6E4F0;border-left:3px solid #2E75B6;border-radius:6px;padding:.5rem .8rem;margin:.3rem 0;font-size:.83rem;}
.tx-sell{background:#FDECEA;border-left:3px solid #C00000;border-radius:6px;padding:.5rem .8rem;margin:.3rem 0;font-size:.83rem;}
[data-testid="stSidebar"]{background:#131314;border-right:1px solid #D6E4F0;}
.stButton>button{border-radius:8px;}
</style>
""", unsafe_allow_html=True)

from engine.calculator import (
    build_cashflow_table, get_summary, calc_discount_premium,
    derive_accrued_interest, fmt_date, parse_date
)
from engine.portfolio import (
    save_bond, get_all, get_by_id, search_by_isin,
    update_bond, add_transaction, delete_bond, get_full_params, get_portfolio_stats
)
from engine.excel_io import read_from_excel, export_to_excel
from engine.charts import (
    carrying_value_chart, nominal_balance_chart, amortization_chart,
    accrued_interest_chart, cashflow_timeline, realized_pl_chart, summary_gauge
)
import pandas as pd
from datetime import date as dt_date
from copy import deepcopy

# ── Session state ──────────────────────────────────────────────────────────────
for k, v in [('page','home'),('params',None),('rows',None),('summary',None),
              ('edit_id',None),('view_id',None)]:
    if k not in st.session_state: st.session_state[k] = v

def go(page, **kwargs):
    st.session_state.page = page
    for k, v in kwargs.items():
        st.session_state[k] = v
    st.rerun()

def banner(title, subtitle, icon='🏦'):
    st.markdown(f"""
    <div class="banner"><div style="font-size:2rem">{icon}</div>
    <div><h1>{title}</h1><p>{subtitle}</p></div></div>""", unsafe_allow_html=True)

def sec(t): st.markdown(f'<div class="sec">{t}</div>', unsafe_allow_html=True)

def krow(metrics):
    cols = st.columns(len(metrics))
    for col,(lbl,val,*rest) in zip(cols,metrics):
        color = rest[0] if rest else '#1F4E79'
        with col:
            st.markdown(f'<div class="kcard"><div class="v" style="color:{color}">{val}</div>'
                        f'<div class="l">{lbl}</div></div>', unsafe_allow_html=True)

def bond_type_badge(bt):
    cls = {'Discount':'disc','Premium':'prem','Par':'par'}.get(bt,'par')
    return f'<span class="badge {cls}">{bt}</span>'

# ── Sidebar ────────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("### 🏦 Bond Analytics")
    st.markdown("---")
    stats = get_portfolio_stats()
    st.markdown(f"**Portfolio:** {stats['total_bonds']} bonds · {stats['unique_isins']} ISINs")
    st.markdown("---")
    nav = {
        "🏠 Home":              "home",
        "📤 Upload Excel":      "upload",
        "🔢 New Bond":          "calculator",
        "📋 Portfolio History": "portfolio",
        "📊 Dashboard":         "dashboard",
        "📥 Export":            "export",
    }
    for lbl, key in nav.items():
        disabled = key in ('dashboard','export') and st.session_state.rows is None
        if st.button(lbl, use_container_width=True, key=f"nav_{key}", disabled=disabled):
            go(key)
    st.markdown("---")
    if st.session_state.rows:
        p = st.session_state.params
        st.success(f"✓ Loaded: {p.get('isin','—')}")
        if st.button("🗑 Clear", use_container_width=True):
            st.session_state.params = None
            st.session_state.rows   = None
            st.session_state.summary = None
            go("home")

page = st.session_state.page

# ════════════════════════════════════════════════════════════════════════════════
# HOME
# ════════════════════════════════════════════════════════════════════════════════
if page == 'home':
    banner("Bond Analytics Platform v2",
           "Multi-transaction bond valuation, amortization & portfolio history", "🏦")

    c1,c2,c3 = st.columns(3, gap="large")
    with c1:
        st.markdown("#### 📤 Upload Excel")
        st.markdown("Drop your bond Excel file — any layout. Auto-detects all parameters and transactions.")
        if st.button("Upload Excel →", use_container_width=True, type="primary"): go("upload")
    with c2:
        st.markdown("#### 🔢 Manual Entry")
        st.markdown("Enter bond details and add any number of buy/sell transactions manually.")
        if st.button("New Bond →", use_container_width=True): go("calculator")
    with c3:
        st.markdown("#### 📋 Portfolio History")
        st.markdown("Browse all saved bonds. Search by ISIN. Add transactions. View full schedules.")
        if st.button("View Portfolio →", use_container_width=True): go("portfolio")

    st.markdown("---")
    sec("What's New in v2")
    feats = [
        ("🔄","Multiple Buys & Sells","Unlimited BUY / SELL_PARTIAL / SELL_FULL on one ISIN"),
        ("📊","FIFO Lot Tracking","Each buy is a separate lot; sells unwind oldest first"),
        ("💰","Per-Lot Amortization","Discount/premium amortized from each lot's own settle date"),
        ("💸","Realized P&L","Calculated automatically on every sell transaction"),
        ("🗂️","Portfolio History","All bonds stored persistently — search, edit, add transactions"),
        ("🔍","ISIN Search","Find any bond across your portfolio instantly"),
        ("✏️","Edit Anywhere","Add transactions to existing bonds without re-entering data"),
        ("📥","Multi-sheet Export","Bond Report + Parameters + Transaction Log in one Excel file"),
    ]
    cols = st.columns(4)
    for i,(icon,title,desc) in enumerate(feats):
        with cols[i%4]:
            st.markdown(f"""
            <div style="background:#F7FAFF;border:1px solid #D6E4F0;border-radius:8px;
                padding:.85rem;margin-bottom:.7rem;text-align:center">
            <div style="font-size:1.3rem">{icon}</div>
            <div style="font-weight:600;font-size:.83rem;color:#1F4E79;margin:4px 0">{title}</div>
            <div style="font-size:.75rem;color:#666">{desc}</div></div>""", unsafe_allow_html=True)

# ════════════════════════════════════════════════════════════════════════════════
# UPLOAD
# ════════════════════════════════════════════════════════════════════════════════
elif page == 'upload':
    banner("Upload Excel File", "Auto-parse bond parameters and transaction table", "📤")
    uploaded = st.file_uploader("Drop your bond Excel file", type=['xlsx','xls'])
    if uploaded:
        with st.spinner("Reading..."):
            params, errors = read_from_excel(uploaded)
        if errors:
            for e in errors: st.error(e)
        else:
            st.success("✅ Parsed successfully")
            sec("Detected Parameters")
            c1,c2,c3 = st.columns(3)
            with c1:
                st.metric("Par Value",   f"{params.get('par_value',0):,.2f}")
                st.metric("Clean Price", f"{params.get('clean_price',0):.6f}%")
                st.metric("Coupon Rate", f"{params.get('coupon_rate',0):.4f}%")
            with c2:
                st.metric("Settle Date",   str(params.get('settle_date','—')))
                st.metric("Maturity Date", str(params.get('maturity_date','—')))
                st.metric("ISIN",          params.get('isin','—') or '—')
            with c3:
                st.metric("Transactions found", len(params.get('transactions',[])))
                st.metric("Issuer",  params.get('issuer','—') or '—')
                st.metric("Frequency", f"{params.get('interest_frequency',2)}x/yr")

            if params.get('transactions'):
                sec(f"Transactions in File ({len(params['transactions'])})")
                for tx in params['transactions']:
                    cls = "tx-sell" if 'SELL' in str(tx.get('type','')).upper() else "tx-buy"
                    st.markdown(
                        f'<div class="{cls}">📅 {fmt_date(tx.get("date"))}  |  '
                        f'{tx.get("type","BUY")}  |  Nominal: {tx.get("nominal",0):,.0f}  |  '
                        f'Price: {tx.get("clean_price",0):.4f}%</div>',
                        unsafe_allow_html=True
                    )

            if st.button("▶ Run Calculations", type="primary", use_container_width=True):
                with st.spinner("Building schedule..."):
                    rows    = build_cashflow_table(params)
                    summary = get_summary(params, rows)
                st.session_state.params  = params
                st.session_state.rows    = rows
                st.session_state.summary = summary

                # Ask to save
                notes = st.text_input("Notes (optional, saved to portfolio):", key="upload_notes")
                if st.button("💾 Save to Portfolio & View Results"):
                    rid = save_bond(params, params.get('transactions',[]), notes)
                    st.session_state.view_id = rid
                    go("dashboard")
                if st.button("View Results without saving →"):
                    go("dashboard")

# ════════════════════════════════════════════════════════════════════════════════
# CALCULATOR (New Bond)
# ════════════════════════════════════════════════════════════════════════════════
elif page == 'calculator':
    banner("New Bond Calculator", "Enter bond details + add multiple buy/sell transactions", "🔢")

    if 'calc_transactions' not in st.session_state:
        st.session_state.calc_transactions = []

    with st.form("bond_base_form"):
        sec("Bond Identification")
        c1,c2 = st.columns(2)
        with c1: isin   = st.text_input("ISIN", placeholder="e.g. XYZ123")
        with c2: issuer = st.text_input("Issuer", placeholder="e.g. Ministry of Finance")

        sec("Initial Buy — Bond Terms")
        c1,c2,c3,c4 = st.columns(4)
        with c1: par_value   = st.number_input("Par / Face Value *",        value=1_000_000.0, step=100_000.0, format="%.2f")
        with c2: clean_price = st.number_input("Clean Trade Price (%) *",   value=95.0, step=0.0001, format="%.6f")
        with c3: coupon_rate = st.number_input("Coupon Rate (% annual) *",  value=8.0, step=0.001, format="%.4f")
        with c4: freq = st.selectbox("Coupon Frequency *", [1,2,4,12],
                                      format_func=lambda x:{1:"Annual",2:"Semi-annual",4:"Quarterly",12:"Monthly"}[x],
                                      index=1)

        diff = par_value * (clean_price/100 - 1)
        if diff < 0:   st.markdown(f'🔴 **Discount Bond** — discount = `{diff:,.2f}`')
        elif diff > 0: st.markdown(f'🟢 **Premium Bond** — premium = `+{diff:,.2f}`')
        else:          st.markdown('🔵 **Par Bond**')

        sec("Key Dates")
        c1,c2,c3,c4 = st.columns(4)
        with c1: settle_date   = st.date_input("Settlement Date *",    value=dt_date(2024,1,15))
        with c2: maturity_date = st.date_input("Maturity Date *",      value=dt_date(2029,1,15))
        with c3: last_int_date = st.date_input("Last Interest Date *", value=dt_date(2023,7,15))
        with c4: next_int_date = st.date_input("Next Interest Date *", value=dt_date(2024,7,15))

        notes = st.text_area("Notes (optional)", height=60)
        base_submitted = st.form_submit_button("✅ Set Bond Terms", use_container_width=True)

    if base_submitted:
        st.session_state._base_params = dict(
            isin=isin, issuer=issuer, par_value=float(par_value), clean_price=float(clean_price),
            coupon_rate=float(coupon_rate), interest_frequency=freq,
            settle_date=settle_date, last_interest_date=last_int_date,
            next_interest_date=next_int_date, maturity_date=maturity_date,
        )
        st.session_state._notes = notes
        st.session_state.calc_transactions = []
        st.success("Bond terms saved. Add additional transactions below.")

    if '_base_params' in st.session_state:
        bp = st.session_state._base_params
        st.markdown("---")
        sec(f"Additional Transactions for ISIN: {bp.get('isin','—')}")
        st.caption("The initial buy above is Transaction #1. Add more buys or sells here.")

        # Display existing transactions
        for i, tx in enumerate(st.session_state.calc_transactions):
            cls = "tx-sell" if 'SELL' in str(tx.get('type','')).upper() else "tx-buy"
            col_d, col_r = st.columns([6,1])
            with col_d:
                st.markdown(
                    f'<div class="{cls}">#{i+2} &nbsp;📅 {fmt_date(tx.get("date"))}  |  '
                    f'<b>{tx.get("type","BUY")}</b>  |  Nominal: {tx.get("nominal",0):,.0f}  |  '
                    f'Price: {tx.get("clean_price",0):.4f}%  |  '
                    f'Accrued: {tx.get("accrued_interest",0):,.2f}'
                    f'{"  |  Note: "+tx.get("note","") if tx.get("note") else ""}</div>',
                    unsafe_allow_html=True
                )
            with col_r:
                if st.button("✕", key=f"del_tx_{i}"):
                    st.session_state.calc_transactions.pop(i)
                    st.rerun()

        st.markdown("##### ➕ Add Transaction")
        with st.form("add_tx_form", clear_on_submit=True):
            c1,c2,c3,c4,c5,c6 = st.columns([2,2,2,2,2,3])
            with c1: tx_date  = st.date_input("Date", value=dt_date(2024,7,15), key="tx_date")
            with c2: tx_type  = st.selectbox("Type", ["BUY","SELL_PARTIAL","SELL_FULL"], key="tx_type")
            with c3: tx_nom   = st.number_input("Nominal", value=1_000_000.0, step=100_000.0, format="%.2f", key="tx_nom")
            with c4: tx_price = st.number_input("Clean Price (%)", value=float(bp.get('clean_price',95)), step=0.0001, format="%.6f", key="tx_price")
            with c5: tx_acc   = st.number_input("Accrued Int.", value=0.0, format="%.4f", key="tx_acc")
            with c6: tx_note  = st.text_input("Note", placeholder="e.g. Buy #2", key="tx_note")
            add_tx = st.form_submit_button("➕ Add Transaction", use_container_width=True)

        if add_tx:
            st.session_state.calc_transactions.append({
                'date':             tx_date,
                'type':             tx_type,
                'nominal':          float(tx_nom),
                'clean_price':      float(tx_price),
                'accrued_interest': float(tx_acc),
                'note':             tx_note,
            })
            st.rerun()

        st.markdown("---")
        total_txs = len(st.session_state.calc_transactions)
        buys_count = sum(1 for t in st.session_state.calc_transactions if t['type']=='BUY')
        sells_count = total_txs - buys_count
        st.markdown(f"**{total_txs} additional transactions** ({buys_count} buys, {sells_count} sells) + initial buy = **{total_txs+1} total**")

        if st.button("▶ Calculate Full Schedule", type="primary", use_container_width=True):
            disc, prem = calc_discount_premium(bp['par_value'], bp['clean_price'])
            params = {**bp, 'discount': disc, 'premium': prem,
                      'transactions': st.session_state.calc_transactions,
                      'coupon_dates': []}
            with st.spinner("Building multi-transaction schedule..."):
                rows    = build_cashflow_table(params)
                summary = get_summary(params, rows)
            st.session_state.params  = params
            st.session_state.rows    = rows
            st.session_state.summary = summary

            # Save to portfolio
            rid = save_bond(params, st.session_state.calc_transactions,
                            st.session_state.get('_notes',''))
            st.session_state.view_id = rid
            st.session_state.edit_id = rid
            st.success(f"✅ Saved to portfolio (ID: {rid})")
            go("dashboard")

# ════════════════════════════════════════════════════════════════════════════════
# PORTFOLIO HISTORY
# ════════════════════════════════════════════════════════════════════════════════
elif page == 'portfolio':
    banner("Portfolio History", "All saved bonds — search, view, edit, add transactions", "📋")

    # Search
    sec("Search")
    search_col, btn_col = st.columns([4,1])
    with search_col:
        isin_search = st.text_input("Search by ISIN", placeholder="e.g. XYZ123 or partial...", label_visibility="collapsed")
    with btn_col:
        do_search = st.button("Search", use_container_width=True, type="primary")

    if isin_search:
        records = search_by_isin(isin_search)
        st.caption(f"{len(records)} bond(s) matching '{isin_search}'")
    else:
        records = get_all()

    if not records:
        st.info("No bonds in portfolio yet. Use Upload Excel or New Bond to add one.")
    else:
        sec(f"Bonds ({len(records)})")
        for rec in records:
            p = rec['params']
            disc, prem = calc_discount_premium(p.get('par_value',0), p.get('clean_price',100))
            bt = 'Discount' if disc<0 else ('Premium' if prem>0 else 'Par')
            badge_cls = {'Discount':'disc','Premium':'prem','Par':'par'}[bt]
            tx_count = len(rec.get('transactions',[]))

            with st.container():
                c1, c2, c3, c4 = st.columns([4,2,2,3])
                with c1:
                    st.markdown(f"""
                    <div style="padding:.3rem 0">
                    <span style="font-weight:700;font-size:1rem;color:#1F4E79">{rec.get('isin','—')}</span>
                    &nbsp;<span class="badge {badge_cls}">{bt}</span>
                    &nbsp;<span style="font-size:.8rem;color:#888">{rec.get('issuer','')}</span><br>
                    <span style="font-size:.8rem;color:#555">Par: {p.get('par_value',0):,.0f}
                    &nbsp;|&nbsp; Price: {p.get('clean_price',0):.4f}%
                    &nbsp;|&nbsp; Coupon: {p.get('coupon_rate',0):.3f}%
                    &nbsp;|&nbsp; {tx_count+1} transaction(s)</span><br>
                    <span style="font-size:.75rem;color:#aaa">
                    Settle: {fmt_date(p.get('settle_date'))}
                    &nbsp;·&nbsp; Maturity: {fmt_date(p.get('maturity_date'))}
                    &nbsp;·&nbsp; Saved: {rec.get('created_at','')[:10]}
                    &nbsp;·&nbsp; ID: {rec['id']}</span>
                    </div>
                    """, unsafe_allow_html=True)
                with c2:
                    if st.button("📊 View Results", key=f"view_{rec['id']}", use_container_width=True):
                        full_params = get_full_params(rec)
                        with st.spinner("Calculating..."):
                            rows    = build_cashflow_table(full_params)
                            summary = get_summary(full_params, rows)
                        st.session_state.params  = full_params
                        st.session_state.rows    = rows
                        st.session_state.summary = summary
                        st.session_state.view_id = rec['id']
                        go("dashboard")
                with c3:
                    if st.button("✏️ Add Transaction", key=f"edit_{rec['id']}", use_container_width=True):
                        st.session_state.edit_id = rec['id']
                        go("edit_bond")
                with c4:
                    c4a, c4b = st.columns(2)
                    with c4a:
                        if st.button("📥 Export", key=f"exp_{rec['id']}", use_container_width=True):
                            full_params = get_full_params(rec)
                            rows = build_cashflow_table(full_params)
                            xls  = export_to_excel(full_params, rows)
                            isin_s = rec.get('isin','bond')
                            st.download_button("⬇ .xlsx", data=xls,
                                file_name=f"bond_{isin_s}.xlsx",
                                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                key=f"dl_{rec['id']}")
                    with c4b:
                        if st.button("🗑 Delete", key=f"del_{rec['id']}", use_container_width=True):
                            delete_bond(rec['id'])
                            st.rerun()

                st.markdown("<hr style='margin:.4rem 0;border-color:#EEE'>", unsafe_allow_html=True)

# ════════════════════════════════════════════════════════════════════════════════
# EDIT BOND — Add/Remove Transactions
# ════════════════════════════════════════════════════════════════════════════════
elif page == 'edit_bond':
    rec = get_by_id(st.session_state.edit_id) if st.session_state.edit_id else None
    if not rec:
        st.error("Bond not found."); go("portfolio")

    p  = rec['params']
    tx = rec.get('transactions', [])

    banner(f"Edit Bond — {rec.get('isin','—')}",
           f"Issuer: {rec.get('issuer','—')}  |  Par: {p.get('par_value',0):,.0f}  |  "
           f"Settle: {fmt_date(p.get('settle_date'))}  |  Maturity: {fmt_date(p.get('maturity_date'))}", "✏️")

    sec("Bond Parameters (read-only)")
    krow([
        ("Par Value",    f"{p.get('par_value',0):,.0f}",        "#1F4E79"),
        ("Clean Price",  f"{p.get('clean_price',0):.6f}%",      "#1F4E79"),
        ("Coupon Rate",  f"{p.get('coupon_rate',0):.4f}%",      "#1F4E79"),
        ("Settle Date",  str(p.get('settle_date','—')),          "#1F4E79"),
        ("Maturity Date",str(p.get('maturity_date','—')),        "#1F4E79"),
    ])

    st.markdown("---")
    sec("Transaction History")
    st.markdown(f'**Transaction #1 (Initial Buy):** {fmt_date(p.get("settle_date"))} — '
                f'Nominal {p.get("par_value",0):,.0f} @ {p.get("clean_price",0):.4f}%')

    for i, t in enumerate(tx):
        cls = "tx-sell" if 'SELL' in str(t.get('type','')).upper() else "tx-buy"
        col_d, col_r = st.columns([7,1])
        with col_d:
            st.markdown(
                f'<div class="{cls}">#{i+2} &nbsp;📅 {fmt_date(t.get("date"))}  |  '
                f'<b>{t.get("type","BUY")}</b>  |  Nominal: {t.get("nominal",0):,.0f}  |  '
                f'Price: {t.get("clean_price",0):.4f}%  |  '
                f'Accrued: {t.get("accrued_interest",0):,.2f}'
                f'{"  |  "+t.get("note","") if t.get("note") else ""}</div>',
                unsafe_allow_html=True
            )
        with col_r:
            if st.button("✕", key=f"edit_del_tx_{i}"):
                new_tx = [t2 for j,t2 in enumerate(tx) if j != i]
                update_bond(rec['id'], transactions=new_tx)
                st.rerun()

    st.markdown("---")
    sec("Add New Transaction")
    with st.form("edit_add_tx", clear_on_submit=True):
        c1,c2,c3,c4,c5,c6 = st.columns([2,2,2,2,2,3])
        with c1: ntx_date  = st.date_input("Date",            value=dt_date(2024,7,15))
        with c2: ntx_type  = st.selectbox("Type",             ["BUY","SELL_PARTIAL","SELL_FULL"])
        with c3: ntx_nom   = st.number_input("Nominal",       value=1_000_000.0, step=100_000.0, format="%.2f")
        with c4: ntx_price = st.number_input("Clean Price (%)", value=float(p.get('clean_price',95)), step=0.0001, format="%.6f")
        with c5: ntx_acc   = st.number_input("Accrued Int.",  value=0.0, format="%.4f")
        with c6: ntx_note  = st.text_input("Note",            placeholder="e.g. Buy #3")
        add_ntx = st.form_submit_button("➕ Add Transaction", use_container_width=True, type="primary")

    if add_ntx:
        new_tx = {
            'date': ntx_date, 'type': ntx_type, 'nominal': float(ntx_nom),
            'clean_price': float(ntx_price), 'accrued_interest': float(ntx_acc),
            'note': ntx_note,
        }
        add_transaction(rec['id'], new_tx)
        st.success(f"Transaction added — {ntx_type} {float(ntx_nom):,.0f} on {ntx_date}")
        st.rerun()

    st.markdown("---")
    c1, c2 = st.columns(2)
    with c1:
        if st.button("▶ Recalculate & View Dashboard", type="primary", use_container_width=True):
            fresh_rec   = get_by_id(rec['id'])
            full_params = get_full_params(fresh_rec)
            with st.spinner("Calculating..."):
                rows    = build_cashflow_table(full_params)
                summary = get_summary(full_params, rows)
            st.session_state.params  = full_params
            st.session_state.rows    = rows
            st.session_state.summary = summary
            go("dashboard")
    with c2:
        if st.button("← Back to Portfolio", use_container_width=True): go("portfolio")

# ════════════════════════════════════════════════════════════════════════════════
# DASHBOARD
# ════════════════════════════════════════════════════════════════════════════════
elif page == 'dashboard':
    if not st.session_state.rows:
        st.warning("No bond loaded."); go("home")

    params  = st.session_state.params
    rows    = st.session_state.rows
    summary = st.session_state.summary
    bt      = summary['bond_type']
    badge_html = bond_type_badge(bt)

    banner(
        f"Dashboard — {params.get('isin','Bond')}",
        f"Issuer: {params.get('issuer','—') or '—'}  |  "
        f"Settle: {fmt_date(params.get('settle_date'))}  |  "
        f"Maturity: {fmt_date(params.get('maturity_date'))}",
        "📊"
    )

    sec("Summary")
    krow([
        ("Par Value",           f"{params['par_value']:,.0f}",             "#1F4E79"),
        ("Purchase Cost (Buy#1)",f"{summary['purchase_cost']:,.2f}",        "#1F4E79"),
        ("Clean Price",         f"{params['clean_price']:.6f}%",            "#1F4E79"),
        ("Bond Type",           bt,
            "#C00000" if bt=="Discount" else "#375623" if bt=="Premium" else "#2E75B6"),
        ("Total Buys",          str(summary['total_buys']),                 "#2E75B6"),
        ("Total Sells",         str(summary['total_sells']),                "#C00000"),
        ("Realized P&L",        f"{summary['total_realized_pl']:+,.2f}",
            "#375623" if summary['total_realized_pl'] >= 0 else "#C00000"),
        ("Years to Maturity",   f"{summary['years_to_maturity']:.2f}",      "#1F4E79"),
    ])

    if abs(summary['discount']) > 0 or summary['premium'] > 0:
        disc_prem_val = summary['discount'] if summary['discount'] < 0 else summary['premium']
        krow([
            ("Initial Discount" if bt=="Discount" else "Initial Premium",
             f"{disc_prem_val:+,.2f}",
             "#C00000" if bt=="Discount" else "#375623"),
            ("Annual Coupon Income", f"{summary['annual_income']:,.2f}", "#1F4E79"),
            ("Coupon / Period",
             f"{summary['annual_income']/params['interest_frequency']:,.2f}", "#1F4E79"),
            ("Coupon Payments",  str(summary['coupon_payments']), "#1F4E79"),
        ])

    # Transaction summary
    tx_list = params.get('transactions', [])
    if tx_list:
        st.markdown("---")
        sec("Transaction Log")
        for i, tx in enumerate(tx_list):
            cls = "tx-sell" if 'SELL' in str(tx.get('type','')).upper() else "tx-buy"
            st.markdown(
                f'<div class="{cls}">#{i+2} &nbsp;📅 {fmt_date(tx.get("date"))}  |  '
                f'<b>{tx.get("type","BUY")}</b>  |  Nominal: {tx.get("nominal",0):,.0f}  |  '
                f'Price: {tx.get("clean_price",0):.4f}%  |  Accrued: {tx.get("accrued_interest",0):,.2f}'
                f'{"  |  "+tx.get("note","") if tx.get("note") else ""}</div>',
                unsafe_allow_html=True
            )

    st.markdown("---")
    sec("Analytics Charts")
    tab1,tab2,tab3,tab4,tab5,tab6 = st.tabs([
        "📈 Carrying Value","📉 Amortization","💵 Accrued Int.",
        "💧 Cashflow Timeline","💰 Realized P&L","🎯 Price Gauge"
    ])
    with tab1: st.plotly_chart(carrying_value_chart(rows), use_container_width=True)
    with tab2:
        if bt in ('Discount','Premium'):
            st.plotly_chart(amortization_chart(rows, bt), use_container_width=True)
        else: st.info("Par bond — no amortization.")
    with tab3: st.plotly_chart(accrued_interest_chart(rows), use_container_width=True)
    with tab4: st.plotly_chart(cashflow_timeline(rows), use_container_width=True)
    with tab5:
        pl_fig = realized_pl_chart(rows)
        if pl_fig: st.plotly_chart(pl_fig, use_container_width=True)
        else: st.info("No sell transactions yet — realized P&L chart will appear after the first sell.")
    with tab6:
        c1,c2 = st.columns([1,2])
        with c1: st.plotly_chart(summary_gauge(params['clean_price']), use_container_width=True)
        with c2:
            st.markdown("#### Pricing Summary")
            st.markdown(f"- **Par:** {params['par_value']:,.2f}")
            st.markdown(f"- **Purchase price:** {params['par_value']*params['clean_price']/100:,.2f}")
            if summary['discount'] < 0:
                st.markdown(f"- **Discount:** {summary['discount']:,.4f} — amortized over {summary['years_to_maturity']:.1f} yrs")
            elif summary['premium'] > 0:
                st.markdown(f"- **Premium:** +{summary['premium']:,.4f} — amortized over {summary['years_to_maturity']:.1f} yrs")
            st.markdown(f"- **Coupon:** {params.get('coupon_rate',0):.4f}% → {summary['annual_income']:,.2f}/yr")

    st.markdown("---")
    sec("Cashflow & Amortization Schedule")
    f_opt = st.radio("Show:", ["All rows","Coupon dates only","Year-end only","Transactions only"], horizontal=True)

    disp = rows
    if f_opt == "Coupon dates only":
        disp = [r for r in rows if r.get('is_coupon') or r.get('is_header') or r.get('is_settle')]
    elif f_opt == "Year-end only":
        disp = [r for r in rows if r.get('is_header') or r.get('is_settle') or r.get('is_maturity')
                or (r.get('date') and r['date'].month==12 and r['date'].day==31)]
    elif f_opt == "Transactions only":
        disp = [r for r in rows if r.get('is_header') or r.get('is_buy') or r.get('is_sell') or r.get('is_maturity')]

    table_data = []
    for r in disp:
        lbl = r.get('label') or (fmt_date(r['date']) if r.get('date') else '—')
        table_data.append({
            'Date / Event':    lbl,
            'Cashflow':        r['cashflow'],
            'Nominal Δ':       r['nominal'],
            'Days':            r['num_days'] if r.get('num_days') else None,
            'Bond Discount':   r['bond_discount'],
            'Cum Amort Disc':  r['cum_amort_disc'],
            'Bond Premium':    r['bond_premium'],
            'Cum Amort Prem':  r['cum_amort_prem'],
            'Carrying Value':  r['carrying_value'],
            'Accrued Int.':    r['accrued_int'],
            'Nominal Balance': r['nominal_balance'],
            'Price':           r['price'],
            'MTM':             r['mtm'],
            'OCI G/L':         r['oci_gl'],
            'NAV':             r['nav'],
            'Realized P&L':    r['realized_pl'],
        })

    df = pd.DataFrame(table_data)
    num_cols = [c for c in df.columns if c not in ('Date / Event','Days')]
    for c in num_cols: df[c] = pd.to_numeric(df[c], errors='coerce')
    st.dataframe(df.style.format({c:'{:,.4f}' for c in num_cols}, na_rep='—'),
                 use_container_width=True, height=460)
    st.caption(f"{len(disp)} rows  ·  🟡 coupon  ·  🟢 maturity  ·  🔵 buy  ·  🔴 sell")

    st.markdown("---")
    c1,c2,c3 = st.columns(3)
    with c1:
        if st.button("📥 Export to Excel", use_container_width=True, type="primary"):
            go("export")
    with c2:
        if st.session_state.get('edit_id') or st.session_state.get('view_id'):
            rid = st.session_state.get('edit_id') or st.session_state.get('view_id')
            if st.button("✏️ Add Transaction", use_container_width=True):
                st.session_state.edit_id = rid
                go("edit_bond")
    with c3:
        if st.button("📋 Back to Portfolio", use_container_width=True): go("portfolio")

# ════════════════════════════════════════════════════════════════════════════════
# EXPORT
# ════════════════════════════════════════════════════════════════════════════════
elif page == 'export':
    if not st.session_state.rows:
        st.warning("No bond loaded."); go("home")

    params  = st.session_state.params
    rows    = st.session_state.rows
    summary = st.session_state.summary

    banner("Export & Reports", "Download your bond schedule in multiple formats", "📥")

    isin_s = (params.get('isin') or 'bond').replace(' ','_')

    c1,c2 = st.columns(2, gap="large")
    with c1:
        sec("Excel Report (Multi-sheet)")
        st.markdown("""
        - **Bond Report** — full cashflow & amortization table
        - **Parameters** — all bond inputs
        - **Transactions** — complete transaction log
        - Colour-coded: buys in blue, sells in red, coupons in amber
        """)
        xls = export_to_excel(params, rows)
        st.download_button("⬇ Download Excel",
            data=xls, file_name=f"bond_{isin_s}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True, type="primary")

    with c2:
        sec("CSV Export")
        st.markdown("""
        - All schedule rows
        - Clean numeric format
        - Import into Python, R, or any BI tool
        """)
        table_data = []
        for r in rows:
            lbl = r.get('label') or (fmt_date(r['date']) if r.get('date') else '')
            table_data.append({
                'Date': lbl, 'Cashflow': r['cashflow'], 'Nominal_Delta': r['nominal'],
                'Days': r['num_days'], 'Bond_Discount': r['bond_discount'],
                'Cum_Amort_Disc': r['cum_amort_disc'], 'Bond_Premium': r['bond_premium'],
                'Cum_Amort_Prem': r['cum_amort_prem'], 'Carrying_Value': r['carrying_value'],
                'Accrued_Int': r['accrued_int'], 'Nominal_Balance': r['nominal_balance'],
                'Price': r['price'], 'MTM': r['mtm'], 'OCI_GL': r['oci_gl'],
                'NAV': r['nav'], 'Realized_PL': r['realized_pl'],
            })
        df = pd.DataFrame(table_data)
        st.download_button("⬇ Download CSV",
            data=df.to_csv(index=False),
            file_name=f"bond_{isin_s}.csv", mime="text/csv", use_container_width=True)

    st.markdown("---")
    sec("Report Summary")
    c1,c2,c3 = st.columns(3)
    with c1:
        st.markdown(f"**ISIN:** {params.get('isin','—') or '—'}")
        st.markdown(f"**Issuer:** {params.get('issuer','—') or '—'}")
        st.markdown(f"**Bond Type:** {summary['bond_type']}")
        st.markdown(f"**Total Transactions:** {summary['total_buys']+summary['total_sells']+1}")
    with c2:
        st.markdown(f"**Par Value:** {params['par_value']:,.2f}")
        st.markdown(f"**Clean Price:** {params['clean_price']:.6f}%")
        st.markdown(f"**Coupon Rate:** {params.get('coupon_rate',0):.4f}%")
        st.markdown(f"**Total Realized P&L:** {summary['total_realized_pl']:+,.2f}")
    with c3:
        st.markdown(f"**Settle Date:** {fmt_date(params.get('settle_date'))}")
        st.markdown(f"**Maturity Date:** {fmt_date(params.get('maturity_date'))}")
        st.markdown(f"**Schedule Rows:** {len(rows)}")

else:
    go("home")
