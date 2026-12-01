"""Offline cash-allocation scenario, not a marked-to-market backtest."""
import argparse
import json
import math
from datetime import date
from pathlib import Path

from shortline_walk_forward import evaluate, PRIMARY_INDEX


def key(row):
    return (row['symbol'], row['signal_date'], row['strategy'])


def simulate(rows, capital=100000.0, max_positions=5, fraction=0.1):
    if not math.isfinite(capital) or capital <= 0 or not 1 <= max_positions <= 20 or not 0 < fraction <= 1:
        raise ValueError('Invalid capital settings')
    if len({key(r) for r in rows}) != len(rows):
        raise ValueError('Duplicate signals')
    entries = {}
    dates = set()
    for r in rows:
        s, e, x = (date.fromisoformat(r[k]) for k in ('signal_date', 'entry_date', 'exit_date'))
        ret = float(r['stock_net'])
        if not s < e <= x or not math.isfinite(ret) or ret < -1:
            raise ValueError('Invalid dates or return')
        entries.setdefault(e, []).append(r)
        dates.update((e, x))
    cash, active, booked, skipped, ledger = capital, {}, [], {}, []
    peak_exposure = 0.0
    for day in sorted(dates):
        # Entries happen at open, exits at close; do not reuse same-day proceeds.
        for r in sorted(entries.get(day, []), key=lambda r: (r['signal_date'], r['symbol'], r['strategy'])):
            cost_basis = sum(v[0] for v in active.values())
            amount = fraction * (cash + cost_basis)
            reason = ('duplicate_open_symbol' if r['symbol'] in active else
                      'position_limit' if len(active) >= max_positions else
                      'insufficient_cash' if amount > cash or amount <= 0 else None)
            if reason:
                skipped[reason] = skipped.get(reason, 0) + 1
                continue
            cash -= amount
            active[r['symbol']] = (amount, r)
            peak_exposure = max(peak_exposure, (cost_basis+amount)/(cash+cost_basis+amount))
        for symbol in sorted(list(active)):
            amount, r = active[symbol]
            if date.fromisoformat(r['exit_date']) == day:
                pnl = amount * float(r['stock_net'])
                cash += amount + pnl
                booked.append({'symbol': symbol, 'entry_date': r['entry_date'], 'exit_date': str(day),
                               'allocated': amount, 'realized_pnl': pnl})
                del active[symbol]
        ledger.append({'date': str(day), 'cash': cash, 'open_positions': len(active),
                       'open_cost_basis': sum(v[0] for v in active.values())})
    if active:
        raise AssertionError('Unclosed positions')
    return {'signals': len(rows), 'executed': len(booked), 'skipped': skipped,
            'initial_cash': capital, 'ending_cash': cash, 'terminal_return': cash/capital-1,
            'peak_cost_basis_exposure': peak_exposure, 'trades': booked, 'event_ledger': ledger}


def study(report, capital=100000.0, max_positions=5, fraction=0.1):
    wf = evaluate(report)
    source = report['benchmarks'][PRIMARY_INDEX[report['market']]]
    ranges = [(f['test_start'], f['test_end']) for f in wf['folds']]
    baseline = [r for r in source['observations'] if any(a <= r['signal_date'] <= b for a,b in ranges)]
    selected = wf['selected_observations']
    return {'kind': 'conditional_terminal_cash_scenario', 'market': report['market'],
            'benchmark': wf['benchmark'], 'settings': {'capital': capital, 'max_positions': max_positions,
            'fraction_of_cost_basis_equity': fraction},
            'baseline': simulate(baseline, capital, max_positions, fraction),
            'selected': simulate(selected, capital, max_positions, fraction),
            'missing_benchmark_observations': len(source.get('missing', [])),
            'limitations': ['uses only completed saved outcomes; missing outcomes cause selection bias',
                            'no daily marks, no portfolio drawdown or Sharpe, no cash interest',
                            'fractional shares, alphabetical tie-break, no additional slippage or lot constraints',
                            'net returns already include illustrative fees; no extra fees deducted',
                            'previously inspected historical interval; not independent validation']}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', required=True)
    p.add_argument('--output', required=True)
    a = p.parse_args()
    out = study(json.loads(Path(a.input).read_text(encoding='utf-8')))
    path = Path(a.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    print(json.dumps({k: ({x:y for x,y in v.items() if x not in ('trades','event_ledger')}
                          if k in ('baseline','selected') else v) for k,v in out.items()}, indent=2))


if __name__ == '__main__':
    main()
