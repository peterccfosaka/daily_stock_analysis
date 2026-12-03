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
