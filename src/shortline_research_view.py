"""Read-only projections of saved V2.1 research reports (no data downloads)."""
import json
import math
import os
import stat
from datetime import date
from pathlib import Path

MAX_BYTES = 8 * 1024 * 1024
REPORTS = {
    'portfolio': ('portfolio', 'daily_portfolio_research_v21'),
    'portfolio_refresh': ('portfolio_refresh', 'daily_portfolio_research_v21'),
    'attribution': ('attribution', 'portfolio_attribution_v21'),
    'diagnosis': ('diagnosis', 'trade_diagnosis_v21'),
    'experiments': ('experiments', 'portfolio_experiments_v21'),
    'entry': ('entry', 'portfolio_entry_experiments_v21'),
    'exit': ('exit', 'portfolio_exit_experiments_v21'),
    'regime': ('regime', 'portfolio_regime_experiments_v21'),
    'walkforward': ('walkforward2', 'exploratory_continuous_walk_forward_v21'),
    'cost_stress': ('cost_stress', 'walkforward_cost_stress_v21'),
    'cost_diagnostic': ('cost_diagnostic', 'walkforward_cost_stress_v21'),
    'quality': ('ohlc_verify4', 'ohlc_crosscheck_v21'),
    'overlay': ('ohlc_overlay', 'ohlc_research_overlay_v21'),
}
METRICS = ('terminal_return', 'max_drawdown', 'sharpe', 'sortino', 'profit_factor',
           'win_rate', 'trades', 'daily_observations')
ATTR = ('trades', 'net_pnl', 'modeled_costs', 'capital_return_contribution',
        'win_rate', 'profit_factor', 'mean_net_return', 'avg_win_return',
        'avg_loss_magnitude', 'payoff_ratio', 'worst_return')


def obj(x):
    if not isinstance(x, dict):
        raise ValueError('expected object')
    return x


def num(x):
    return x if type(x) in (int, float) and math.isfinite(x) else None


def fields(data, keys):
    return {k: num(obj(data).get(k)) for k in keys}


def label(x):
    return x[:300] if isinstance(x, str) else None


def labels(x):
    return [label(v) for v in x[:100] if isinstance(v, str)] if isinstance(x, list) else []


def read_json(root, name):
    # Caller can only choose fixed filenames; refuse symlinks and nonregular files.
    path = root / name
    if root.is_symlink() or path.is_symlink():
        raise ValueError('symlink refused')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    with os.fdopen(os.open(path, flags), 'rb') as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES:
            raise ValueError('invalid file size or type')
        raw = f.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError('report too large')
    return obj(json.loads(raw))


def cases(data):
    return {k: case(v) for k, v in obj(data).items()}


def case(data):
    d = obj(data)
    return {'status': label(d.get('status')), 'reason': label(d.get('reason')),
            'metrics': fields(d.get('metrics', {}), METRICS),
            'modeled_costs': num(d.get('modeled_costs', obj(d.get('attribution', {})).get('modeled_costs'))),
            'average_exposure': num(obj(d.get('capital_usage', {})).get('average_exposure'))}


def benchmarks(data):
    return {k: {'status': label(obj(v).get('status')), 'provider': label(v.get('provider')),
                'symbol': label(v.get('symbol')), 'price_basis': label(v.get('price_basis')),
                'metrics': fields(v.get('metrics', {}), METRICS),
                'excess_terminal_return': num(v.get('excess_terminal_return'))}
            for k, v in obj(data).items()}


def series(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 4000:
        raise ValueError('invalid daily series')
    out = []
    last = ''
    for r in rows:
        day = date.fromisoformat(r['date']).isoformat()
        vals = fields(r, ('nav', 'cash', 'market_value', 'drawdown'))
        if day <= last or any(v is None for v in vals.values()) or vals['nav'] <= 0:
            raise ValueError('invalid daily row')
        if not math.isclose(vals['cash'] + vals['market_value'], vals['nav'], rel_tol=1e-8, abs_tol=1e-5):
            raise ValueError('NAV does not reconcile')
        out.append({'date': day, **vals})
        last = day
    return out


def project(key, d):
    result = {'kind': d['kind'], 'start': label(d.get('start')), 'end': label(d.get('end')),
              'limitations': labels(d.get('limitations'))}
    if key in ('portfolio', 'portfolio_refresh'):
        result.update(case(d), daily=series(d['daily']), benchmarks=benchmarks(d.get('benchmarks', {})),
                      coverage_days_below_80pct=sum(num(r.get('coverage')) is not None and r['coverage'] < .8
                                                   for r in d.get('coverage', [])))
    elif key in ('attribution', 'diagnosis'):
        groups = obj(d['by_strategy'])
        result['by_strategy'] = {k: fields(v if key == 'attribution' else v['all'], ATTR) for k, v in groups.items()}
        if key == 'attribution':
            result['by_exit_reason'] = {k: fields(v, ATTR) for k, v in obj(d.get('by_exit_reason', {})).items()}
            result['turnover'] = fields(d, ('entry_allocation_turnover', 'reentries_within_5_sessions', 'trades_per_20_sessions'))
    elif key in ('quality', 'overlay', 'portfolio_refresh'):
        result['records'] = [dict(symbol=label(r.get('symbol')), date=label(r.get('date')),
                                  status=label(r.get('status')), reason=label(r.get('reason')),
                                  sources={k: label(obj(v).get('status')) for k, v in obj(r.get('sources', {})).items()})
                             for r in d.get('records', [])]
        result['candidate_count'] = num(d.get('candidate_count')) if key == 'quality' else len(d['patches'])
        result['unresolved_count'] = num(d.get('unresolved_count')) if key == 'quality' else len(d['quarantined'])
        result['atr_recheck'] = [dict(symbol=label(r.get('symbol')), signal_date=label(r.get('signal_date')),
                                     atr_recovered=r.get('atr_recovered') is True) for r in d.get('atr_recheck', [])]
    elif key in ('cost_stress', 'cost_diagnostic'):
        result['scenarios'] = {level + '% ' + name: case(s[name]) for level, s in obj(d['scenarios']).items()
                               for name in ('baseline', 'adaptive')}
    elif key == 'walkforward':
        result['scenarios'] = cases({k: d[k] for k in ('baseline', 'adaptive')})
    else:
        result['scenarios'] = {'baseline': case(d['baseline']), **cases(d['scenarios'])}
        result['benchmarks'] = benchmarks(d.get('benchmarks', {}))
    return result


def dashboard(root: Path, market: str):
    if market not in ('hk', 'us'):
        raise ValueError('invalid market')
    reports = {}
    for key, (suffix, kind) in REPORTS.items():
        if market == 'us' and key in ('quality', 'overlay'):
            continue
        name = f'{market}_{suffix}_v21.json'
        item = {'filename': name, 'state': 'missing', 'data': None}
        try:
            raw = read_json(root, name)
            if raw.get('kind') != kind or (raw.get('market') != market and
                                           not (key == 'diagnosis' and 'market' not in raw)):
                raise ValueError('wrong report kind or market')
            item.update(state='available', data=project(key, raw))
        except FileNotFoundError:
            pass
        except (ValueError, TypeError, KeyError, OverflowError, OSError, AttributeError):
            item['state'] = 'invalid'
        reports[key] = item
    return {'market': market, 'research_only': True, 'reports': reports}
