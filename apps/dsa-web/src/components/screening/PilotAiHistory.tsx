import { useState } from 'react';
import apiClient from '../../api';
import { pilotStockName } from './pilotStockNames';

type Evidence = {id:string;title:string;domain:string;reported_published_at:string};
type Cue = {evidence_id:string;topics:string[];cue:string};
type Interpretation = Record<string,{state:string;metrics:Record<string,number|null>}>;
type Research = {interpretation?:Interpretation;news_cues?:Cue[];news_focus?:string[];status:string;market:string;bar_date:string;strategy:string;metrics:Record<string,number|null>;observations:string[];evidence:Evidence[];news_status:string;provider_status:Record<string,string>};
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
 const labels:Record<string,string> = {
  trend:t('趨勢','Trend'),volume:t('成交量','Volume'),momentum:t('動力','Momentum'),macd:'MACD',
  scenario_risk:t('情境風險回報','Scenario reward/risk'),volatility:t('波幅','Volatility'),
  news_impact:t('新聞影響','News impact'),fundamental_value:t('基本面價值','Fundamental value'),
  ascending_ma:t('均線向上排列','Ascending MA order'),descending_ma:t('均線向下排列','Descending MA order'),mixed_ma:t('均線排列混合','Mixed MA order'),
  below_average:t('低於平均','Below average'),above_average:t('高於平均','Above average'),at_average:t('等於平均','At average'),
  high_rsi:t('RSI偏高','High RSI'),low_rsi:t('RSI偏低','Low RSI'),middle_rsi:t('RSI中間區間','Middle RSI'),
  positive_histogram:t('正柱狀值','Positive histogram'),negative_histogram:t('負柱狀值','Negative histogram'),zero_histogram:t('零柱狀值','Zero histogram'),
  reward_below_risk:t('情境回報低於風險','Scenario reward below risk'),reward_above_risk:t('情境回報高於風險','Scenario reward above risk'),reward_equals_risk:t('情境回報等於風險','Scenario reward equals risk'),
  available:t('可供參考','Available'),unavailable:t('資料不足','Unavailable'),not_verified:t('未核實','Not verified'),
  earnings:t('企業業績','Earnings'),regulation:t('監管','Regulation'),product:t('產品','Product'),management:t('管理層','Management'),industry:t('行業','Industry'),capital:t('資本活動','Capital activity'),
  insufficient_excerpt:t('摘要不足','Insufficient excerpt'),ambiguous_language:t('語意不確定','Ambiguous language'),mixed_language:t('正負線索並存','Mixed language'),potential_positive_language:t('潛在正面措辭','Potential positive language'),potential_negative_language:t('潛在負面措辭','Potential negative language'),no_directional_cue:t('無明確方向','No directional cue'),
  raw_close:t('原始收市價','Raw close'),score:t('評分（非概率）','Score (not probability)'),adjusted_ma5:t('調整後 MA5','Adjusted MA5'),adjusted_ma10:t('調整後 MA10','Adjusted MA10'),adjusted_ma20:t('調整後 MA20','Adjusted MA20'),volume_ratio_prior20:t('相對此前20日成交量','Volume ratio vs prior 20 days'),daily_volatility_pct:t('日波幅 %','Daily volatility %'),rsi14:'RSI14',macd_histogram_adjusted:t('調整後 MACD 柱狀值','Adjusted MACD histogram'),atr14_raw:'ATR14',reward_risk_ratio:t('情境回報風險比','Scenario reward/risk'),atr_pct:'ATR %'
 };
 const label=(code:string)=>labels[code]??code;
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
 <dl className="grid grid-cols-2 gap-2">{Object.entries(e.report.metrics).map(([k,v])=><div key={k} className="min-w-0 break-words"><dt>{label(k)}</dt><dd>{v??'—'}</dd></div>)}</dl>
 <ul className="list-disc pl-5">{e.report.observations.map(o=><li key={o}>{observation(o)}</li>)}</ul>
 {e.report.interpretation&&<section className="space-y-2"><h4 className="font-bold">{t('技術面研究解讀（程式計算）','Technical interpretation (computed)')}</h4>
 {Object.entries(e.report.interpretation).map(([key,value])=><div key={key} className="rounded border border-border p-2"><p>{label(key)} · {label(value.state)}</p><dl className="grid grid-cols-2 gap-2">{Object.entries(value.metrics).map(([k,v])=><div key={k}><dt>{label(k)}</dt><dd>{v??'—'}</dd></div>)}</dl></div>)}
 </section>}
 {!!e.report.news_cues?.length&&<section className="space-y-2"><h4 className="font-bold">{t('新聞研究線索（未核實）','News research cues (unverified)')}</h4>
 <p>{t('關鍵詞線索並非新聞事實、公司實際影響或股價預測。','Keyword cues are not verified events, issuer impact or price forecasts.')}</p>
 {e.report.news_cues.map(c=><p key={c.evidence_id}>{c.evidence_id} · {c.topics.map(label).join(' / ')||'—'} · {label(c.cue)}{e.report?.news_focus?.includes(c.evidence_id)?t(' · 模型研究重點',' · Model research focus'):''}</p>)}
 </section>}
 <p>Tavily: {status(e.report.provider_status.tavily)} · Gemini: {status(e.report.provider_status.gemini)}</p>
 <p>{status(e.report.news_status)}</p>
 <p>{t('新聞標題及日期由供應商提供，未經獨立核實。','News titles and dates are provider-reported, not independently verified.')}</p>
 {e.report.evidence.map(n=><p key={n.id} className="break-words">{n.id} · {n.title} · {n.domain} · {n.reported_published_at}</p>)}
 </div>}
 </details>)}
 </section>;
}
