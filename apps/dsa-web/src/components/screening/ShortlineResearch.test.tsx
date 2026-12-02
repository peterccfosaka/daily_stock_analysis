import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import ShortlineResearch from './ShortlineResearch';

const { get, locale } = vi.hoisted(() => ({ get: vi.fn(), locale: { language: 'en', setLanguage: vi.fn() } }));
vi.mock('../../api', () => ({ default: { get } }));
vi.mock('../../contexts/UiLanguageContext', () => ({ useUiLanguage: () => locale }));

const response = (market: string) => ({
  market, research_only: true,
  reports: {
    portfolio: {filename: market+'_portfolio_v21.json',state:'available',data:{
      status:'partial_data',metrics:{terminal_return:-.05,sharpe:null,trades:2},
      daily:[{date:'2026-11-30',nav:95000,cash:45000,market_value:50000,drawdown:-.05}],
      benchmarks:{'^HSTECH':{status:'unavailable',metrics:{}}}
    }},
    attribution: {filename:market+'_attribution_v21.json',state:'missing',data:null},
  },
  holdout:{status:'observing',live_approved:false,assessment:null,protocol:{
    start:'2026-12-03',end:'2027-03-31',first_run_utc:'2027-04-01',
    frozen_commit:'abc',candidates:{hk:'regime_pair',us:'regime_pair_take_profit'},thresholds:{max_drawdown:.05},settings:{},rules:[],
  }},
});

describe('ShortlineResearch', () => {
  it('loads only on request and shows missing data, NAV, and no live approval', async () => {
    get.mockReset();
    get.mockResolvedValue({data:response('hk')});
    render(<ShortlineResearch/>);
    expect(get).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button',{name:'Load saved reports'}));
    await screen.findByText('hk_portfolio_v21.json');
    expect(screen.getByText('Report missing or invalid; not a zero return.')).toBeInTheDocument();
    expect(screen.getByRole('img',{name:'Daily NAV (market currency)'})).toBeInTheDocument();
    expect(screen.getByText('Live approval: No. A preliminary pass is not live approval.')).toBeInTheDocument();
    get.mockResolvedValue({data:response('us')});
    fireEvent.change(screen.getByLabelText('Research market'),{target:{value:'us'}});
    await screen.findByText('us_portfolio_v21.json');
    expect(screen.queryByText('hk_portfolio_v21.json')).not.toBeInTheDocument();
    expect(get).toHaveBeenLastCalledWith('/api/v1/screening/pilot/research',expect.objectContaining({params:{market:'us'}}));
  });
  it('compares separate reports and supports category navigation', async () => {
    get.mockReset();
    const data = response('hk');
    const original = data.reports.portfolio;
    const refreshed = {...original, filename:'hk_portfolio_refresh_v21.json', data:{...original.data,status:'complete',metrics:{...original.data.metrics,terminal_return:-.04},benchmarks:{'^HSTECH':{status:'exact',metrics:{}}}}};
    get.mockResolvedValue({data:{...data,reports:{...data.reports,portfolio_refresh:refreshed}}});
    render(<ShortlineResearch/>);
    fireEvent.click(screen.getByRole('button',{name:'Load saved reports'}));
    await screen.findByText('Original vs refreshed portfolio');
    expect(screen.getByText('Refreshed minus original')).toBeInTheDocument();
    expect(screen.getByText('hk_portfolio_refresh_v21.json')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button',{name:'Trade diagnosis'}));
    expect(screen.queryByText('hk_portfolio_refresh_v21.json')).not.toBeInTheDocument();
    expect(screen.getByText('hk_attribution_v21.json')).toBeInTheDocument();
    expect(get).toHaveBeenCalledTimes(1);
  });
  it('withholds comparisons when dates differ', async () => {
    get.mockReset();
    const data = response('hk');
    const original = data.reports.portfolio;
    get.mockResolvedValue({data:{...data,reports:{...data.reports,portfolio_refresh:{...original,data:{...original.data,daily:[{...original.data.daily[0],date:'2026-11-27'}]}}}}});
    render(<ShortlineResearch/>);
    fireEvent.click(screen.getByRole('button',{name:'Load saved reports'}));
    expect(await screen.findByText('Missing reports or mismatched daily dates; differences withheld.')).toBeInTheDocument();
    expect(screen.queryByText('Refreshed minus original')).not.toBeInTheDocument();
  });
  it('uses traditional Chinese research labels and existing language setter', async () => {
    locale.language='zh';
    get.mockReset();
    get.mockResolvedValue({data:response('hk')});
    try {
      render(<ShortlineResearch/>);
      fireEvent.click(screen.getByRole('button',{name:'讀取已保存報告'}));
      await screen.findByText('hk_portfolio_v21.json');
      expect(screen.getByText('研究風險及資料品質')).toBeInTheDocument();
      fireEvent.change(screen.getByLabelText('Research language'),{target:{value:'en'}});
      expect(locale.setLanguage).toHaveBeenCalledWith('en');
    } finally {locale.language='en';}
  });
  it('handles API errors without displaying a fake report', async () => {
    get.mockReset();
    get.mockRejectedValue(new Error('offline'));
    render(<ShortlineResearch/>);
    fireEvent.click(screen.getByRole('button',{name:'Load saved reports'}));
    await waitFor(() => expect(screen.getByRole('alert')).toBeInTheDocument());
    expect(screen.queryByText('hk_portfolio_v21.json')).not.toBeInTheDocument();
  });
});
