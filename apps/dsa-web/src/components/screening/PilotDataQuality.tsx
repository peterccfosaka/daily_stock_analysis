type HistoricalRow = {symbol:string; score:number; bar_date:string; raw_close?:number};
export type PilotQualityReport = {
  status:string;
  market?:string;
  data_quality_status?:'Verified'|'Provisional'|'Stale'|'Invalid';
  strategy_eligible?:boolean;
  data_session_date?:string|null;
  created_at:number;
  universe_size?:number;
  data_integrity_count?:number;
  strategy_eligible_count?:number;
  data_recovery?:{symbol:string;status:string;reason:string;dates?:string[]; evidence?:{halt_url:string;resume_url:string;halt_date:string;resume_date:string;source:string;verified:boolean}[];repaired_bars?:number|null;strategy_eligible:boolean;reference?:{status:string;session?:string;providers?:string[]}}[];
  last_verified_analysis?:{
    data_session_date:string;
    created_at?:number;
    candidates:HistoricalRow[];
    watchlist:HistoricalRow[];
    strategy_eligible:false;
  };
};

export default function PilotDataQuality({report,historical,zh}:{
  report:PilotQualityReport; historical:boolean; zh:boolean;
}){
  const eligible=!historical&&report.status==='complete'&&report.data_quality_status==='Verified'&&report.strategy_eligible===true;
  const state=historical?'Stale':eligible?'Verified':report.data_quality_status==='Stale'?'Stale':report.data_quality_status==='Provisional'?'Provisional':'Invalid';
  const labels={Verified:'已驗證',Stale:'歷史資料／待更新',Provisional:'臨時參考',Invalid:'未驗證／資料不足'};
  const prior=report.last_verified_analysis;
  const date=report.data_session_date;
  const updated=report.created_at;
  return <aside role={eligible?'status':'alert'} className="min-w-0 space-y-2 rounded-xl border border-border p-3 text-sm">
    <h3 className="font-semibold">{zh?'數據品質':'Data quality'} · {zh?labels[state]:state}</h3>
    <p>{zh?'數據來源：Yahoo Finance 日線（原始及調整價格）':'Source: Yahoo Finance daily bars (raw and adjusted prices)'}</p>
    <p>{zh?'分析交易日：':'Analysis session: '}{date??'—'} · {zh?'紀錄時間：':'Record time: '}{Number.isFinite(updated)?new Date(updated*1000).toLocaleString(zh?'zh-HK':'en-GB'):'—'}</p>
    <p>{eligible?(zh?'已通過完整性及交易日檢查；並非買入指示。':'Passed completeness and session checks; not a buy instruction.'):(zh?'只供參考。禁止從此結果提交新分析或匯出新候選名單。':'Reference only. New analysis and candidate export are disabled for this result.')}</p>
    {typeof report.data_integrity_count==='number'&&typeof report.strategy_eligible_count==='number'&&typeof report.universe_size==='number'&&<div>
      <p>{zh?'數據完整性覆蓋率':'Data integrity coverage'}: {report.data_integrity_count}/{report.universe_size}</p>
      <p>{zh?'策略適用性覆蓋率':'Strategy eligibility coverage'}: {report.strategy_eligible_count}/{report.universe_size}</p>
    </div>}
    {Array.isArray(report.data_recovery)&&report.data_recovery.length>0&&<div className="space-y-1">
      <h4 className="font-medium">{report.market==='us'?(zh?'美股數據恢復紀錄':'US data recovery records'):report.market==='hk'?(zh?'港股數據恢復紀錄':'HK data recovery records'):(zh?'數據恢復紀錄':'Data recovery records')}</h4>
      {report.data_recovery.map((entry,i)=><p key={entry.symbol+i}>{entry.symbol} · {entry.reason==='confirmed_suspension'?(zh?'已確認停牌；不適用策略':'Confirmed Suspension; strategy ineligible'):entry.reason==='unverified_zero_volume'?(zh?'零成交量未核實；不適用策略':'Unverified Zero Volume; strategy ineligible'):entry.reason==='individual_retry'?(zh?'個別補查通過品質檢查':'Individual retry passed quality checks'):entry.reason==='repair_basis_unverified'?(zh?'修復資料僅供參考，價格基準未核實':'Repaired data is reference only; price basis unverified'):(zh?'恢復未通過':'Recovery not verified')}{entry.dates?.join(', ')&&(' · '+entry.dates.join(', '))}{entry.evidence?.map((e,j)=><span key={j}> · HKEX {e.verified?(zh?'已核實':'verified'):''} · <a href={e.halt_url} target="_blank" rel="noreferrer">{zh?'停牌公告':'Halt notice'} {e.halt_date}</a> · <a href={e.resume_url} target="_blank" rel="noreferrer">{zh?'復牌公告':'Resumption notice'} {e.resume_date}</a></span>)}{entry.reference&&(' · '+(entry.reference.status==='raw_match_basis_unverified'?(zh?'原始價格吻合，統計口徑未確認':'Raw prices match; session basis unconfirmed'):entry.reference.status==='reference_mismatch'?(zh?'參考價格不符':'Reference mismatch'):(zh?'參考佐證不足':'Reference evidence insufficient')))}{typeof entry.repaired_bars==='number'&&(' · '+entry.repaired_bars+(zh?' 筆修復':' repaired bars'))}</p>)}
    </div>}
    {prior&&<div className="space-y-2">
      <h4 className="font-medium">{zh?'上一次有效分析（唯讀）':'Last verified analysis (read only)'}</h4>
      <p>{zh?'歷史交易日：':'Historical session: '}{prior.data_session_date} · {zh?'歷史紀錄時間：':'Historical record time: '}{typeof prior.created_at==='number'&&Number.isFinite(prior.created_at)?new Date(prior.created_at*1000).toLocaleString(zh?'zh-HK':'en-GB'):'—'}</p>
      <p>{zh?'歷史評分保持不變，不代表目前合格。':'Historical scores are unchanged and do not indicate current qualification.'}</p>
      <div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr><th className="p-2">{zh?'股票':'Symbol'}</th><th>{zh?'歷史評分':'Historical score'}</th><th>{zh?'交易日':'Session'}</th><th>{zh?'分類':'Category'}</th></tr></thead><tbody>
      {[...prior.candidates.map(row=>({row,watch:false})),...prior.watchlist.map(row=>({row,watch:true}))].map(({row,watch})=><tr key={row.symbol+String(watch)} className="border-t border-border"><td className="p-2">{row.symbol}</td><td>{row.score}</td><td>{row.bar_date}</td><td>{watch?(zh?'歷史觀察':'Historical watch'):(zh?'歷史候選':'Historical candidate')}</td></tr>)}
      </tbody></table></div>
      {!prior.candidates.length&&!prior.watchlist.length&&<p>{zh?'歷史分析沒有候選股票。':'No historical candidates.'}</p>}
    </div>}
  </aside>;
}
