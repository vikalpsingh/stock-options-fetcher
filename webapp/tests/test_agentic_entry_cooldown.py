from datetime import datetime

from agentic_dhan_repository import AgentRepository
from agentic_dhan_smart_worker import smart_tick

NOW = datetime.fromisoformat('2026-11-19T10:15:00+05:30')


def test_restart_unresolved_and_mode_account_isolation(tmp_path):
    path = tmp_path / 'agent.db'
    repo = AgentRepository(path)
    repo.claim_intent('a', 'PAPER', 'old', {'status': 'ENTRY_PENDING',
                      'created_at': '2026-11-18T10:00:00+05:30'})
    repo = AgentRepository(path)
    assert not repo.entry_cooldown('a', 'PAPER', NOW)['allowed']
    assert repo.entry_cooldown('a', 'LIVE', NOW)['allowed']
    assert repo.entry_cooldown('b', 'PAPER', NOW)['allowed']


def test_closed_entry_blocks_same_ist_day_only(tmp_path):
    repo = AgentRepository(tmp_path / 'agent.db')
    repo.claim_intent('a', 'PAPER', 'closed', {'status': 'CLOSED',
                      'created_at': '2026-11-18T23:30:00+00:00'})
    assert not repo.entry_cooldown('a', 'PAPER', NOW)['allowed']
    assert repo.entry_cooldown('a', 'PAPER', NOW.replace(day=20))['allowed']


def test_missing_history_fails_closed(tmp_path):
    repo = AgentRepository(tmp_path / 'agent.db')
    repo.claim_intent('a', 'PAPER', 'unknown', {'status': 'CLOSED'})
    assert not repo.entry_cooldown('a', 'PAPER', NOW)['allowed']


def test_worker_does_not_construct_adapter_during_cooldown(tmp_path):
    repo = AgentRepository(tmp_path / 'agent.db')
    repo.save_config('a', 100000, True, {'smart_entry_enabled': True})
    repo.claim_intent('a', 'PAPER', 'pending', {'status': 'ENTRY_PENDING',
                      'created_at': NOW.isoformat()})
    def forbidden(account):
        raise AssertionError('Broker adapter must not be constructed')
    assert smart_tick(repo, 'a', forbidden, NOW, lambda: NOW)['status'] == 'WAIT'
    assert 'cooldown' in repo.scan_status('a')['detail']
