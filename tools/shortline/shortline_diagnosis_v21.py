"""Step 15A: offline, descriptive trade diagnostics. No live policy changes."""
import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import mean, median


def summarize(rows):
    pnl = [r['pnl'] for r in rows]
    ret = [r['return'] for r in rows]
    wins = [x for x in ret if x > 0]
    losses = [-x for x in ret if x < 0]
    gross_loss = -sum(x for x in pnl if x < 0)
    avg_win = mean(wins) if wins else None
    avg_loss = mean(losses) if losses else None
    costs = sum(r['cost'] for r in rows) if all(r['cost'] is not None for r in rows) else None
    return dict(trades=len(rows), net_pnl=sum(pnl), modeled_costs=costs,
                mean_net_return=mean(ret) if ret else None,
                median_net_return=median(ret) if ret else None,
                win_rate=len(wins)/len(rows) if rows else None,
                avg_win_return=avg_win, avg_loss_magnitude=avg_loss,
                payoff_ratio=avg_win/avg_loss if avg_win is not None and avg_loss else None,
                profit_factor=sum(x for x in pnl if x > 0)/gross_loss if gross_loss else None,
                worst_return=min(ret) if ret else None,
                top3_loss_share=sum(sorted((-x for x in pnl if x < 0), reverse=True)[:3])/gross_loss if gross_loss else None)


def diagnose(report):
    if report.get('kind') != 'daily_portfolio_research_v21':
        raise ValueError('expected daily portfolio report')
    days = [r['date'] for r in report['daily']]
    if not days or days != sorted(set(days)):
        raise ValueError('invalid daily calendar')
    index = {d:i for i,d in enumerate(days)}
    groups = defaultdict(list)
    rows, last_exit = [], {}
    for t in sorted(report['trades'], key=lambda x:(x['entry_date'], x['symbol'])):
        a, p = float(t['allocated']), float(t['realized_pnl'])
        cost = float(t['modeled_cost']) if t.get('modeled_cost') is not None else None
        if not math.isfinite(a) or a <= 0 or not math.isfinite(p) or (cost is not None and (not math.isfinite(cost) or cost < 0)):
            raise ValueError('invalid trade amounts')
        start, end = index[t['entry_date']], index[t['exit_date']]
        prior = last_exit.get(t['symbol'])
        if end < start or (prior is not None and prior > start):
            raise ValueError('invalid or overlapping trade')
        last_exit[t['symbol']] = end
        row = dict(pnl=p, cost=cost, **{'return':p/a})
        rows.append(row)
        strategy = t['strategy']
        groups[(strategy, 'all')].append(row)
        groups[(strategy, 'exit:'+t['exit_reason'])].append(row)
        groups[(strategy, 'holding_sessions:'+str(end-start+1))].append(row)
        groups[(strategy, 'reentry_0_to_5' if prior is not None and start-prior <= 5 else 'other_entry')].append(row)
    initial = float(report.get('settings', {}).get('capital', 100000))
    if not math.isfinite(initial) or initial <= 0 or not math.isclose(sum(r['pnl'] for r in rows), float(report['daily'][-1]['nav'])-initial, rel_tol=1e-8, abs_tol=1e-5):
        raise ValueError('trade PnL does not reconcile to NAV')
    total = summarize(rows)
    if total['modeled_costs'] is not None and not math.isclose(total['modeled_costs'], float(report['modeled_costs']), rel_tol=1e-8, abs_tol=1e-5):
        raise ValueError('trade costs do not reconcile')
    by_strategy = {}
    for (strategy, category), group in sorted(groups.items()):
        by_strategy.setdefault(strategy, {})[category] = summarize(group)
    return {'kind':'trade_diagnosis_v21', 'total':total, 'by_strategy':by_strategy,
            'limitations':['Descriptive completed trades only; exit groups are outcome-conditioned, not causal.',
                           'Returns use allocated capital; PnL-weighted profit factor differs from equal-trade payoff.',
                           'Missing legacy costs remain null. No parameter selection or live policy changes.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    result = diagnose(json.loads(args.input.read_text()))
    with args.output.open('x', encoding='utf-8') as f:
        json.dump(result, f, indent=2, allow_nan=False)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
