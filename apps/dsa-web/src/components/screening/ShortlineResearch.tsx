import { useEffect, useState } from 'react';
import apiClient from '../../api';
import { useUiLanguage } from '../../contexts/UiLanguageContext';

type Numbers = Record<string, number | null>;
type Case = { status?: string | null; reason?: string | null; metrics: Numbers; modeled_costs?: number | null; average_exposure?: number | null };
type Daily = { date: string; nav: number; cash: number; market_value: number; drawdown: number };
type Benchmark = Case & { provider?: string; symbol?: string; price_basis?: string; excess_terminal_return?: number | null };
type Quality = { symbol: string; date: string; status: string; reason: string; sources: Record<string, string> };
type Data = Partial<Case> & {
  start?: string; end?: string; daily?: Daily[]; limitations?: string[];
  scenarios?: Record<string, Case>; benchmarks?: Record<string, Benchmark>;
  by_strategy?: Record<string, Numbers>; by_exit_reason?: Record<string, Numbers>; turnover?: Numbers;
  records?: Quality[]; candidate_count?: number; unresolved_count?: number;
  atr_recheck?: { symbol: string; signal_date: string; atr_recovered: boolean }[];
  coverage_days_below_80pct?: number;
};
type Report = { filename: string; state: 'available' | 'missing' | 'invalid'; data: Data | null };
type Holdout = { status: string; live_approved: false; protocol: {
  start: string; end: string; first_run_utc: string; frozen_commit: string;
  candidates: Record<string, string>; thresholds: Numbers; settings: Numbers; rules: string[];
}; assessment: null | { candidate: string; data_issues: string[]; failed_thresholds: string[]; baseline_metrics: Numbers; candidate_metrics: Numbers } };
type Response = { market: 'hk' | 'us'; research_only: true; reports: Record<string, Report>; holdout: Holdout };
const metricKeys = ['terminal_return', 'max_drawdown', 'sharpe', 'sortino', 'profit_factor', 'win_rate', 'trades', 'daily_observations'];
const attrKeys = ['trades', 'net_pnl', 'modeled_costs', 'win_rate', 'profit_factor', 'payoff_ratio', 'avg_win_return', 'avg_loss_magnitude', 'worst_return'];
const pctKeys = new Set(['terminal_return', 'max_drawdown', 'win_rate', 'average_exposure', 'avg_win_return', 'avg_loss_magnitude', 'worst_return']);
const metricNames: Record<string, string> = {
  terminal_return: '淨回報', max_drawdown: '最大回撤', sharpe: 'Sharpe', sortino: 'Sortino', profit_factor: 'Profit Factor',
  win_rate: '勝率', trades: '交易次數', daily_observations: '交易日', modeled_costs: '模擬成本', average_exposure: '平均持倉比例',
  net_pnl: '淨盈虧', payoff_ratio: '盈虧比', avg_win_return: '平均盈利', avg_loss_magnitude: '平均虧損', worst_return: '最差回報',
};
const reportNames: Record<string, string> = {
  portfolio: '投資組合基準', attribution: '盈利歸因', diagnosis: '交易診斷', experiments: '成本及策略實驗',
  entry: '入場研究', exit: '離場研究', regime: '市場環境配對', walkforward: 'Walk-forward', cost_stress: '成本壓力測試',
  cost_diagnostic: '成本診斷', quality: '價格交叉驗證', overlay: '價格修復研究',
};
function fmt(v: number | null | undefined, key = '') {
  if (v == null || !Number.isFinite(v)) return '—';
  if (pctKeys.has(key)) return (v * 100).toFixed(2) + '%';
  if (['trades', 'daily_observations'].includes(key)) return String(v);
  return v.toLocaleString(undefined, { maximumFractionDigits: 3 });
}
function Curve({ rows, field, caption }: { rows: Daily[]; field: 'nav' | 'market_value' | 'drawdown'; caption: string }) {
  const values = rows.map(r => r[field]);
  const lo = Math.min(...values), hi = Math.max(...values);
  const span = hi - lo || 1;
  const points = values.map((v, i) => (30 + 540 * i / Math.max(values.length - 1, 1)) + ',' + (130 - 100 * (v - lo) / span)).join(' ');
  return <figure className="min-w-0 rounded-lg border border-border p-2">
    <figcaption className="text-sm font-medium">{caption} · {fmt(values.at(-1), field === 'drawdown' ? 'max_drawdown' : '')}</figcaption>
    <svg role="img" aria-label={caption} viewBox="0 0 600 155" className="w-full text-cyan-600">
      <path d="M30 30 H570 M30 80 H570 M30 130 H570" stroke="currentColor" strokeOpacity=".18" fill="none"/>
      <polyline points={points} stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" fill="none"/>
      {values.length === 1 && <circle cx="30" cy="130" r="3" fill="currentColor"/>}
      <text x="30" y="20" fill="currentColor" fontSize="12">{fmt(hi, field === 'drawdown' ? 'max_drawdown' : '')}</text>
      <text x="30" y="150" fill="currentColor" fontSize="12">{fmt(lo, field === 'drawdown' ? 'max_drawdown' : '')}</text>
    </svg>
    <div className="flex justify-between text-xs"><span>{rows[0].date}</span><span>{rows.at(-1)?.date}</span></div>
  </figure>;
}
function MetricTable({ rows, keys, zh }: { rows: Record<string, Numbers>; keys: string[]; zh: boolean }) {
  return <div className="max-w-full overflow-x-auto"><table className="w-full text-sm">
    <thead><tr><th scope="col" className="p-2 text-left">{zh ? '項目' : 'Item'}</th>{keys.map(k => <th scope="col" className="whitespace-nowrap p-2 text-right" key={k}>{zh ? metricNames[k] || k : k.replaceAll('_', ' ')}</th>)}</tr></thead>
    <tbody>{Object.entries(rows).map(([name, metrics]) => <tr key={name} className="border-t border-border"><th scope="row" className="p-2 text-left font-normal">{name}</th>{keys.map(k => <td className="whitespace-nowrap p-2 text-right tabular-nums" key={k}>{fmt(metrics[k], k)}</td>)}</tr>)}</tbody>
  </table></div>;
}
function ReportPanel({ id, report, zh }: { id: string; report: Report; zh: boolean }) {
  const d = report.data;
  const rows = d?.daily;
  return <details className="min-w-0 rounded-xl border border-border p-3" open={id === 'portfolio' ? true : undefined}>
    <summary className="min-h-11 cursor-pointer font-semibold">{zh ? reportNames[id] || id : id.replaceAll('_', ' ')} · {report.state}{d?.status ? ' / ' + d.status : ''}</summary>
    <p className="break-all text-xs opacity-75">{report.filename} {d?.start && d.end ? ' · ' + d.start + ' — ' + d.end : ''}</p>
    {!d ? <p className="text-sm">{zh ? '報告未建立或不可讀，並非零回報。' : 'Report missing or invalid; not a zero return.'}</p> : <>
      {d.metrics && <><div className="my-3 grid grid-cols-2 gap-2 sm:grid-cols-4">{metricKeys.map(k => <div className="rounded-lg border border-border p-2" key={k}><div className="text-xs">{zh ? metricNames[k] : k.replaceAll('_', ' ')}</div><strong className="tabular-nums">{fmt(d.metrics?.[k], k)}</strong></div>)}</div><p>{zh ? '模擬交易成本' : 'Modeled transaction costs'}: {fmt(d.modeled_costs)}</p></>}
      {rows?.length ? <><div className="my-3 grid grid-cols-1 gap-2 lg:grid-cols-2"><Curve rows={rows} field="nav" caption={zh ? '每日 NAV（市場貨幣）' : 'Daily NAV (market currency)'}/><Curve rows={rows} field="drawdown" caption={zh ? '每日回撤' : 'Daily drawdown'}/><Curve rows={rows} field="market_value" caption={zh ? '每日持倉市值' : 'Daily position value'}/></div><p className="text-sm">{zh ? '最後交易日現金' : 'Last session cash'}: {fmt(rows.at(-1)?.cash)} · {zh ? '低於 80% 覆蓋日數' : 'Days below 80% coverage'}: {fmt(d.coverage_days_below_80pct)}</p>
      <details><summary className="min-h-11 cursor-pointer">{zh ? '每日帳簿' : 'Daily ledger'} ({rows.length})</summary><div className="max-h-80 overflow-auto"><MetricTable zh={zh} keys={['nav','cash','market_value','max_drawdown']} rows={Object.fromEntries(rows.map(r => [r.date, {nav:r.nav,cash:r.cash,market_value:r.market_value,max_drawdown:r.drawdown}]))}/></div></details></> : null}
      {d.benchmarks && <div className="my-3 space-y-2"><h4 className="font-semibold">{zh ? '市場基準（價格回報，不含股息）' : 'Market benchmarks (price return, no dividends)'}</h4>{Object.entries(d.benchmarks).map(([k,b]) => <div className="rounded border border-border p-2 text-sm" key={k}><p>{k} · {b.status || '—'} · {b.provider || '—'} · {b.symbol || '—'}</p><p>{zh ? '指數回報' : 'Benchmark return'} {fmt(b.metrics.terminal_return,'terminal_return')} · {zh ? '相對回報' : 'Excess return'} {fmt(b.excess_terminal_return,'terminal_return')}</p></div>)}</div>}
      {d.scenarios && <><MetricTable zh={zh} keys={[...metricKeys,'modeled_costs','average_exposure']} rows={Object.fromEntries(Object.entries(d.scenarios).map(([k,v]) => [k+' · '+(v.status || '—'),{...v.metrics,modeled_costs:v.modeled_costs??null,average_exposure:v.average_exposure??null}]))}/><p className="text-xs">{zh ? '零交易代表未入市，不代表通過盈利驗證。' : 'Zero trades means no entry, not a profitability pass.'}</p></>}
      {d.by_strategy && <><h4 className="mt-3 font-semibold">{zh ? '逐策略' : 'By strategy'}</h4><MetricTable zh={zh} keys={attrKeys} rows={d.by_strategy}/></>}
      {d.by_exit_reason && <><h4 className="mt-3 font-semibold">{zh ? '逐離場原因（描述性）' : 'By exit reason (descriptive)'}</h4><MetricTable zh={zh} keys={attrKeys} rows={d.by_exit_reason}/></>}
      {d.turnover && <dl className="my-2 text-sm">{Object.entries(d.turnover).map(([k,v]) => <div key={k}><dt>{k}</dt><dd>{fmt(v)}</dd></div>)}</dl>}
      {d.candidate_count != null && <p className="my-2">{zh ? '修復候選' : 'Repair candidates'}: {d.candidate_count} · {zh ? '仍隔離' : 'Quarantined'}: {d.unresolved_count ?? '—'}</p>}
      {d.records?.map(r => <article key={r.symbol+r.date} className="my-2 rounded border border-border p-2 text-sm"><strong>{r.symbol} · {r.date} · {r.status}</strong><p>{r.reason}</p>{Object.entries(r.sources).map(([k,v]) => <p key={k}>{k}: {v}</p>)}</article>)}
      {d.atr_recheck?.map(r => <p className="text-sm" key={r.symbol+r.signal_date}>{r.symbol} · {r.signal_date} · ATR {r.atr_recovered ? 'recovered (research)' : 'unresolved'}</p>)}
      {!!d.limitations?.length && <details className="mt-3 text-xs"><summary className="min-h-11 cursor-pointer">{zh ? '研究限制' : 'Limitations'}</summary><ul className="list-disc space-y-1 pl-5">{d.limitations.map((s,i) => <li key={i}>{s}</li>)}</ul></details>}
    </>}
  </details>;
}
export default function ShortlineResearch() {
  const zh = useUiLanguage().language !== 'en';
  const [market, setMarket] = useState<'hk' | 'us'>('hk');
  const [loaded, setLoaded] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [response, setResponse] = useState<Response | null>(null);
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!loaded) return;
    let active = true;
    const ctrl = new AbortController();
    apiClient.get<Response>('/api/v1/screening/pilot/research', { params: { market }, signal: ctrl.signal })
      .then(({data}) => { if (active) { if (data.market !== market || data.research_only !== true || !data.reports || !data.holdout) throw new Error('Invalid response'); setResponse(data); } })
      .catch(() => { if (active) setError(true); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; ctrl.abort(); };
  }, [market, refresh, loaded]);
  const reload = () => { setResponse(null); setError(false); setBusy(true); setLoaded(true); setRefresh(v => v + 1); };
  return <section className="min-w-0 space-y-3 rounded-2xl border border-border bg-card p-4">
    <h2 className="text-lg font-bold">{zh ? 'V2.1 投資研究 Dashboard（唯讀）' : 'V2.1 Research Dashboard (read only)'}</h2>
    <p className="text-sm">{zh ? '歷史回測及研究訊號，未通過正式盈利驗證。此頁不執行交易、AI、回測或策略升級。' : 'Historical research signals; profitability not established. This page never trades, calls AI, reruns backtests or promotes strategies.'}</p>
    <div className="flex flex-wrap items-center gap-3">
      <label>{zh ? '市場 ' : 'Market '}<select aria-label="Research market" className="min-h-11 rounded border border-border bg-card p-2" value={market} onChange={e => {setResponse(null);setError(false);setMarket(e.target.value === 'us' ? 'us' : 'hk');if(loaded)setBusy(true);}}><option value="hk">HK · HKD</option><option value="us">US · USD</option></select></label>
      <button className="min-h-11 rounded border border-border px-4" onClick={reload} disabled={busy}>{zh ? '讀取已保存報告' : 'Load saved reports'}</button>
    </div>
    {busy && <p role="status">{zh ? '讀取中…' : 'Loading…'}</p>}{error && <p role="alert">{zh ? '研究 API 讀取失敗，請檢查伺服器及重新讀取。' : 'Research API unavailable. Check server and retry.'}</p>}
    {response && response.market === market && <>
      {Object.entries(response.reports).map(([id,r]) => <ReportPanel key={market+id} id={id} report={r} zh={zh}/>)}
      <article className="space-y-2 rounded-xl border border-border p-3">
        <h3 className="font-semibold">{zh ? '獨立樣本驗證（鎖定）' : 'Frozen prospective holdout'} · {response.holdout.status}</h3>
        <p>{response.holdout.protocol.start} — {response.holdout.protocol.end}</p>
        <p>{zh ? '最早評估日（UTC）' : 'Earliest evaluation (UTC)'}: {response.holdout.protocol.first_run_utc}</p>
        <p className="break-words">{response.holdout.protocol.candidates[market]}</p>
        <p className="break-all text-xs">{response.holdout.protocol.frozen_commit}</p>
        <MetricTable zh={zh} keys={Object.keys(response.holdout.protocol.thresholds)} rows={{thresholds:response.holdout.protocol.thresholds}}/>
        <p className="text-sm">{zh ? '正式策略批准：否。初步通過不等同正式批准。' : 'Live approval: No. A preliminary pass is not live approval.'}</p>
        <ul className="list-disc space-y-1 pl-5 text-xs">{response.holdout.protocol.rules.map(r => <li key={r}>{r}</li>)}</ul>
        {response.holdout.assessment && <><MetricTable zh={zh} keys={metricKeys} rows={{baseline:response.holdout.assessment.baseline_metrics,candidate:response.holdout.assessment.candidate_metrics}}/><p>{[...response.holdout.assessment.data_issues,...response.holdout.assessment.failed_thresholds].join(' · ')}</p></>}
      </article>
    </>}
  </section>;
}
