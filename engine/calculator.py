"""
Bond Calculation Engine — Multi-Transaction Edition
====================================================
Handles any number of buys and sells on the same ISIN.
Each transaction changes the nominal position and re-weights
the blended discount/premium going forward.

Transaction types:
  'BUY'         — adds to position
  'SELL_FULL'   — exits entire position
  'SELL_PARTIAL'— reduces position by a given nominal amount
"""

import calendar
import math
from datetime import datetime, date, timedelta
from typing import List, Dict, Optional, Any


# ─── DATE / NUMBER HELPERS ────────────────────────────────────────────────────

def parse_date(val) -> Optional[date]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, (int, float)) and 40000 < val < 60000:
        return (datetime(1899, 12, 30) + timedelta(days=int(val))).date()
    if isinstance(val, str):
        for fmt in ('%Y-%m-%d', '%d-%b-%y', '%d-%b-%Y', '%m/%d/%Y', '%d/%m/%Y'):
            try:
                return datetime.strptime(val.strip(), fmt).date()
            except ValueError:
                pass
    return None


def safe_float(val) -> Optional[float]:
    if val is None:
        return None
    if isinstance(val, str):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def add_months(d: date, months: int) -> date:
    month = d.month + months
    year  = d.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    last  = calendar.monthrange(year, month)[1]
    return d.replace(year=year, month=month, day=min(d.day, last))


def days_between(a: date, b: date) -> int:
    return (b - a).days


def fmt_date(d: Optional[date]) -> str:
    if not d:
        return ""
    months = ["Jan","Feb","Mar","Apr","May","Jun",
              "Jul","Aug","Sep","Oct","Nov","Dec"]
    return f"{d.day:02d}-{months[d.month-1]}-{d.year}"


# ─── DISCOUNT / PREMIUM ───────────────────────────────────────────────────────

def calc_discount_premium(par_value: float, clean_price: float):
    """Returns (discount, premium). discount <= 0, premium >= 0."""
    diff = par_value * (clean_price / 100.0 - 1.0)
    return (diff if diff < 0 else 0.0), (diff if diff > 0 else 0.0)


def derive_accrued_interest(par_value, coupon_rate, freq,
                             settle_date, last_int_date, next_int_date) -> float:
    if not all([settle_date, last_int_date, next_int_date]):
        return 0.0
    period_days  = days_between(last_int_date, next_int_date)
    accrued_days = days_between(last_int_date, settle_date)
    cpp = par_value * coupon_rate / 100.0 / freq
    return cpp * (accrued_days / period_days) if period_days > 0 else 0.0


# ─── DATE GENERATION ──────────────────────────────────────────────────────────

def generate_coupon_dates(next_int_date: date, maturity_date: date, freq: int) -> List[date]:
    result, d = [], next_int_date
    months_step = 12 // freq
    while d <= maturity_date:
        result.append(d)
        d = add_months(d, months_step)
    return result


def generate_all_dates(settle_date, maturity_date, next_int_date,
                       freq, transaction_dates=None) -> List[date]:
    dates = {settle_date, maturity_date}
    # coupon dates
    d, ms = next_int_date, 12 // freq
    while d <= maturity_date:
        dates.add(d)
        d = add_months(d, ms)
    # month-ends
    cur = date(settle_date.year, settle_date.month, 1)
    while cur <= maturity_date:
        ld  = calendar.monthrange(cur.year, cur.month)[1]
        eom = date(cur.year, cur.month, ld)
        if settle_date < eom < maturity_date:
            dates.add(eom)
        cur = add_months(cur, 1)
    # transaction dates
    if transaction_dates:
        dates.update(transaction_dates)
    return sorted(dates)


# ─── MULTI-TRANSACTION CASHFLOW ENGINE ───────────────────────────────────────

def build_cashflow_table(params: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Build the complete cashflow schedule for a bond with any number of
    buy and sell transactions.

    params keys:
      par_value, clean_price, coupon_rate, interest_frequency,
      settle_date, last_interest_date, next_interest_date, maturity_date,
      accrued_interest (optional — derived if absent),
      transactions: list of {
          date, type ('BUY'|'SELL_FULL'|'SELL_PARTIAL'),
          nominal, clean_price, accrued_interest (at that date)
      }

    Each row in the output contains:
      date, label, cashflow, nominal (change), num_days,
      bond_discount, cum_amort_disc, bond_premium, cum_amort_prem,
      carrying_value, accrued_int, nominal_balance, price,
      mtm, oci_gl, nav,
      realized_pl (non-zero on sell rows),
      is_header, is_coupon, is_maturity, is_buy, is_sell,
      tx_detail (human-readable transaction note)
    """

    par_value     = float(params['par_value'])
    coupon_rate   = float(params.get('coupon_rate', 0) or 0)
    freq          = int(params.get('interest_frequency', 2) or 2)
    settle_date   = params['settle_date']
    last_int_date = params['last_interest_date']
    next_int_date = params['next_interest_date']
    maturity_date = params['maturity_date']
    transactions  = params.get('transactions', []) or []

    # Initial buy price
    initial_price = float(params.get('clean_price', 100))

    # Accrued at initial buy
    accrued_initial = float(params.get('accrued_interest') or 0)
    if not accrued_initial and coupon_rate:
        accrued_initial = derive_accrued_interest(
            par_value, coupon_rate, freq,
            settle_date, last_int_date, next_int_date
        )

    disc_initial, prem_initial = calc_discount_premium(par_value, initial_price)

    # Sort and validate additional transactions by date
    sorted_tx = sorted(
        [t for t in transactions if t.get('date') and t.get('nominal')],
        key=lambda t: t['date']
    )

    tx_dates = [t['date'] for t in sorted_tx]
    all_dates = generate_all_dates(
        settle_date, maturity_date, next_int_date, freq, tx_dates
    )
    total_days   = days_between(settle_date, maturity_date)
    coupon_dates = generate_coupon_dates(next_int_date, maturity_date, freq)
    coupon_set   = set(coupon_dates)

    # Build transaction lookup: date → list of tx (multiple same-day allowed)
    tx_by_date: Dict[date, List] = {}
    for t in sorted_tx:
        tx_by_date.setdefault(t['date'], []).append(t)

    # ── Running state ────────────────────────────────────────────────────────
    # We track a list of "lots" — each buy is a lot with its own
    # nominal, clean_price, and initial discount/premium. On sells we
    # unwind the oldest lots first (FIFO).
    lots = [{
        'settle_date':    settle_date,
        'nominal':        par_value,
        'clean_price':    initial_price,
        'disc':           disc_initial,
        'prem':           prem_initial,
        'accrued_at_buy': accrued_initial,
    }]

    rows = []

    # ── Opening row ──────────────────────────────────────────────────────────
    purchase_cf = -(par_value * initial_price / 100.0 + accrued_initial)
    cv0 = par_value * initial_price / 100.0

    rows.append({
        'date': None, 'label': f'Buy #1 — {par_value:,.0f} @ {initial_price:.6f}%',
        'cashflow': purchase_cf, 'nominal': par_value, 'num_days': 0,
        'bond_discount': disc_initial, 'cum_amort_disc': None,
        'bond_premium': prem_initial,  'cum_amort_prem': None,
        'carrying_value': cv0, 'accrued_int': accrued_initial,
        'nominal_balance': par_value, 'price': initial_price,
        'mtm': None, 'oci_gl': None, 'nav': cv0, 'realized_pl': None,
        'is_header': True, 'is_coupon': False, 'is_maturity': False,
        'is_buy': True, 'is_sell': False,
        'tx_detail': f'Initial purchase: {par_value:,.0f} face @ {initial_price:.6f}%',
    })

    # ── Settle date row ───────────────────────────────────────────────────────
    rows.append({
        'date': settle_date, 'label': 'Settle',
        'cashflow': purchase_cf, 'nominal': par_value, 'num_days': 0,
        'bond_discount': disc_initial, 'cum_amort_disc': None,
        'bond_premium': prem_initial,  'cum_amort_prem': 0,
        'carrying_value': cv0, 'accrued_int': accrued_initial,
        'nominal_balance': par_value, 'price': initial_price,
        'mtm': None, 'oci_gl': None, 'nav': cv0, 'realized_pl': None,
        'is_header': False, 'is_coupon': False, 'is_maturity': False,
        'is_buy': False, 'is_sell': False, 'is_settle': True,
        'tx_detail': None,
    })

    # ── Date loop ─────────────────────────────────────────────────────────────
    coupon_sorted = sorted(coupon_set)

    for d in all_dates:
        if d <= settle_date:
            continue

        tx_rows_this_date = []

        # Process transactions on this date BEFORE the period snapshot
        if d in tx_by_date:
            for tx in tx_by_date[d]:
                tx_type   = str(tx.get('type', 'BUY')).upper()
                tx_nom    = float(tx.get('nominal', 0) or 0)
                tx_price  = float(tx.get('clean_price', initial_price) or initial_price)
                tx_acc    = float(tx.get('accrued_interest', 0) or 0)

                if tx_type == 'BUY':
                    disc_tx, prem_tx = calc_discount_premium(tx_nom, tx_price)
                    lots.append({
                        'settle_date': d,
                        'nominal':     tx_nom,
                        'clean_price': tx_price,
                        'disc':        disc_tx,
                        'prem':        prem_tx,
                        'accrued_at_buy': tx_acc,
                    })
                    tx_cf = -(tx_nom * tx_price / 100.0 + tx_acc)
                    tx_rows_this_date.append({
                        'date': d, 'label': None,
                        'cashflow': tx_cf, 'nominal': tx_nom, 'num_days': days_between(settle_date, d),
                        'bond_discount': disc_tx, 'cum_amort_disc': None,
                        'bond_premium': prem_tx,  'cum_amort_prem': None,
                        'carrying_value': None, 'accrued_int': tx_acc,
                        'nominal_balance': sum(l['nominal'] for l in lots),
                        'price': tx_price, 'mtm': None, 'oci_gl': None, 'nav': None,
                        'realized_pl': None,
                        'is_header': False, 'is_coupon': False, 'is_maturity': False,
                        'is_buy': True, 'is_sell': False,
                        'tx_detail': f'Buy {tx_nom:,.0f} face @ {tx_price:.6f}%  |  accrued {tx_acc:,.2f}',
                    })

                elif tx_type in ('SELL_FULL', 'SELL_PARTIAL'):
                    sell_nom    = sum(l['nominal'] for l in lots) if tx_type == 'SELL_FULL' else tx_nom
                    realized_pl = _calc_realized_pl(lots, sell_nom, tx_price, d, settle_date, maturity_date)
                    sale_proceeds = sell_nom * tx_price / 100.0 + tx_acc
                    # FIFO unwind
                    lots = _fifo_unwind(lots, sell_nom)
                    tx_rows_this_date.append({
                        'date': d, 'label': None,
                        'cashflow': sale_proceeds, 'nominal': -sell_nom,
                        'num_days': days_between(settle_date, d),
                        'bond_discount': None, 'cum_amort_disc': None,
                        'bond_premium': None,  'cum_amort_prem': None,
                        'carrying_value': None, 'accrued_int': tx_acc,
                        'nominal_balance': sum(l['nominal'] for l in lots),
                        'price': tx_price, 'mtm': None, 'oci_gl': None, 'nav': None,
                        'realized_pl': realized_pl,
                        'is_header': False, 'is_coupon': False, 'is_maturity': False,
                        'is_buy': False, 'is_sell': True,
                        'tx_detail': f'Sell {sell_nom:,.0f} face @ {tx_price:.6f}%  |  realized P&L {realized_pl:+,.2f}',
                    })

        rows.extend(tx_rows_this_date)

        # If all lots are gone (full sell), skip period snapshot
        total_nominal = sum(l['nominal'] for l in lots)
        if total_nominal <= 0:
            if d == maturity_date:
                break
            continue

        # ── Period snapshot ───────────────────────────────────────────────────
        num_days = days_between(settle_date, d)

        # Aggregate discount / premium across all lots, each amortized over
        # its own remaining life from its own settle date
        total_disc = total_prem = cum_adisc = cum_aprem = 0.0
        for lot in lots:
            lot_total_days = days_between(lot['settle_date'], maturity_date)
            lot_elapsed    = days_between(lot['settle_date'], d)
            lot_frac       = lot_elapsed / lot_total_days if lot_total_days > 0 else 1.0
            lot_rem        = 1.0 - lot_frac
            total_disc += lot['disc'] * lot_rem
            total_prem += lot['prem'] * lot_rem
            cum_adisc  += -(lot['disc'] * lot_frac) if lot['disc'] != 0 else 0
            cum_aprem  +=   lot['prem'] * lot_frac  if lot['prem'] != 0 else 0

        carrying_val = total_nominal + total_disc + total_prem

        # Accrued interest
        last_coupon = last_int_date
        for cd in coupon_sorted:
            if cd <= d:
                last_coupon = cd
            else:
                break
        next_coupon = next((cd for cd in coupon_sorted if cd > last_coupon), None)
        accrued_row = 0.0
        cpp = total_nominal * coupon_rate / 100.0 / freq
        if next_coupon:
            period_days  = days_between(last_coupon, next_coupon)
            acc_days     = days_between(last_coupon, d)
            accrued_row  = cpp * (acc_days / period_days) if period_days > 0 else 0

        is_coupon   = d in coupon_set
        is_maturity = d == maturity_date
        if is_coupon and not is_maturity:
            accrued_row = cpp

        # MTM uses a blended average cost price for proxy
        blended_price = sum(l['nominal'] * l['clean_price'] for l in lots) / total_nominal
        mtm    = total_nominal * blended_price / 100.0 - carrying_val
        oci_gl = mtm - cum_adisc
        nav    = carrying_val + mtm

        row = {
            'date': d, 'label': None,
            'cashflow': None, 'nominal': None,
            'num_days': num_days,
            'bond_discount': round(total_disc, 4),
            'cum_amort_disc': round(cum_adisc, 4),
            'bond_premium': round(total_prem, 4),
            'cum_amort_prem': round(cum_aprem, 4),
            'carrying_value': round(carrying_val, 4),
            'accrued_int': round(accrued_row, 4),
            'nominal_balance': total_nominal,
            'price': round(blended_price, 8),
            'mtm': round(mtm, 2),
            'oci_gl': round(oci_gl, 2),
            'nav': round(nav, 2),
            'realized_pl': None,
            'is_header': False, 'is_coupon': is_coupon,
            'is_maturity': is_maturity, 'is_buy': False, 'is_sell': False,
            'tx_detail': None,
        }

        if is_maturity:
            row['cashflow'] = total_nominal
            row['nominal']  = -total_nominal
            row['accrued_int'] = cpp
            row['label'] = 'Maturity — Principal Repayment'

        rows.append(row)

    return rows


# ─── FIFO SELL HELPERS ────────────────────────────────────────────────────────

def _fifo_unwind(lots: List[Dict], sell_nominal: float) -> List[Dict]:
    """Remove sell_nominal from lots in FIFO order. Returns remaining lots."""
    remaining = []
    to_sell = sell_nominal
    for lot in lots:
        if to_sell <= 0:
            remaining.append(lot)
        elif lot['nominal'] <= to_sell:
            to_sell -= lot['nominal']  # consume whole lot
        else:
            # partial lot
            frac = (lot['nominal'] - to_sell) / lot['nominal']
            remaining.append({
                **lot,
                'nominal': lot['nominal'] - to_sell,
                'disc':    lot['disc'] * frac,
                'prem':    lot['prem'] * frac,
            })
            to_sell = 0
    return remaining


def _calc_realized_pl(lots: List[Dict], sell_nominal: float,
                      sell_price: float, sell_date: date,
                      initial_settle: date, maturity_date: date) -> float:
    """
    Realized P&L on sell = sale proceeds - carrying value of sold lots.
    Uses FIFO to identify which lots are sold.
    """
    sale_proceeds = sell_nominal * sell_price / 100.0
    carrying_sold = 0.0
    remaining_to_match = sell_nominal

    for lot in lots:
        if remaining_to_match <= 0:
            break
        matched = min(lot['nominal'], remaining_to_match)
        frac_of_lot = matched / lot['nominal']

        lot_total_days = days_between(lot['settle_date'], maturity_date)
        lot_elapsed    = days_between(lot['settle_date'], sell_date)
        lot_frac       = lot_elapsed / lot_total_days if lot_total_days > 0 else 1.0
        lot_rem        = 1.0 - lot_frac

        cv_lot = matched + (lot['disc'] * lot_rem * frac_of_lot) + (lot['prem'] * lot_rem * frac_of_lot)
        carrying_sold += cv_lot
        remaining_to_match -= matched

    return round(sale_proceeds - carrying_sold, 2)


# ─── SUMMARY ──────────────────────────────────────────────────────────────────

def get_summary(params: Dict, rows: List[Dict]) -> Dict:
    initial_price = float(params.get('clean_price', 100))
    par_value     = float(params['par_value'])
    coupon_rate   = float(params.get('coupon_rate', 0) or 0)
    freq          = int(params.get('interest_frequency', 2) or 2)

    disc, prem = calc_discount_premium(par_value, initial_price)
    accrued    = float(params.get('accrued_interest') or 0)
    if not accrued and coupon_rate:
        accrued = derive_accrued_interest(
            par_value, coupon_rate, freq,
            params['settle_date'], params['last_interest_date'], params['next_interest_date']
        )

    purchase_cost = par_value * initial_price / 100.0 + accrued
    annual_income = par_value * coupon_rate / 100.0
    total_days    = days_between(params['settle_date'], params['maturity_date'])
    years_to_mat  = total_days / 365.25

    # Count buys and sells
    buys  = sum(1 for r in rows if r.get('is_buy'))
    sells = sum(1 for r in rows if r.get('is_sell'))
    total_realized_pl = sum(r['realized_pl'] for r in rows if r.get('realized_pl') is not None)
    coupon_payments   = sum(1 for r in rows if r.get('is_coupon') and not r.get('is_maturity'))

    bond_type = 'Discount' if disc < 0 else ('Premium' if prem > 0 else 'Par')

    return {
        'bond_type':          bond_type,
        'discount':           disc,
        'premium':            prem,
        'purchase_cost':      purchase_cost,
        'annual_income':      annual_income,
        'years_to_maturity':  years_to_mat,
        'total_rows':         len(rows),
        'coupon_payments':    coupon_payments,
        'total_buys':         buys,
        'total_sells':        sells,
        'total_realized_pl':  total_realized_pl,
    }
