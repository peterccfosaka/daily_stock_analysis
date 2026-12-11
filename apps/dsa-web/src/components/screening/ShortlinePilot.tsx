import { useCallback, useEffect, useRef, useState } from 'react';
import apiClient from '../../api';
import { toApiErrorMessage, isApiRequestError } from '../../api/error';
import { useUiLanguage } from '../../contexts/UiLanguageContext';
import PilotReferences from './PilotReferences';
import PilotAiHistory from './PilotAiHistory';
import { pilotStockName } from './pilotStockNames';
import PilotDataQuality, { type PilotQualityReport } from './PilotDataQuality';
type Row = {symbol:string; strategy:string; score:number; raw_close:number; bar_date:string; adjusted_ma5:number; adjusted_ma10:number; adjusted_ma20:number; volume_ratio_prior20:number; daily_volatility_pct:number; unmet_conditions?:string[]; signal:string; rsi14?:number|null; macd_adjusted?:number|null; macd_signal_adjusted?:number|null; macd_histogram_adjusted?:number|null; atr14_raw?:number|null; atr_pct?:number|null; risk_reference_close?:number|null; illustrative_stop?:number|null; prior20_resistance?:number|null; reward_risk_ratio?:number|null; risk_status?:string};
type Report = PilotQualityReport & {run_id:string; market:string; mode:string; status:string; cutoff:string; created_at:number; valid_data_count:number; universe_size:number; selected_fallback:string|null; selected_fallbacks?:string[]; pool_regime?:string; pool_coverage?:number; data_failures?:Record<string,string>; candidates:Row[]; watchlist:Row[]};
const base='/api/v1/screening/pilot';
const regimes:Record<string,string>={defensive:'防守',mixed:'震盪',constructive:'偏強',insufficient_coverage:'資料覆蓋不足',small_sample:'樣本不足'};
const names:Record<string,string>={shrink_pullback_pilot:'縮量回踩',volume_breakout_pilot:'放量突破',trend_recovery_pilot:'趨勢修復'};
export default function ShortlinePilot(){
 const {language}=useUiLanguage();
 const zh=language!=='en';
 const t=(tc:string,en:string)=>zh?tc:en;
 const strategyName=(k:string)=>(zh?names:({shrink_pullback_pilot:'Volume Contraction Pullback',volume_breakout_pilot:'Volume Breakout',trend_recovery_pilot:'Trend Recovery'} as Record<string,string>))[k]||k;
 const regimeName=(k:string)=>(zh?regimes:({defensive:'Defensive',mixed:'Range-bound',constructive:'Constructive',insufficient_coverage:'Insufficient coverage',small_sample:'Small sample'} as Record<string,string>))[k]||k;
 const modeName=(k:string)=>({auto:t('自動策略','Auto Strategy'),pullback:strategyName('shrink_pullback_pilot'),breakout:strategyName('volume_breakout_pilot'),recovery:strategyName('trend_recovery_pilot')} as Record<string,string>)[k]||k;
 const statusName=(k:string)=>({complete:t('完整','Complete'),partial_data:t('部分數據','Partial Data')} as Record<string,string>)[k]||k;
 const diagnosticName=(code:string)=>({
   illustrative_only:t('僅供風險情境參考','Illustrative scenario only'),
   pullback_outside_band:t('回踩幅度超出策略範圍','Pullback outside permitted range'),
   price_outside_MA20_band:t('價格超出 MA20 策略範圍','Price outside MA20 band'),
   individual_retry:t('個別重新下載通過驗證','Individual retry validated'),
   individual_retry_failed:t('個別重新下載未通過驗證','Individual retry failed'),
   repair_failed:t('價格修復失敗','Price repair failed'),
   missing_ticker:t('股票數據未能取得','Ticker data unavailable'),
   repair_basis_unverified:t('修復價格基準未核實','Repaired price basis unverified'),
   confirmed_suspension:t('已確認歷史停牌；不適用策略','Confirmed historical suspension; strategy ineligible'),
   unverified_zero_volume:t('零成交量未核實','Unverified zero volume')
 } as Record<string,string>)[code]||code;
 const errorLabel=(raw:string)=>({
   'Unable to load HK/US history: invalid response.':t('港美股歷史紀錄格式無效，未能讀取。','Unable to load HK/US history: invalid response.'),
   'Unable to load HK/US history.':t('未能讀取港美股歷史紀錄。','Unable to load HK/US history.'),
   'Scan stopped':t('篩選已停止。','Scan stopped'),
   'Task status unavailable. Check history later.':t('未能確認任務狀態，請稍後查看歷史紀錄。','Task status unavailable. Check history later.'),
   'Scan request failed':t('未能提交篩選要求。','Scan request failed')
 } as Record<string,string>)[raw]??t('篩選或資料讀取出現問題，請查看原始診斷。','Screening or data request failed; see original diagnostic.');
 const failureName=(result:Report,ticker:string,raw:string)=>{
   const entries=result.data_recovery?.filter(e=>e.symbol===ticker&&!e.strategy_eligible)??[];
   const reasons=[...new Set(entries.map(e=>e.reason))];
   const specific=reasons.length===1&&['repair_basis_unverified','confirmed_suspension','unverified_zero_volume'].includes(reasons[0])?reasons[0]:raw;
   return diagnosticName(specific);
 };
 const [historical,setHistorical]=useState(false);
 const [market,setMarket]=useState('hk'),[mode,setMode]=useState('auto'),[limit,setLimit]=useState(5);
 const [layout,setLayout]=useState<'cards'|'table'>('cards');
 const [report,setReport]=useState<Report|null>(null),[history,setHistory]=useState<Report[]>([]);
 const [task,setTask]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const [readiness,setReadiness]=useState<{enabled:boolean;reason:string;billing_verified?:boolean;budgets:{available:boolean;active_research_claims?:number;running_claims?:{run_id:string;symbol:string;created_at:number}[];recent_recoveries?:{run_id:string;symbol:string;created_at:number;recovered_at:number;reason:string}[];submission?:{reserved:number;limit:number;available_now?:boolean};providers?:Record<string,{reserved:number;limit:number;available_now:boolean}>}}|null>(null);
 const [readinessLoading,setReadinessLoading]=useState(false),[readinessError,setReadinessError]=useState(false);
 const loadReadiness=async()=>{setReadinessLoading(true);setReadinessError(false);
 try{const {data}=await apiClient.get(base+'/ai-readiness');
 if(!data||typeof data.enabled!=='boolean'||typeof data.reason!=='string'||typeof data.budgets?.available!=='boolean')throw Error('invalid readiness');
 setReadiness(data)}catch{setReadiness(null);setReadinessError(true)}finally{setReadinessLoading(false)}};
 const [aiTask,setAiTask]=useState(''),[aiState,setAiState]=useState(''),[aiSymbol,setAiSymbol]=useState('');
 const aiMessage=(code:string)=>({
   pending:t('研究任務排隊中','Research queued'),
   processing:t('研究任務執行中','Research running'),
   cancel_requested:t('正在等待取消','Cancellation requested'),
   cancelled:t('研究任務已取消','Research cancelled'),
   model_validated:t('研究已保存；模型輸出通過結構檢查','Research saved; model output validated'),
   deterministic_fallback:t('研究已保存；程式摘要，非 AI 分析','Research saved; deterministic summary, not AI analysis'),
   research_already_claimed:t('此股票研究已登記，請查看研究歷史','Research already claimed; check saved history'),
   research_provider_budget_blocked:t('供應商額度或冷卻限制，未提交分析','Provider budget or cooldown blocked submission'),
   research_submission_budget_blocked:t('分析提交額度或間隔限制','Submission budget or cooldown reached'),
   unavailable:t('任務狀態未能確認，請手動查看研究歷史；不會自動重試','Task status unconfirmed; check saved history manually. No automatic retry.'),
   pilot_emergency_stop:t('已啟動緊急停用','Emergency stop active'),
   pilot_ai_disabled:t('AI 研究尚未啟用','AI research is not enabled'),
   pilot_runtime_guard_pending:t('AI 安全驗收尚未完成','AI safety acceptance is pending'),
   pilot_gemini_missing:t('Gemini 尚未配置','Gemini is not configured'),
   pilot_tavily_missing:t('Tavily 尚未配置','Tavily is not configured'),
   pilot_provider_config:t('供應商設定未通過安全檢查','Provider configuration rejected'),
   pilot_credential_config:t('Pilot 每個供應商須配置一個有效格式的密鑰','Pilot requires one correctly formatted key per provider'),
   pilot_busy:t('已有研究任務進行中','A research task is already active'),
   pilot_data_unverified:t('數據尚未核實或已過期，請重新篩選','Data stale or unverified; run a fresh scan'),
   pilot_not_qualified:t('此股票不符合研究資格','Candidate not eligible for research'),
   pilot_dispatch_failed:t('任務未能派發','Research dispatch failed'),
   pilot_research_failed:t('研究未完成，請查看研究歷史','Research did not complete; check saved history'),
   failed:t('研究未完成，請查看研究歷史','Research did not complete; check saved history')
 } as Record<string,string>)[code]??t('研究狀態未能確認','Research status unconfirmed');
 useEffect(()=>{
   if(!aiTask)return;
   let disposed=false,attempts=0;let timer:ReturnType<typeof setTimeout>;
   const poll=async()=>{try{
     const {data}=await apiClient.get(base+'/ai-tasks/'+encodeURIComponent(aiTask));
     if(disposed)return;
     attempts++;
     if(data.status==='completed'){
       setAiState(['model_validated','deterministic_fallback'].includes(data.outcome)?data.outcome:'failed');setAiTask('');
     }else if(data.status==='failed'||data.status==='cancelled'){
       setAiState(data.status==='cancelled'?'cancelled':data.error||'failed');setAiTask('');
     }else if(['pending','processing','cancel_requested'].includes(data.status)&&attempts<60){
       setAiState(data.status);timer=setTimeout(poll,3000);
     }else{setAiState('unavailable');setAiTask('')}
   }catch{if(!disposed){setAiState('unavailable');setAiTask('')}}};
   void poll();return()=>{disposed=true;clearTimeout(timer)};
 },[aiTask]);
 const refresh=useCallback(async()=>{try{const {data}=await apiClient.get<Report[]>(base+'/history');if(!Array.isArray(data)){setHistory([]);setError('Unable to load HK/US history: invalid response.');return;}setHistory(data.filter(r=>r&&typeof r.run_id==='string'&&typeof r.market==='string'&&Array.isArray(r.candidates)&&Array.isArray(r.watchlist)))}catch{setError('Unable to load HK/US history.')}},[]);
 useEffect(()=>{void refresh()},[refresh]);
 useEffect(()=>{
   if(!task)return;
   let disposed=false;let timer:ReturnType<typeof setTimeout>;
   const poll=async()=>{try{
     const {data}=await apiClient.get(base+'/tasks/'+encodeURIComponent(task));
     if(disposed)return;
     if(data.status==='completed'){setHistorical(false);setReport(data.result);setTask('');void refresh();}
     else if(['failed','cancelled'].includes(data.status)){setError(data.error||'Scan stopped');setTask('')}
     else timer=setTimeout(poll,3000);
   }catch{if(!disposed){setError('Task status unavailable. Check history later.');setTask('')}}};
   void poll();return()=>{disposed=true;clearTimeout(timer)};
 },[task,refresh]);
 const run=async()=>{setBusy(true);setHistorical(true);setError('');setNotice('');try{
   const {data}=await apiClient.post(base+'/run',{market,mode,limit});
   if(data.result){setHistorical(false);setReport(data.result);setNotice('Cached result');void refresh()}else setTask(data.task_id);
 }catch(e){setError(toApiErrorMessage(e, 'Scan request failed'))}finally{setBusy(false)}};
 const eligible=!!report&&!historical&&!busy&&!task&&report.market===market&&report.mode===mode&&report.data_quality_status==='Verified'&&report.strategy_eligible===true&&report.status==='complete';
 // AI eligibility is separate from screening and CSV eligibility.
 const aiReady=readiness?.enabled===true&&readiness.billing_verified===true&&!readinessLoading&&!readinessError
   &&readiness.budgets.available===true
   &&(readiness.budgets.active_research_claims===undefined||readiness.budgets.active_research_claims===0)
   &&readiness.budgets.providers?.gemini?.available_now===true
   &&readiness.budgets.providers?.tavily?.available_now===true
   &&readiness.budgets.submission?.available_now===true
   &&Number.isSafeInteger(readiness.budgets.submission.reserved)
   &&Number.isSafeInteger(readiness.budgets.submission.limit)
   &&readiness.budgets.submission.reserved>=0
   &&readiness.budgets.submission.limit>0
   &&readiness.budgets.submission.reserved<readiness.budgets.submission.limit;
 const aiBlockedLabel=readiness&&!readiness.enabled?aiMessage(readiness.reason):t('請先確認 AI 安全及額度狀態','Check AI safety and quota status first');
 const aiSubmitting=useRef(false);
 const analyze=async(row:Row)=>{if(aiSubmitting.current||!report||!eligible||!aiReady||busy||aiTask||!window.confirm(t('提交一次獨立研究？可能消耗 AI 及搜尋額度，不會發送 Telegram 通知。','Submit one independent research task? AI and search quota may be consumed. No Telegram notification.')))return;
 aiSubmitting.current=true;
 // Consume the advisory snapshot even if dispatch fails; require an explicit refresh.
 setReadiness(null);
 setBusy(true);setError('');setNotice('');setAiState('');setAiSymbol(row.symbol);
 try{const {data}=await apiClient.post(base+'/analyze',{symbol:row.symbol,run_id:report.run_id});
 if(typeof data.task_id!=='string'||!data.task_id){setAiState('unavailable');return}
 setAiTask(data.task_id);setAiState('pending');
 }catch(e){setAiState(isApiRequestError(e)?e.parsedError.code||'failed':'failed')}finally{aiSubmitting.current=false;setBusy(false)}};

 const csv=()=>{if(!report||!eligible)return;
 const keys=['symbol','strategy','signal','score','raw_close','bar_date','adjusted_ma5','adjusted_ma10','adjusted_ma20','volume_ratio_prior20','daily_volatility_pct','rsi14','macd_adjusted','macd_signal_adjusted','macd_histogram_adjusted','atr14_raw','atr_pct','risk_reference_close','illustrative_stop','prior20_resistance','reward_risk_ratio','risk_status','unmet_conditions'] as const;
 const escape=(v:unknown)=>'"'+String(v??'').replace(/"/g,'""')+'"';
 const rows=[...report.candidates,...report.watchlist].map(r=>keys.map(k=>escape(r[k])).join(','));
 const url=URL.createObjectURL(new Blob(['\ufeff'+[keys.join(','),...rows].join('\n')],{type:'text/csv;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download='shortline-'+report.market+'-'+report.cutoff+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)};
 const table=(rows:Row[],qualified:boolean)=><div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr>{['#',t('股票代號','Code'),t('策略','Strategy'),t('評分','Score'),t('收市價','Close'),t('交易日','Date'),'MA5','MA10','MA20',t('成交量比例','Volume ratio'),t('波幅 %','Volatility %'),t('RSI／MACD 柱狀值','RSI / MACD histogram'),t('ATR／情境風險','ATR / scenario risk'),t('操作／原因','Action / reason')].map(x=><th key={x} className="p-2 text-left">{x}</th>)}</tr></thead><tbody>{rows.map((r,i)=><tr key={r.symbol} className="border-t border-border">{[i+1,r.symbol,strategyName(r.strategy),r.score,r.raw_close,r.bar_date,r.adjusted_ma5,r.adjusted_ma10,r.adjusted_ma20,r.volume_ratio_prior20,r.daily_volatility_pct].map((v,j)=><td key={j} className="p-2">{v}{j===1&&pilotStockName(r.symbol,zh)&&<span className="block text-xs opacity-80">{pilotStockName(r.symbol,zh)}</span>}</td>)}<td className="p-2 whitespace-nowrap">RSI {r.rsi14??'—'}<br/>{t('MACD 柱狀值','MACD hist.')} {r.macd_histogram_adjusted??'—'}</td><td className="p-2 whitespace-nowrap">ATR {r.atr14_raw??'—'}<br/>{t('示例止蝕價','Stop')} {r.illustrative_stop??'—'}<br/>{t('此前高位','Prior high')} {r.prior20_resistance??'—'}<br/>{t('回報風險比','R/R')} {r.reward_risk_ratio??'—'}<br/><span className="text-xs">{r.risk_status?diagnosticName(r.risk_status):t('未計算','Not calculated')}</span></td><td className="p-2">{qualified?<button disabled={busy||!!task||!!aiTask||!eligible||!aiReady} aria-describedby={!aiReady?"pilot-ai-blocked-reason":undefined} onClick={()=>void analyze(r)} className="underline disabled:opacity-40 disabled:cursor-not-allowed">{t('AI 分析','AI analysis')}</button>:r.unmet_conditions?.map(diagnosticName).join(', ')}</td></tr>)}</tbody></table>{!rows.length&&<p className="p-2">{t('沒有符合條件的紀錄。','No qualifying rows.')}</p>}</div>;
 const cards=(rows:Row[],qualified:boolean)=>rows.length===0?<p className="p-2 text-sm">{t('沒有符合條件的紀錄。','No qualifying rows.')}</p>:<div className="grid min-w-0 grid-cols-1 gap-3 xl:grid-cols-2">{rows.map((r,i)=><article key={r.symbol} className="min-w-0 space-y-3 rounded-xl border border-border p-3">
 <div className="flex flex-wrap items-center justify-between gap-2"><div><h4 className="font-bold">#{i+1} · {r.symbol}</h4>{pilotStockName(r.symbol,zh)&&<p className="text-sm break-words">{pilotStockName(r.symbol,zh)}</p>}</div><span className="text-sm">{qualified?t('合資格','Qualified'):t('僅供觀察','Watch only')} · {strategyName(r.strategy)}</span></div>
 <div className="grid grid-cols-2 gap-2 text-sm"><div>{t('收市價','Close')} ({report?.market==='hk'?'HKD':'USD'})<p className="text-lg font-bold">{r.raw_close}</p></div><div>{t('評分（非概率）','Score (not probability)')}<p className="text-lg font-bold">{r.score}</p></div><div>RSI14 · {r.rsi14??'—'}</div><div>{t('成交量比例','Volume ratio')} · {r.volume_ratio_prior20}</div><div>ATR14 · {r.atr14_raw??'—'}</div><div>{t('回報風險比','R/R')} · {r.reward_risk_ratio??'—'}</div></div>
 <p className="text-xs">{t('已完成日線：','Completed bar: ')}{r.bar_date}</p>
 <details className="rounded border border-border p-2 text-sm"><summary className="cursor-pointer">{t('技術指標及風險情境','Technical indicators / risk scenario')}</summary><dl className="mt-2 grid grid-cols-2 gap-2">{[[t('調整後 MA5','Adjusted MA5'),r.adjusted_ma5],[t('調整後 MA10','Adjusted MA10'),r.adjusted_ma10],[t('調整後 MA20','Adjusted MA20'),r.adjusted_ma20],['MACD',r.macd_adjusted],[t('MACD 訊號線','MACD signal'),r.macd_signal_adjusted],[t('MACD 柱狀值','MACD histogram'),r.macd_histogram_adjusted],[t('波幅 %','Volatility %'),r.daily_volatility_pct],['ATR %',r.atr_pct],[t('示例止蝕價','Illustrative stop'),r.illustrative_stop],[t('此前高位','Prior high'),r.prior20_resistance]].map(([label,value])=><div key={label}><dt className="text-xs opacity-80">{label}</dt><dd>{value??'—'}</dd></div>)}</dl><p className="mt-2 break-words text-xs">{r.risk_status?diagnosticName(r.risk_status):t('未計算','Not calculated')}</p></details>
 {qualified?<button disabled={busy||!!task||!!aiTask||!eligible||!aiReady} aria-describedby={!aiReady?"pilot-ai-blocked-reason":undefined} onClick={()=>void analyze(r)} className="min-h-11 w-full rounded border border-border p-2 font-medium disabled:opacity-40 disabled:cursor-not-allowed">{t('AI 分析','AI analysis')} · {r.symbol}</button>:<p className="break-words text-sm">{t('未符合條件：','Unmet: ')}{r.unmet_conditions?.map(diagnosticName).join(', ')||'—'}</p>}
 </article>)}</div>;
 return <section aria-label={zh?'港美股短線選股':'HK/US pilot'} className="min-w-0 space-y-4 rounded-2xl border border-border bg-card p-4">
 <h2 className="text-lg font-bold">{t('港美股短線選股 · V2.1','HK/US Short-term Screening · V2.1')}</h2>
 <p className="text-sm">{t('使用已完成日線，每個市場60隻股票，篩選期間不呼叫 AI。評分並非概率。','Completed daily bars · curated pool (60 per market) · no AI calls during screening. Scores are not probabilities.')}</p>
 <div className="flex flex-wrap gap-3">
 <label>{t('市場','Market')} <select aria-label={zh?'選股市場':'Pilot market'} className="rounded border border-border bg-card p-2" value={market} onChange={e=>setMarket(e.target.value)}><option value="hk">{t("港股 HK","HK Market")}</option><option value="us">{t("美股 US","US Market")}</option></select></label>
 <label>{t('港美股策略','HK/US Strategy')} <select className="rounded border border-border bg-card p-2" value={mode} onChange={e=>setMode(e.target.value)}>{['auto','pullback','breakout','recovery'].map(v=><option key={v} value={v}>{modeName(v)}</option>)}</select></label>
 <label>{t('數量','Limit')} <select className="rounded border border-border bg-card p-2" value={limit} onChange={e=>setLimit(Number(e.target.value))}>{[3,5,10].map(n=><option key={n}>{n}</option>)}</select></label>
 <button disabled={busy||!!task} onClick={()=>void run()} className="rounded bg-cyan-600 px-4 py-2 text-white disabled:opacity-50">{task?t('篩選中…','Scanning…'):t('執行港美股篩選','Run HK/US screening')}</button></div>
 {error&&<div role="alert" className="space-y-1 text-red-500"><p>{errorLabel(error)}</p>{errorLabel(error)!==error&&<details className="text-xs break-words"><summary>{t("原始診斷","Original diagnostic")}</summary><p>{error}</p></details>}</div>}{notice&&<p role="status">{notice==='Cached result'?t('使用快取結果，請核對數據品質及交易日','Cached result'):notice}</p>}
 {report&&<><PilotDataQuality report={report} historical={historical} zh={zh}/><p>{report.market.toUpperCase()} · {report.cutoff} · {statusName(report.status)} · {t('數據','Data')} {report.valid_data_count}/{report.universe_size} · {t('備援策略','Fallback')} {(report.selected_fallbacks ?? (report.selected_fallback ? [report.selected_fallback] : [])).map(k=>strategyName(k)).join(' → ')||t('無','None')}</p>{report.pool_regime&&<p className="text-sm">{t('股票池市況：','Pool Regime: ')}{regimeName(report.pool_regime)} · {report.pool_coverage!=null?`${(report.pool_coverage*100).toFixed(0)}% ${t('數據覆蓋率','data coverage')}`:''} · {t('啟發式判斷，並非市場指數','heuristic, not a market index')}</p>}{report.data_failures&&Object.keys(report.data_failures).length>0&&<details><summary>{t('數據不可用','Data unavailable')} ({Object.keys(report.data_failures).length})</summary>{Object.entries(report.data_failures).map(([ticker,reason])=><p key={ticker} className="text-sm">{ticker}: {failureName(report,ticker,reason)} <span className="text-xs opacity-70">({t("原始診斷","Raw diagnostic")}: {reason})</span></p>)}</details>}<p className="text-xs">{t('僅供風險情境參考：以前收市價為基準、2 ATR 止蝕及過去20根日線最高價為阻力，並非交易指令。指標不改變排名。','Risk scenario only: prior close reference, 2 ATR stop, prior 20-bar high as resistance; no trading instruction. Indicators do not change ranking.')}</p><button disabled={!eligible} onClick={csv} className="rounded border border-border p-2 disabled:opacity-40 disabled:cursor-not-allowed">{t('匯出 CSV','Export CSV')}</button><div className="flex flex-wrap gap-2" role="group" aria-label={t('結果排列方式','Result layout')}><button className="min-h-11 rounded border border-border px-3" aria-pressed={layout==='cards'} onClick={()=>setLayout('cards')}>{t('卡片','Cards')}</button><button className="min-h-11 rounded border border-border px-3" aria-pressed={layout==='table'} onClick={()=>setLayout('table')}>{t('表格','Table')}</button></div><h3 className="font-bold">{eligible?(zh?'合格候選股票':'Qualified candidates'):(zh?'唯讀候選紀錄':'Read-only candidate records')} ({report.candidates.length})</h3>{layout==='cards'?cards(report.candidates,eligible):table(report.candidates,eligible)}<h3 className="font-bold">{t('觀察名單（未合資格）','Watch only — not qualified')} ({report.watchlist.length})</h3>{layout==='cards'?cards(report.watchlist,false):table(report.watchlist,false)}</>}
 {market==='us'&&<PilotReferences zh={zh}/>}
 {aiState&&<p role="status" className="break-words text-sm">{aiSymbol} · {aiMessage(aiState)}</p>}
 <section aria-label={t('AI 安全狀態','AI safety status')} className="rounded-xl border border-border p-3 space-y-2">
 <h3 className="font-bold">{t('AI 安全及額度狀態','AI safety and quota status')}</h3>
 {!aiReady&&<p id="pilot-ai-blocked-reason" className="text-sm" role="status">{aiBlockedLabel}</p>}
 <button className="min-h-11 rounded border border-border px-3" disabled={readinessLoading} onClick={()=>void loadReadiness()}>{t('查詢安全狀態','Check safety status')}</button>
 {readinessError&&<p role="alert">{t('安全狀態未能確認','Safety status unavailable')}</p>}
 {readiness&&<div className="space-y-1 text-sm">
 {aiReady&&<p>{t('已啟用','Enabled')}</p>}
 {readiness.budgets.available&&Number.isSafeInteger(readiness.budgets.active_research_claims)&&<div className="space-y-1 rounded border border-border p-2">
 <h4 className="font-semibold">{t('任務狀態及恢復紀錄（唯讀）','Task and recovery records (read only)')}</h4>
 <p>{t('執行中登記','Running claims')}: {readiness.budgets.active_research_claims}</p>
 {(readiness.budgets.active_research_claims??0)>0&&<p>{t('可能仍在執行或已中斷，須人工核查，不會自動解鎖。','May be running or interrupted; operator review required. No automatic unlock.')}</p>}
 {Array.isArray(readiness.budgets.running_claims)&&readiness.budgets.running_claims.map(r=><p className="break-words" key={r.run_id+r.symbol}>{r.symbol} · {new Date(r.created_at*1000).toLocaleString(zh?'zh-HK':'en-GB')} · {t('執行中登記','Running claim')}</p>)}
 <h5 className="font-medium">{t('最近人工恢復紀錄（最多10項）','Recent operator recoveries (up to 10)')}</h5>
 {Array.isArray(readiness.budgets.recent_recoveries)&&readiness.budgets.recent_recoveries.length>0?readiness.budgets.recent_recoveries.map(r=><p key={r.run_id+r.symbol} className="break-words">{r.symbol} · {new Date(r.recovered_at*1000).toLocaleString(zh?'zh-HK':'en-GB')} · {t('已標記中斷，不重試','Marked interrupted; no retry')}</p>):<p>{t('沒有可顯示的恢復紀錄','No recovery records to display')}</p>}
 </div>}
 {readiness.budgets.available?<><p>{t('分析提交','Submissions')}: {readiness.budgets.submission?.reserved??'—'} / {readiness.budgets.submission?.limit??'—'}</p>
 {Object.entries(readiness.budgets.providers??{}).map(([name,b])=><p key={name}>{name}: {b.reserved} / {b.limit} · {b.available_now?t('本地額度可用','Local quota available'):t('本地額度受限','Local quota restricted')}</p>)}</>:<p>{t('額度資料未能確認','Quota status unavailable')}</p>}
 <p>{t('只代表本地預留次數，未核實供應商收費或帳戶額度。','Local reservations only; provider billing and account quota unverified.')}</p>
 </div>}
 </section>
 <PilotAiHistory zh={zh}/>
 <div><h3 className="font-bold">{t("歷史紀錄","History")}</h3><button onClick={()=>void refresh()} className="underline">{t("重新整理","Refresh")}</button><div className="space-y-2">{history.map(r=><button key={r.run_id} onClick={()=>{setHistorical(true);setReport(r)}} className="block w-full rounded border border-border p-2 text-left">{new Date(r.created_at*1000).toLocaleString()} · {r.market.toUpperCase()} · {modeName(r.mode)} · {r.candidates.length} {t('候選股票','candidates')} · {statusName(r.status)}</button>)}</div></div>
 <p className="text-xs">{t('AI 分析：此入口每滾動24小時最多預留3次提交，每次相隔60秒。提交失敗亦可能消耗額度。每個伺服器程序只允許一個進行中的任務，其他流程及供應商額度另計。','AI analysis: at most 3 reserved submissions per rolling 24 hours from this entry, 60 seconds apart. Failed dispatches may consume a slot. One active task per server process. Other workflows and provider limits are separate.')}</p>
 </section>;
}
