import { useState } from 'react';
import apiClient from '../../api';
import { pilotStockName } from './pilotStockNames';

type Evidence = {id:string;title:string;domain:string;reported_published_at:string};
type Research = {status:string;market:string;bar_date:string;strategy:string;metrics:Record<string,number|null>;observations:string[];evidence:Evidence[];news_status:string;provider_status:Record<string,string>};
type Entry = {run_id:string;symbol:string;created_at:number;status:string;read_only:true;report:Research|null};

export default function PilotAiHistory({zh}:{zh:boolean}){
 const [entries,setEntries]=useState<Entry[]>([]);
 const [state,setState]=useState<'idle'|'loading'|'ready'|'error'>('idle');
 const t=(tc:string,en:string)=>zh?tc:en;
 const status=(code:string)=>({
  complete:t('已保存','Saved'),running:t('未完成或進行中','Incomplete or running'),failed:t('失敗','Failed'),
  invalid_report:t('報告無效','Invalid report'),model_validated:t('模型輸出已通過結構檢查','Model output validated'),
  deterministic_fallback:t('程式摘要（非 AI 結果）','Deterministic summary (not AI output)'),
  metadata_available:t('有新聞索引資料','News metadata available'),no_acceptable_news:t('沒有符合條件的新聞','No acceptable news'),
  invalid_response:t('回應無效','Invalid response'),provider_unavailable:t('供應商不可用','Provider unavailable'),
  unavailable:t('不可用','Unavailable'),validated:t('輸出通過檢查','Output validated'),output_rejected:t('輸出被拒絕','Output rejected'),
  skipped_insufficient_news:t('新聞證據不足，未呼叫','Skipped: insufficient news')
 } as Record<string,string>)[code]??code;
 const observation=(code:string)=>({
  research_limitations:t('研究存在資料限制','Research limitations apply'),
  ma_bullish_order:t('調整後 MA5 > MA10 > MA20','Adjusted MA5 > MA10 > MA20'),
  volume_below_prior20:t('成交量低於此前20日平均','Volume below prior 20-day average'),
  atr_risk_available:t('ATR 風險指標可供參考','ATR risk indicator available')
 } as Record<string,string>)[code]??code;
 const load=async()=>{setState('loading');try{
  const {data}=await apiClient.get<Entry[]>('/api/v1/screening/pilot/ai-history');
  if(!Array.isArray(data))throw Error('invalid history');
  setEntries(data);setState('ready');
 }catch{setEntries([]);setState('error')}};
 return <section className="min-w-0 space-y-3 rounded-xl border border-border p-3" aria-label={t('AI 研究歷史','AI research history')}>
 <h3 className="font-bold">{t('AI 研究歷史（唯讀）','AI research history (read only)')}</h3>
 <p className="text-sm">{t('只讀取已保存的研究結果，不呼叫 AI。歷史數據並非目前交易訊號。','Loads saved research only, without AI calls. Historical data is not a current trading signal.')}</p>
 <button className="min-h-11 rounded border border-border px-3" disabled={state==='loading'} onClick={()=>void load()}>{state==='loading'?t('讀取中…','Loading…'):t('讀取研究紀錄','Load saved research')}</button>
 {state==='error'&&<p role="alert">{t('暫時未能讀取研究紀錄。','Saved research is unavailable.')}</p>}
 {state==='ready'&&entries.length===0&&<p role="status">{t('未有已保存研究紀錄。','No saved research records.')}</p>}
 {entries.map(e=><details key={e.run_id+':'+e.symbol} className="min-w-0 rounded border border-border p-2">
 <summary className="cursor-pointer break-words">{e.symbol} {pilotStockName(e.symbol,zh)} · {status(e.status)} · {new Date(e.created_at*1000).toLocaleString()}</summary>
 {e.report&&<div className="mt-2 space-y-2 text-sm">
 <p>{status(e.report.status)} · {e.report.bar_date}</p>
 <p>{t('只供研究；評分不是概率；未核實基本面；不提供交易指令。','Research only; scores are not probabilities; fundamentals unverified; no trading instructions.')}</p>
 <dl className="grid grid-cols-2 gap-2">{Object.entries(e.report.metrics).map(([k,v])=><div key={k} className="min-w-0 break-words"><dt>{k}</dt><dd>{v??'—'}</dd></div>)}</dl>
 <ul className="list-disc pl-5">{e.report.observations.map(o=><li key={o}>{observation(o)}</li>)}</ul>
 <p>Tavily: {status(e.report.provider_status.tavily)} · Gemini: {status(e.report.provider_status.gemini)}</p>
 <p>{status(e.report.news_status)}</p>
 <p>{t('新聞標題及日期由供應商提供，未經獨立核實。','News titles and dates are provider-reported, not independently verified.')}</p>
 {e.report.evidence.map(n=><p key={n.id} className="break-words">{n.id} · {n.title} · {n.domain} · {n.reported_published_at}</p>)}
 </div>}
 </details>)}
 </section>;
}
