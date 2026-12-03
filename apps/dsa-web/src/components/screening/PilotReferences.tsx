import { useState } from 'react';
import apiClient from '../../api';

type Reference = {source:'datacedar'|'yfinance_5m';status:'Provisional'|'Stale'|'Invalid';data_session_date?:string;reference_price?:number;strategy_eligible:false};
type Reply = {symbol:string;exchange:string;expected_session_date:string|null;strategy_eligible:false;references:Reference[]};

export default function PilotReferences({zh}:{zh:boolean}){
 const [symbol,setSymbol]=useState('AAPL'),[exchange,setExchange]=useState('nasdaq');
 const [result,setResult]=useState<Reply|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(false);
 const lookup=async()=>{
   setBusy(true);setResult(null);setError(false);
   try{
     const {data}=await apiClient.get<Reply>('/api/v1/screening/pilot/references',{params:{symbol:symbol.trim().toUpperCase(),exchange}});
     if(!data||data.strategy_eligible!==false||!Array.isArray(data.references))throw Error('invalid');
     setResult({...data,references:data.references.filter(r=>r&&r.strategy_eligible===false&&['datacedar','yfinance_5m'].includes(r.source)&&['Provisional','Stale','Invalid'].includes(r.status))});
   }catch{setError(true)}finally{setBusy(false)}
 };
 const labels={Provisional:'臨時參考',Stale:'過期',Invalid:'未能取得有效數據'};
 return <section aria-label={zh?'美股候選參考價格':'US reference prices'} className="min-w-0 space-y-3 rounded-xl border border-border p-3 text-sm">
   <h3 className="font-semibold">{zh?'美股候選參考價格（唯讀）':'US reference prices (read only)'}</h3>
   <p>{zh?'只供參考，不會取代日線、修改歷史評分或產生新買入訊號。每次手動查詢一隻股票，須指定正確交易所。':'Reference only. Does not replace daily bars, change historical scores or generate new buy signals. One symbol per manual request; specify its exchange.'}</p>
   <div className="flex flex-wrap items-end gap-2">
   <label>{zh?'股票代號':'Reference symbol'} <input className="w-24 rounded border border-border bg-card p-2" value={symbol} maxLength={15} disabled={busy} onChange={e=>{setSymbol(e.target.value);setResult(null)}}/></label>
   <label>{zh?'交易所':'Reference exchange'} <select className="rounded border border-border bg-card p-2" value={exchange} disabled={busy} onChange={e=>{setExchange(e.target.value);setResult(null)}}><option value="nasdaq">NASDAQ</option><option value="nyse">NYSE</option></select></label>
   <button className="min-h-11 rounded border border-border p-2" disabled={busy||!symbol.trim()} onClick={()=>void lookup()}>{zh?'查詢參考價格':'Load reference prices'}</button>
   </div>
   {busy&&<p role="status">{zh?'查詢中…':'Loading references…'}</p>}
   {error&&<p role="alert">{zh?'參考數據暫時無法取得，請稍後再試。':'References unavailable or cooling down. Try later.'}</p>}
   {result&&<div className="space-y-2">
     <p>{result.symbol} · {result.exchange.toUpperCase()} · {zh?'預期交易日':'Expected session'}: {result.expected_session_date??'—'}</p>
     {!result.references.length&&<p>{zh?'未有有效參考數據。':'No valid reference data.'}</p>}
     {result.references.map(r=><div key={r.source} className="rounded border border-border p-2">
       <p className="font-medium">{r.source==='datacedar'?'DataCedar':'Yahoo Finance 5m'} · {zh?labels[r.status]:r.status}</p>
       <p>{r.status!=='Invalid'&&typeof r.reference_price==='number'&&Number.isFinite(r.reference_price)&&r.reference_price>0?'USD '+r.reference_price.toFixed(4):'—'} · {r.data_session_date??'—'}</p>
       <p>{r.source==='datacedar'?(zh?'請求全調整價格，基準尚未確認':'Requested all-adjusted price; equivalence unverified'):(zh?'最後五分鐘未調整價格，非正式收市價':'Unadjusted final 5m price; not official close')}</p>
     </div>)}
   </div>}
 </section>
}
