from datetime import date
from unittest.mock import Mock
import pandas as pd
import pytest
from src import shortline_data_guard as guard

DAY=date(2026,12,8)

@pytest.fixture
def history(monkeypatch):
    dates=pd.bdate_range(end=DAY,periods=40)
    monkeypatch.setattr(guard,"get_trading_dates",lambda market,start,end:dates[(dates.date>=start)&(dates.date<=end)])
    return pd.DataFrame({"Open":100.,"High":102.,"Low":99.,"Close":101.,"Adj Close":100.5,"Volume":1000},index=dates)

def test_missing_us_symbol_recovers_without_repair(history):
    retry=Mock(return_value=history)
    repair=Mock()
    audit=[]
    bulk=pd.concat({"MSFT":history},axis=1)
    download=guard.guarded_download("us",DAY,Mock(return_value=bulk),individual=retry,repair=repair,audit=audit)
    result=download(["AAPL","MSFT"])
    pd.testing.assert_frame_equal(result["AAPL"],history,check_freq=False)
    pd.testing.assert_frame_equal(result["MSFT"],history,check_freq=False)
    retry.assert_called_once_with("AAPL")
    repair.assert_not_called()
    assert audit==[{"symbol":"AAPL","status":"Verified","reason":"individual_retry","strategy_eligible":True}]

@pytest.mark.parametrize("fault",["stale","gap","invalid","adjusted","repaired","empty","exception"])
def test_us_invalid_retry_remains_excluded(history,fault):
    bad=history.copy()
    if fault=="stale": bad=bad.iloc[:-1]
    elif fault=="gap": bad=bad.drop(bad.index[10])
    elif fault=="invalid": bad.loc[bad.index[-1],"Open"]=200
    elif fault=="adjusted": bad.loc[bad.index[-1],"Adj Close"]=float("nan")
    elif fault=="repaired": bad["Repaired?"]=True
    elif fault=="empty": bad=bad.iloc[:0]
    retry=Mock(side_effect=RuntimeError("offline")) if fault=="exception" else Mock(return_value=bad)
    repair=Mock(return_value=history)
    audit=[]
    download=guard.guarded_download("us",DAY,Mock(return_value=pd.DataFrame()),individual=retry,repair=repair,audit=audit)
    assert download(["AAPL"]).empty
    assert audit[0]["strategy_eligible"] is False
    repair.assert_not_called()

def test_zero_volume_us_never_promoted(history):
    history.loc[history.index[-1],"Volume"]=0
    audit=[]
    download=guard.guarded_download("us",DAY,Mock(return_value=pd.DataFrame()),individual=Mock(return_value=history),audit=audit)
    assert download(["AAPL"]).empty
    assert audit[0]["strategy_eligible"] is False

def test_batch_exception_and_shared_retry_budget(history):
    retry=Mock(return_value=history)
    bulk=Mock(side_effect=RuntimeError("offline"))
    download=guard.guarded_download("us",DAY,bulk,individual=retry)
    result=download(["AAPL","MSFT","NVDA","COST","SBUX","AMD","IBM"])
    assert len(result.columns.get_level_values(0).unique())==6
    assert download(["IBM"]).empty
    assert retry.call_count==6

def test_failed_recovery_preserves_read_only_cache():
    old=guard.finalize_report({"status":"complete","universe_size":1,"valid_data_count":1,"bar_date_counts":{"2026-12-07":1},"candidates":[{"symbol":"AAPL","bar_date":"2026-12-07","score":80}],"watchlist":[]},date(2026,12,7))
    result=guard.finalize_report({"status":"partial_data","universe_size":1,"valid_data_count":0},DAY,old)
    assert result["data_quality_status"]=="Stale"
    assert result["strategy_eligible"] is False
    assert result["candidates"]==[]
    assert result["last_verified_analysis"]["strategy_eligible"] is False
