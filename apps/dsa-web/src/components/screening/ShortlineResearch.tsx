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
  terminal_return: '淨回報', max_drawdown: '最大回撤', sharpe: '夏普比率（Sharpe）', sortino: '索提諾比率（Sortino）', profit_factor: '盈利因子（Profit Factor）',
  win_rate: '勝率', trades: '交易次數', daily_observations: '交易日', modeled_costs: '模擬成本', average_exposure: '平均持倉比例',
  nav: '資產淨值', cash: '現金', market_value: '持倉市值', min_daily_observations: '最少交易日', min_trades: '最少交易次數',
  net_pnl: '淨盈虧', payoff_ratio: '盈虧比', avg_win_return: '平均盈利', avg_loss_magnitude: '平均虧損', worst_return: '最差回報',
};
const reportNames: Record<string, string> = {
  portfolio: '原有投資組合基準', portfolio_refresh: '新版投資組合（補全指數）', attribution: '盈利歸因', diagnosis: '交易診斷', experiments: '成本及策略實驗',
  entry: '入場研究', exit: '離場研究', regime: '市場環境配對', walkforward: '滾動前推驗證（Walk-forward）', cost_stress: '成本壓力測試',
  cost_diagnostic: '成本診斷', quality: '價格交叉驗證', overlay: '價格修復研究',
};
const states: Record<string,string> = {
  available:'可讀取', missing:'未建立', invalid:'無效', complete:'完整', partial_data:'資料不完整',
  exact:'原指數', proxy:'替代指數', unavailable:'未能取得', candidate_only:'僅修復候選', unresolved:'未解決',
  not_started:'未開始', observing:'觀察中', inconclusive:'未能定論', baseline:'原有策略', candidate:'候選策略', adaptive:'自適應策略', thresholds:'驗收門檻',
};
const scenarioNames: Record<string,string> = {
  shrink_pullback_pilot:'縮量回踩', trend_recovery_pilot:'趨勢修復', volume_breakout_pilot:'放量突破',
  zero_cost:'零成本', lower_cost:'較低成本', higher_cost:'較高成本', top2_only:'只取首兩項',
  reward_risk:'風險回報比', relative_strength:'相對強度', non_defensive:'非防守環境',
  entry_atr_cap:'入場 ATR 上限', entry_momentum:'入場動能', entry_rsi_band:'入場 RSI 區間',
  take_profit_2atr:'2 ATR 止賺', trail_close_2atr:'2 ATR 追蹤止蝕', breakeven_1atr:'1 ATR 保本',
  regime_pair:'市場環境配對', regime_pair_volcap:'環境配對及波幅上限', regime_pair_take_profit:'環境配對及止賺',
  time_exit:'到期離場', gap_stop:'跳空止蝕', intraday_stop:'日內止蝕',
  entry_allocation_turnover:'入場資金周轉率', reentries_within_5_sessions:'五日內再次入場', trades_per_20_sessions:'每20日交易次數',
};
const groups = [
  {id:'portfolio',zh:'投資組合',en:'Portfolio',keys:['portfolio','portfolio_refresh']},
  {id:'diagnosis',zh:'交易診斷',en:'Trade diagnosis',keys:['attribution','diagnosis']},
  {id:'strategy',zh:'策略研究',en:'Strategy studies',keys:['experiments','entry','exit','regime','walkforward']},
  {id:'cost',zh:'成本及壓力',en:'Cost and stress',keys:['cost_stress','cost_diagnostic']},
  {id:'quality',zh:'數據品質',en:'Data quality',keys:['quality','overlay']},
];
const researchNotes: Record<string,string> = {
  'positive net return and improvement over baseline':'淨回報須為正數，並優於原有基準。',
  'both market benchmarks must be exact and not user CSV':'兩個市場基準均須為原指數，不接受使用者 CSV 作驗收基準。',
  'fixed candidate per market; no winner selection on holdout':'每個市場的候選策略已鎖定，不得以獨立驗證結果挑選勝出策略。',
  'insufficient trades or coverage is inconclusive':'交易次數或數據覆蓋率不足，結果未能定論。',
  'no live promotion; cost stress and benchmark excess need separate review':'不得自動提升為正式策略；成本壓力及超額回報須另行審查。',
  'current frozen universe, revised vendor histories and assumed fills remain limitations':'固定股票池、供應商修訂歷史數據及模擬成交假設仍是限制。',
  'same historical interval, not independent holdout':'使用相同歷史區間，並非獨立樣本驗證。',
  'no automated live policy change or best-scenario selection':'不自動改動正式策略或選取最佳情境。',
  'candidate only; no changes to original prices, ATR or policy':'僅修復候選，不更改原有價格、ATR 或策略。',
  'current downloads not original point-in-time snapshots':'目前下載的資料並非原始時點快照。',
  'provider consensus is evidence, not official exchange verification':'數據來源一致僅屬佐證，並非交易所官方核實。',
  'all available valid sources must agree; unresolved bars remain quarantined':'所有可用且有效的來源須一致；未解決價格仍被隔離。',
};
function ResearchNote({value,zh}:{value:string;zh:boolean}) {
  return zh && researchNotes[value] ? <span>{researchNotes[value]} <span lang="en" className="text-xs opacity-80">({value})</span></span> : <span>{value}</span>;
}
function reportLabel(id:string,zh:boolean) { return zh ? reportNames[id] || id : id.replaceAll('_',' '); }
function statusLabel(value:string|null|undefined,zh:boolean) { return value ? (zh ? states[value] || value : value) : '—'; }
function rowLabel(name:string,zh:boolean) {
  if (!zh) return name;
  return name.split(' · ').map(part=>{
    const cost = /^(\d+% )(.+)$/.exec(part);
    if(cost) return cost[1]+(states[cost[2]]||scenarioNames[cost[2]]||cost[2]);
    return states[part]||scenarioNames[part]||part;
  }).join(' · ');
}
function fmt(v: number | null | undefined, key = '') {
  if (v == null || !Number.isFinite(v)) return '—';
  if (pctKeys.has(key)) {
    const rendered = (v * 100).toFixed(2);
    return (rendered === '-0.00' ? '0.00' : rendered) + '%';
  }
  if (['trades', 'daily_observations'].includes(key)) return String(v);
  const options = { maximumFractionDigits: 3 };
  const rendered = v.toLocaleString(undefined, options);
  return rendered === (-0).toLocaleString(undefined, options) ? (0).toLocaleString(undefined, options) : rendered;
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
  return <div className="min-w-0 max-w-full">
    <p className="mb-1 text-xs text-secondary-text">{zh ? '向左右滑動查看全部欄位，首欄固定。' : 'Swipe or scroll sideways for all columns; the first column stays visible.'}</p>
    <div role="region" aria-label={zh?'可橫向滑動的數據表格':'Scrollable research table'} tabIndex={0} className="min-w-0 max-w-full overflow-x-auto overscroll-x-contain touch-auto rounded-lg border border-border">
    <table className="w-full text-sm">
    <thead><tr><th scope="col" className="sticky left-0 z-10 min-w-28 bg-card p-2 text-left">{zh ? '項目' : 'Item'}</th>{keys.map(k => <th scope="col" className="whitespace-nowrap p-2 text-right" key={k}>{zh ? metricNames[k] || k : k.replaceAll('_', ' ')}</th>)}</tr></thead>
    <tbody>{Object.entries(rows).map(([name, metrics]) => <tr key={name} className="border-t border-border"><th scope="row" className="sticky left-0 z-10 min-w-28 max-w-44 break-words bg-card p-2 text-left font-normal">{rowLabel(name,zh)}</th>{keys.map(k => <td className="whitespace-nowrap p-2 text-right tabular-nums" key={k}>{fmt(metrics[k], k)}</td>)}</tr>)}</tbody>
  </table></div></div>;
}
function PortfolioComparison({reports,zh}:{reports:Record<string,Report>;zh:boolean}) {
  const old=reports.portfolio?.data, fresh=reports.portfolio_refresh?.data;
  if(!reports.portfolio_refresh) return null;
  const aligned=!!old?.daily?.length && !!fresh?.daily?.length && old.daily.length===fresh.daily.length &&
    old.daily.every((r,i)=>r.date===fresh.daily?.[i]?.date);
  const diff:Numbers={};
  if(aligned && old?.metrics && fresh?.metrics) {
    for(const k of metricKeys) {
      const a=old.metrics[k], b=fresh.metrics[k];
      diff[k]=typeof a==='number' && typeof b==='number' ? b-a : null;
    }
  }
  return <article className="min-w-0 space-y-2 rounded-xl border border-border p-3">
    <h3 className="font-semibold">{zh?'新舊回測比較':'Original vs refreshed portfolio'}</h3>
    <p className="text-xs">{zh?'保留原有報告；只比較每日日期完全一致的結果。差異不代表策略升級。':'Original report retained; differences require identical daily dates. Not a strategy upgrade.'}</p>
    {aligned && old?.metrics && fresh?.metrics ? <>
      <MetricTable zh={zh} keys={metricKeys} rows={{[zh?'原有報告':'Original']:old.metrics,[zh?'新版報告':'Refreshed']:fresh.metrics,[zh?'新版減原有':'Refreshed minus original']:diff}}/>
      <p className="text-xs">{zh?'差異列的百分比數值須讀作百分點。':'Read percentages in the difference row as percentage points.'}</p>
    </> : <p>{zh?'資料未齊或日期不一致，不計算差異。':'Missing reports or mismatched daily dates; differences withheld.'}</p>}
    {['^HSI','^HSTECH'].map(k=><p key={k} className="break-words text-sm">{k}: {statusLabel(old?.benchmarks?.[k]?.status,zh)} → {statusLabel(fresh?.benchmarks?.[k]?.status,zh)} · {fresh?.benchmarks?.[k]?.provider || '—'}</p>)}
  </article>;
}
function ReportPanel({ id, report, zh }: { id: string; report: Report; zh: boolean }) {
  const d = report.data;
  const rows = d?.daily;
  return <details id={"research-"+id} className="min-w-0 max-w-full scroll-mt-4 rounded-xl border border-border p-3" open={id === 'portfolio' ? true : undefined}>
    <summary className="min-h-11 cursor-pointer font-semibold">{reportLabel(id,zh)} · {statusLabel(report.state,zh)}{d?.status ? ' / ' + statusLabel(d.status,zh) : ''}</summary>
    <p className="break-all text-xs opacity-75">{report.filename} {d?.start && d.end ? ' · ' + d.start + ' — ' + d.end : ''}</p>
    {!d ? <p className="text-sm">{zh ? '報告未建立或不可讀，並非零回報。' : 'Report missing or invalid; not a zero return.'}</p> : <>
      {d.metrics && <><div className="my-3 grid grid-cols-2 gap-2 md:grid-cols-4">{metricKeys.map(k => <div className="rounded-lg border border-border p-2" key={k}><div className="text-xs">{zh ? metricNames[k] : k.replaceAll('_', ' ')}</div><strong className="tabular-nums">{fmt(d.metrics?.[k], k)}</strong></div>)}</div><p>{zh ? '模擬交易成本' : 'Modeled transaction costs'}: {fmt(d.modeled_costs)}</p></>}
      {rows?.length ? <><div className="my-3 grid grid-cols-1 gap-2 lg:grid-cols-2"><Curve rows={rows} field="nav" caption={zh ? '每日資產淨值 NAV（市場貨幣）' : 'Daily NAV (market currency)'}/><Curve rows={rows} field="drawdown" caption={zh ? '每日回撤' : 'Daily drawdown'}/><Curve rows={rows} field="market_value" caption={zh ? '每日持倉市值' : 'Daily position value'}/></div><p className="text-sm">{zh ? '最後交易日現金' : 'Last session cash'}: {fmt(rows.at(-1)?.cash)} · {zh ? '低於 80% 覆蓋日數' : 'Days below 80% coverage'}: {fmt(d.coverage_days_below_80pct)}</p>
      <details><summary className="min-h-11 cursor-pointer">{zh ? '每日帳簿' : 'Daily ledger'} ({rows.length})</summary><div className="max-h-80 overflow-auto"><MetricTable zh={zh} keys={['nav','cash','market_value','max_drawdown']} rows={Object.fromEntries(rows.map(r => [r.date, {nav:r.nav,cash:r.cash,market_value:r.market_value,max_drawdown:r.drawdown}]))}/></div></details></> : null}
      {d.benchmarks && <div className="my-3 space-y-2"><h4 className="font-semibold">{zh ? '市場基準（價格回報，不含股息）' : 'Market benchmarks (price return, no dividends)'}</h4>{Object.entries(d.benchmarks).map(([k,b]) => <div className="rounded border border-border p-2 text-sm" key={k}><p>{k} · {statusLabel(b.status,zh)} · {b.provider || '—'} · {b.symbol || '—'}</p><p>{zh ? '指數回報' : 'Benchmark return'} {fmt(b.metrics.terminal_return,'terminal_return')} · {zh ? '相對回報' : 'Excess return'} {fmt(b.excess_terminal_return,'terminal_return')}</p></div>)}</div>}
      {d.scenarios && <><MetricTable zh={zh} keys={[...metricKeys,'modeled_costs','average_exposure']} rows={Object.fromEntries(Object.entries(d.scenarios).map(([k,v]) => [k+' · '+(v.status || '—'),{...v.metrics,modeled_costs:v.modeled_costs??null,average_exposure:v.average_exposure??null}]))}/><p className="text-xs">{zh ? '零交易代表未入市，不代表通過盈利驗證。' : 'Zero trades means no entry, not a profitability pass.'}</p></>}
      {d.by_strategy && <><h4 className="mt-3 font-semibold">{zh ? '逐策略' : 'By strategy'}</h4><MetricTable zh={zh} keys={attrKeys} rows={d.by_strategy}/></>}
      {d.by_exit_reason && <><h4 className="mt-3 font-semibold">{zh ? '逐離場原因（描述性）' : 'By exit reason (descriptive)'}</h4><MetricTable zh={zh} keys={attrKeys} rows={d.by_exit_reason}/></>}
      {d.turnover && <dl className="my-2 text-sm">{Object.entries(d.turnover).map(([k,v]) => <div key={k}><dt>{rowLabel(k,zh)}</dt><dd>{fmt(v)}</dd></div>)}</dl>}
      {d.candidate_count != null && <p className="my-2">{zh ? '修復候選' : 'Repair candidates'}: {d.candidate_count} · {zh ? '仍隔離' : 'Quarantined'}: {d.unresolved_count ?? '—'}</p>}
      {d.records?.map(r => <article key={r.symbol+r.date} className="my-2 rounded border border-border p-2 text-sm"><strong>{r.symbol} · {r.date} · {statusLabel(r.status,zh)}</strong><p><ResearchNote value={r.reason} zh={zh}/></p>{Object.entries(r.sources).map(([k,v]) => <p key={k}>{k}: {v}</p>)}</article>)}
      {d.atr_recheck?.map(r => <p className="text-sm" key={r.symbol+r.signal_date}>{r.symbol} · {r.signal_date} · ATR {r.atr_recovered ? (zh?'已恢復（研究）':'recovered (research)') : statusLabel('unresolved',zh)}</p>)}
      {!!d.limitations?.length && <details className="mt-3 text-xs"><summary className="min-h-11 cursor-pointer">{zh ? '研究限制' : 'Limitations'}</summary><ul className="list-disc space-y-1 pl-5">{d.limitations.map((s,i) => <li key={i}><ResearchNote value={s} zh={zh}/></li>)}</ul></details>}
      <a className="mt-3 inline-flex min-h-11 items-center text-sm underline underline-offset-4" href="#research-navigation" onClick={e=>{const el=document.getElementById('research-navigation');if(el){e.preventDefault();el.scrollIntoView({block:'start'});}}}>{zh?'返回研究報告導航':'Back to report navigation'}</a>
    </>}
  </details>;
}
export default function ShortlineResearch() {
  const {language,setLanguage}=useUiLanguage();
  const zh=language!=='en';
  const [group,setGroup]=useState('all');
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
  return <section lang={zh?'zh-Hant-HK':'en'} className="min-w-0 max-w-full space-y-3 rounded-2xl border border-border bg-card p-3 sm:p-4">
    <h2 className="text-lg font-bold">{zh ? 'V2.1 投資研究 Dashboard（唯讀）' : 'V2.1 Research Dashboard (read only)'}</h2>
    <p className="text-sm">{zh ? '歷史回測及研究訊號，未通過正式盈利驗證。此頁不執行交易、AI、回測或策略升級。' : 'Historical research signals; profitability not established. This page never trades, calls AI, reruns backtests or promotes strategies.'}</p>
    <div className="flex flex-wrap items-center gap-3">
      <label>{zh?'研究介面語言 ':'Research language '}<select aria-label="Research language" value={zh?'zh':'en'} onChange={e=>setLanguage(e.target.value==='en'?'en':'zh')} className="min-h-11 rounded border border-border bg-card p-2"><option value="zh">繁體中文</option><option value="en">English</option></select></label>
      <label>{zh ? '市場 ' : 'Market '}<select aria-label="Research market" className="min-h-11 rounded border border-border bg-card p-2" value={market} onChange={e => {setResponse(null);setError(false);setGroup('all');setMarket(e.target.value === 'us' ? 'us' : 'hk');if(loaded)setBusy(true);}}><option value="hk">{zh?'港股 · HKD':'HK · HKD'}</option><option value="us">{zh?'美股 · USD':'US · USD'}</option></select></label>
      <button className="min-h-11 rounded border border-border px-4" onClick={reload} disabled={busy}>{zh ? '讀取已保存報告' : 'Load saved reports'}</button>
    </div>
    {busy && <p role="status">{zh ? '讀取中…' : 'Loading…'}</p>}{error && <p role="alert">{zh ? '研究 API 讀取失敗，請檢查伺服器及重新讀取。' : 'Research API unavailable. Check server and retry.'}</p>}
    {response && response.market === market && <>
      <aside role="note" className="space-y-1 rounded-xl border border-border bg-surface p-3 text-sm">
        <h3 className="font-semibold">{zh?'研究風險及資料品質':'Research risk and data quality'}</h3>
        <p>{zh?'歷史表現不代表未來回報。未證實盈利，不構成買入建議。':'Past performance does not predict future returns. Profitability is unproven; no buy recommendation.'}</p>
        <p>{zh?'未建立、無效或不完整的報告不等於零回報；零交易不代表通過驗證。':'Missing, invalid or partial reports are not zero returns; zero trades are not a pass.'}</p>
        <p>{zh?'原指數與替代指數須分開理解；修復候選仍屬研究資料。':'Exact benchmarks and proxies are distinct; repair candidates remain research data.'}</p>
        {Object.entries(response.reports).filter(([,r])=>r.state!=='available'||r.data?.status==='partial_data').map(([id,r])=><p key={id}>{reportLabel(id,zh)}: {statusLabel(r.state,zh)}{r.data?.status?' / '+statusLabel(r.data.status,zh):''}</p>)}
      </aside>
      <nav id="research-navigation" aria-label={zh?'研究報告分類':'Research report categories'} className="space-y-2 rounded-xl border border-border p-3">
        <div className="flex flex-wrap gap-2">
          {[{id:'all',zh:'全部',en:'All reports',keys:[]},...groups.filter(g=>g.keys.some(k=>k in response.reports)),{id:'holdout',zh:'獨立驗證',en:'Holdout',keys:[]}].map(g=><button type="button" key={g.id} aria-pressed={group===g.id} className={'min-h-11 rounded-lg border border-border px-3 text-sm '+(group===g.id?'bg-hover font-bold':'')} onClick={()=>setGroup(g.id)}>{zh?g.zh:g.en}</button>)}
        </div>
        {group!=='holdout' && <div className="flex flex-wrap gap-x-3 gap-y-2 text-sm">
          {Object.keys(response.reports).filter(id=>group==='all'||groups.find(g=>g.id===group)?.keys.includes(id)).map(id=><a className="inline-flex min-h-11 items-center underline underline-offset-4" key={id} href={'#research-'+id} onClick={e=>{const el=document.getElementById('research-'+id) as HTMLDetailsElement|null;if(el){e.preventDefault();el.open=true;el.scrollIntoView({block:'start'});}}}>{reportLabel(id,zh)}</a>)}
        </div>}
      </nav>
      {(group==='all'||group==='portfolio') && <PortfolioComparison reports={response.reports} zh={zh}/>}
      {Object.entries(response.reports).filter(([id])=>group==='all'||groups.find(g=>g.id===group)?.keys.includes(id)).map(([id,r])=><ReportPanel key={market+id} id={id} report={r} zh={zh}/>)}
      {(group==='all'||group==='holdout') &&
      <article className="space-y-2 rounded-xl border border-border p-3">
        <h3 className="font-semibold">{zh ? '獨立樣本驗證（鎖定）' : 'Frozen prospective holdout'} · {statusLabel(response.holdout.status,zh)}</h3>
        <p>{response.holdout.protocol.start} — {response.holdout.protocol.end}</p>
        <p>{zh ? '最早評估日（UTC）' : 'Earliest evaluation (UTC)'}: {response.holdout.protocol.first_run_utc}</p>
        <p className="break-words">{rowLabel(response.holdout.protocol.candidates[market],zh)}{zh?' · '+response.holdout.protocol.candidates[market]:''}</p>
        <p className="break-all text-xs">{response.holdout.protocol.frozen_commit}</p>
        <MetricTable zh={zh} keys={Object.keys(response.holdout.protocol.thresholds)} rows={{thresholds:response.holdout.protocol.thresholds}}/>
        <p className="text-sm">{zh ? '正式策略批准：否。初步通過不等同正式批准。' : 'Live approval: No. A preliminary pass is not live approval.'}</p>
        <ul className="list-disc space-y-1 pl-5 text-xs">{response.holdout.protocol.rules.map(r => <li key={r}><ResearchNote value={r} zh={zh}/></li>)}</ul>
        {response.holdout.assessment && <><MetricTable zh={zh} keys={metricKeys} rows={{baseline:response.holdout.assessment.baseline_metrics,candidate:response.holdout.assessment.candidate_metrics}}/><p>{[...response.holdout.assessment.data_issues,...response.holdout.assessment.failed_thresholds].map((value,i)=><span key={i}>{i>0?' · ':''}<ResearchNote value={value} zh={zh}/></span>)}</p></>}
      </article>}
    </>}
  </section>;
}
