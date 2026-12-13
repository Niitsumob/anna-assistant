import sys
from pathlib import Path
from datetime import datetime

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'agent'))
from common.state_store import (StateStore, daily_period, weekly_period,
                                period_key, state_path)

def test_daily_reset_boundary():
    # 03:59 属于前一天
    assert daily_period(datetime(2026, 11, 20, 3, 59)).isoformat() == '2026-11-19'
    # 04:00 属于当天
    assert daily_period(datetime(2026, 11, 20, 4, 0)).isoformat() == '2026-11-20'
    # 正午
    assert daily_period(datetime(2026, 11, 20, 12, 0)).isoformat() == '2026-11-20'

def test_weekly_reset_boundary():
    # 2026-11-20 是周五 -> 最近周六是 2026-11-14
    assert weekly_period(datetime(2026, 11, 20, 12, 0)).isoformat() == '2026-11-14'
    # 2026-11-21 是周六，03:59 仍属上一周
    assert weekly_period(datetime(2026, 11, 21, 3, 59)).isoformat() == '2026-11-14'
    # 2026-11-21 04:00 起属新的一周
    assert weekly_period(datetime(2026, 11, 21, 4, 0)).isoformat() == '2026-11-21'

def test_mark_and_skip(tmp_path):
    store = StateStore()
    now = datetime(2026, 11, 20, 10, 0)
    items = [('Daily_Mail', 'daily'), ('Weekly_Simul', 'weekly')]
    assert store.pending('智卿', items, now) == ['Daily_Mail', 'Weekly_Simul']

    store.mark_done('智卿', 'Daily_Mail', 'daily', now)
    assert store.pending('智卿', items, now) == ['Weekly_Simul']

    # 跨过日界后应该重新待办
    tomorrow = datetime(2026, 11, 21, 5, 0)
    assert store.pending('智卿', items, tomorrow) == ['Daily_Mail', 'Weekly_Simul']

def test_persist_roundtrip(tmp_path):
    p = tmp_path / 'state.json'
    store = StateStore()
    now = datetime(2026, 11, 20, 10, 0)
    store.mark_done('A', 'Daily_Mail', 'daily', now)
    store.mark_done('B', 'Daily_Mail', 'daily', now)
    store.save(p)
    assert p.exists()

    loaded = StateStore.load(p)
    assert loaded.is_done('A', 'Daily_Mail', 'daily', now)
    assert loaded.is_done('B', 'Daily_Mail', 'daily', now)
    assert not loaded.is_done('C', 'Daily_Mail', 'daily', now)

def test_week_boundary_skip(tmp_path):
    store = StateStore()
    fri = datetime(2026, 11, 20, 23, 0)
    store.mark_done('A', 'Weekly_Simul', 'weekly', fri)
    assert store.is_done('A', 'Weekly_Simul', 'weekly', fri)
    sat_after = datetime(2026, 11, 21, 4, 1)
    assert not store.is_done('A', 'Weekly_Simul', 'weekly', sat_after)

def test_load_missing_file(tmp_path):
    loaded = StateStore.load(tmp_path / 'nope.json')
    assert loaded.characters == {}

def test_load_corrupt_file(tmp_path):
    p = tmp_path / 'bad.json'
    p.write_text('{not json', encoding='utf-8')
    loaded = StateStore.load(p)
    assert loaded.characters == {}
