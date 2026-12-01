import { useCallback, useEffect, useState } from 'react';
import apiClient from '../../api';
import { toApiErrorMessage } from '../../api/error';
type Row = {symbol:string; strategy:string; score:number; raw_close:number; bar_date:string; adjusted_ma5:number; adjusted_ma10:number; adjusted_ma20:number; volume_ratio_prior20:number; daily_volatility_pct:number; unmet_conditions?:string[]; signal:string};
type Report = {run_id:string; market:string; mode:string; status:string; cutoff:string; created_at:number; valid_data_count:number; universe_size:number; selected_fallback:string|null; selected_fallbacks?:string[]; pool_regime?:string; pool_coverage?:number; candidates:Row[]; watchlist:Row[]};
const base='/api/v1/screening/pilot';
const regimes:Record<string,string>={defensive:'防守',mixed:'震盪',constructive:'偏強',insufficient_coverage:'資料覆蓋不足',small_sample:'樣本不足'};
const names:Record<string,string>={shrink_pullback_pilot:'縮量回踩',volume_breakout_pilot:'放量突破',trend_recovery_pilot:'趨勢修復'};
export default function ShortlinePilot(){
 const [market,setMarket]=useState('hk'),[mode,setMode]=useState('auto'),[limit,setLimit]=useState(5);
 const [report,setReport]=useState<Report|null>(null),[history,setHistory]=useState<Report[]>([]);
 const [task,setTask]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const refresh=useCallback(async()=>{try{setHistory((await apiClient.get<Report[]>(base+'/history')).data)}catch{setError('Unable to load HK/US history.')}},[]);
 useEffect(()=>{void refresh()},[refresh]);
 useEffect(()=>{
   if(!task)return;
   let disposed=false;let timer:ReturnType<typeof setTimeout>;
   const poll=async()=>{try{
     const {data}=await apiClient.get(base+'/tasks/'+encodeURIComponent(task));
     if(disposed)return;
     if(data.status==='completed'){setReport(data.result);setTask('');void refresh();}
     else if(['failed','cancelled'].includes(data.status)){setError(data.error||'Scan stopped');setTask('')}
     else timer=setTimeout(poll,3000);
   }catch{if(!disposed){setError('Task status unavailable. Check history later.');setTask('')}}};
   void poll();return()=>{disposed=true;clearTimeout(timer)};
 },[task,refresh]);
 const run=async()=>{setBusy(true);setError('');setNotice('');try{
   const {data}=await apiClient.post(base+'/run',{market,mode,limit});
   if(data.result){setReport(data.result);setNotice('Cached result');void refresh()}else setTask(data.task_id);
 }catch(e){setError(toApiErrorMessage(e, 'Scan request failed'))}finally{setBusy(false)}};
 const analyze=async(row:Row)=>{if(!report||!window.confirm('Submit one detailed analysis using your configured AI and search providers? No Telegram notification.'))return;
 setBusy(true);setError('');try{const {data}=await apiClient.post(base+'/analyze',{symbol:row.symbol,run_id:report.run_id});setNotice('Analysis queued: '+data.stock_code+' — view the main analysis task list.')}catch(e){setError(toApiErrorMessage(e, 'Analysis request failed'))}finally{setBusy(false)}};
 const csv=()=>{if(!report)return;
 const keys=['symbol','strategy','signal','score','raw_close','bar_date','adjusted_ma5','adjusted_ma10','adjusted_ma20','volume_ratio_prior20','daily_volatility_pct','unmet_conditions'] as const;
 const escape=(v:unknown)=>'"'+String(v??'').replace(/"/g,'""')+'"';
 const rows=[...report.candidates,...report.watchlist].map(r=>keys.map(k=>escape(r[k])).join(','));
 const url=URL.createObjectURL(new Blob(['\ufeff'+[keys.join(','),...rows].join('\n')],{type:'text/csv;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download='shortline-'+report.market+'-'+report.cutoff+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)};
 const table=(rows:Row[],qualified:boolean)=><div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr>{['#','Code','Strategy','Score','Close','Date','MA5','MA10','MA20','Volume ratio','Volatility %','Action / reason'].map(x=><th key={x} className="p-2 text-left">{x}</th>)}</tr></thead><tbody>{rows.map((r,i)=><tr key={r.symbol} className="border-t border-border">{[i+1,r.symbol,names[r.strategy]||r.strategy,r.score,r.raw_close,r.bar_date,r.adjusted_ma5,r.adjusted_ma10,r.adjusted_ma20,r.volume_ratio_prior20,r.daily_volatility_pct].map((v,j)=><td key={j} className="p-2">{v}</td>)}<td className="p-2">{qualified?<button disabled={busy||!!task} onClick={()=>void analyze(r)} className="underline">AI analysis</button>:r.unmet_conditions?.join(', ')}</td></tr>)}</tbody></table>{!rows.length&&<p className="p-2">No qualifying rows.</p>}</div>;
 return <section className="space-y-4 rounded-2xl border border-border bg-card p-4">
 <h2 className="text-lg font-bold">港美股短線選股 · HK/US V2.1 Pilot</h2>
 <p className="text-sm">Completed daily bars · curated pool (60 per market) · no AI calls during screening. Scores are not probabilities.</p>
 <div className="flex flex-wrap gap-3">
 <label>Market <select className="rounded border border-border bg-card p-2" value={market} onChange={e=>setMarket(e.target.value)}><option value="hk">港股 HK</option><option value="us">美股 US</option></select></label>
 <label>Strategy <select className="rounded border border-border bg-card p-2" value={mode} onChange={e=>setMode(e.target.value)}>{[['auto','自動策略'],['pullback','縮量回踩'],['breakout','放量突破'],['recovery','趨勢修復']].map(([v,t])=><option key={v} value={v}>{t}</option>)}</select></label>
 <label>Limit <select className="rounded border border-border bg-card p-2" value={limit} onChange={e=>setLimit(Number(e.target.value))}>{[3,5,10].map(n=><option key={n}>{n}</option>)}</select></label>
 <button disabled={busy||!!task} onClick={()=>void run()} className="rounded bg-cyan-600 px-4 py-2 text-white disabled:opacity-50">{task?'Scanning…':'Run HK/US screening'}</button></div>
 {error&&<p role="alert" className="text-red-500">{error}</p>}{notice&&<p role="status">{notice}</p>}
 {report&&<><p>{report.market.toUpperCase()} · {report.cutoff} · {report.status} · Data {report.valid_data_count}/{report.universe_size} · Fallback {(report.selected_fallbacks ?? (report.selected_fallback ? [report.selected_fallback] : [])).map(k=>names[k]||k).join(' → ')||'None'}</p>{report.pool_regime&&<p className="text-sm">股票池市況：{regimes[report.pool_regime]||report.pool_regime} · {report.pool_coverage!=null?`${(report.pool_coverage*100).toFixed(0)}% data coverage`:''} · heuristic, not a market index</p>}<button onClick={csv} className="rounded border border-border p-2">Export CSV</button><h3 className="font-bold">Qualified candidates</h3>{table(report.candidates,true)}<h3 className="font-bold">Watch only — not qualified</h3>{table(report.watchlist,false)}</>}
 <div><h3 className="font-bold">History</h3><button onClick={()=>void refresh()} className="underline">Refresh</button><div className="space-y-2">{history.map(r=><button key={r.run_id} onClick={()=>setReport(r)} className="block w-full rounded border border-border p-2 text-left">{new Date(r.created_at*1000).toLocaleString()} · {r.market.toUpperCase()} · {r.mode} · {r.candidates.length} candidates · {r.status}</button>)}</div></div>
 <p className="text-xs">AI analysis: at most 3 reserved submissions per rolling 24 hours from this entry, 60 seconds apart. Failed dispatches may consume a slot. One active task per server process. Other workflows and provider limits are separate.</p>
 </section>;
}
