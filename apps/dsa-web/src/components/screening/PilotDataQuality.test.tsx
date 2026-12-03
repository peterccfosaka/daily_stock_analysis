import {render,screen,cleanup} from '@testing-library/react';
import {afterEach,describe,it,expect} from 'vitest';
import PilotDataQuality,{type PilotQualityReport} from './PilotDataQuality';
afterEach(cleanup);
const report:PilotQualityReport={status:'complete',data_quality_status:'Verified',strategy_eligible:true,data_session_date:'2026-12-02',created_at:1796250000};
describe('PilotDataQuality',()=>{
  it('shows verified status in English',()=>{
    render(<PilotDataQuality report={report} historical={false} zh={false}/>);
    expect(screen.getByRole('status')).toHaveTextContent('Verified');
    expect(screen.getByText('Passed completeness and session checks; not a buy instruction.')).toBeInTheDocument();
  });
  it('treats historical verified results as reference only',()=>{
    render(<PilotDataQuality report={report} historical zh={false}/>);
    expect(screen.getByRole('alert')).toHaveTextContent('Stale');
  });
  it('renders a stale historical score in Traditional Chinese',()=>{
    render(<PilotDataQuality report={{...report,status:'partial_data',data_quality_status:'Stale',strategy_eligible:false,last_verified_analysis:{data_session_date:'2026-12-01',candidates:[{symbol:'AAPL',score:90,bar_date:'2026-12-01'}],watchlist:[],strategy_eligible:false}}} historical={false} zh/>);
    expect(screen.getByText('上一次有效分析（唯讀）')).toBeInTheDocument();
    expect(screen.getByText('90')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('禁止');
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });
  it('fails closed for legacy reports',()=>{
    render(<PilotDataQuality report={{status:'complete',created_at:0}} historical={false} zh={false}/>);
    expect(screen.getByRole('alert')).toHaveTextContent('Invalid');
  });
});

it.each([false,true])('keeps repaired HK records reference only (zh=%s)',(zh)=>{
  render(<PilotDataQuality report={{...report,status:'partial_data',data_quality_status:'Invalid',strategy_eligible:false,data_recovery:[{symbol:'0316.HK',status:'Provisional',reason:'repair_basis_unverified',repaired_bars:1,strategy_eligible:false}]}} historical={false} zh={zh}/>);
  expect(screen.getByRole('alert')).toHaveTextContent('0316.HK');
  expect(screen.getByRole('alert')).toHaveTextContent(zh?'價格基準未核實':'price basis unverified');
  expect(screen.queryByRole('button')).not.toBeInTheDocument();
});

it.each([false,true])('separates suspension integrity from strategy eligibility (zh=%s)',(zh)=>{
  const halt='https://www1.hkexnews.hk/listedco/listconews/sehk/2026/1113/2026111300062_c.htm';
  const resume='https://www1.hkexnews.hk/listedco/listconews/sehk/2026/1116/2026111600157.htm';
  render(<PilotDataQuality report={{...report,status:'partial_data',data_quality_status:'Invalid',strategy_eligible:false,universe_size:60,data_integrity_count:58,strategy_eligible_count:57,data_recovery:[
    {symbol:'0017.HK',status:'Confirmed Suspension',reason:'confirmed_suspension',dates:['2026-11-13'],strategy_eligible:false,evidence:[{halt_url:halt,resume_url:resume,halt_date:'2026-11-13',resume_date:'2026-11-16',source:'HKEX',verified:true}]},
    {symbol:'0762.HK',status:'Provisional',reason:'repair_basis_unverified',strategy_eligible:false},
    {symbol:'0316.HK',status:'Provisional',reason:'repair_basis_unverified',strategy_eligible:false,reference:{status:'raw_match_basis_unverified'}}
  ]}} historical={false} zh={zh}/>);
  const alert=screen.getByRole('alert');
  expect(alert).toHaveTextContent(zh?'數據完整性覆蓋率: 58/60':'Data integrity coverage: 58/60');
  expect(alert).toHaveTextContent(zh?'策略適用性覆蓋率: 57/60':'Strategy eligibility coverage: 57/60');
  expect(alert).toHaveTextContent(zh?'已確認停牌；不適用策略':'Confirmed Suspension; strategy ineligible');
  expect(screen.getByRole('link',{name:zh?'停牌公告 2026-11-13':'Halt notice 2026-11-13'})).toHaveAttribute('href',halt);
  expect(screen.getByRole('link',{name:zh?'復牌公告 2026-11-16':'Resumption notice 2026-11-16'})).toHaveAttribute('href',resume);
  expect(alert).toHaveTextContent('0762.HK');
  expect(alert).toHaveTextContent('0316.HK');
  expect(screen.queryByRole('button')).not.toBeInTheDocument();
});

it.each([false,true])('does not label unknown zero volume as confirmed (zh=%s)',(zh)=>{
  render(<PilotDataQuality report={{...report,status:'partial_data',data_quality_status:'Invalid',strategy_eligible:false,data_recovery:[
    {symbol:'0017.HK',status:'Unverified Zero Volume',reason:'unverified_zero_volume',dates:['2026-11-12'],strategy_eligible:false,evidence:[]}
  ]}} historical={false} zh={zh}/>);
  expect(screen.getByRole('alert')).toHaveTextContent(zh?'零成交量未核實；不適用策略':'Unverified Zero Volume; strategy ineligible');
  expect(screen.queryByRole('link')).not.toBeInTheDocument();
  expect(screen.queryByRole('button')).not.toBeInTheDocument();
});
