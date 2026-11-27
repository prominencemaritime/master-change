# tests/test_triton.py
"""
Tests for running MasterChangeAlert against more than one database
(Prominence and Triton): configuration, database selection, routing,
tracking keys, crew list links, health files and log tags.
"""
from contextlib import contextmanager
from unittest.mock import MagicMock, patch
import logging

import pandas as pd
import pytest

from tests.test_master_change import make_df, raw_row, wire_runtime


TRITON_TO = ['users@tritontankers.com']


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def triton_source():
    from src.core.config import DataSource
    return DataSource(
        name='triton',
        db_env_suffix='_TRITON',
        base_url='https://triton.orca.tools',
        routing={'to': list(TRITON_TO), 'cc': []},
        company_name='Triton Tankers',
        logo_key='triton',
    )


@pytest.fixture
def tri_config(mock_config):
    mock_config.internal_recipients = ['internal@test.com']
    mock_config.enable_links = False
    return mock_config


@pytest.fixture
def prominence_alert(tri_config):
    from src.alerts.master_change import MasterChangeAlert
    return MasterChangeAlert(tri_config)


@pytest.fixture
def triton_alert(tri_config, triton_source):
    from src.alerts.master_change import MasterChangeAlert
    return MasterChangeAlert(tri_config, triton_source)


def set_triton_env(monkeypatch):
    monkeypatch.setenv('DB_HOST_TRITON', 'tri.host')
    monkeypatch.setenv('DB_PORT_TRITON', '5433')
    monkeypatch.setenv('DB_NAME_TRITON', 'core_triton')
    monkeypatch.setenv('DB_USER_TRITON', 'tri_user')
    monkeypatch.setenv('DB_PASS_TRITON', 'tri_pass')
    monkeypatch.setenv('BASE_URL_TRITON', 'https://triton.orca.tools')
    monkeypatch.setenv('TRITON_EMAIL_TO_RECIPIENTS', 'users@tritontankers.com')
    monkeypatch.setenv('TRITON_EMAIL_CC_RECIPIENTS', 'ops@tritontankers.com')


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def test_only_prominence_when_db_host_triton_is_empty(mock_config):
    assert [s.name for s in mock_config.data_sources] == ['prominence']
    prominence = mock_config.data_sources[0]
    assert prominence.db_env_suffix == ''
    assert prominence.routing is None
    assert prominence.base_url == mock_config.base_url


def test_triton_source_loaded_when_db_host_triton_is_set(mock_config, monkeypatch, temp_dir):
    from src.core.config import AlertConfig
    set_triton_env(monkeypatch)

    config = AlertConfig.from_env(project_root=temp_dir)

    assert [s.name for s in config.data_sources] == ['prominence', 'triton']
    triton = config.data_sources[1]
    assert triton.db_env_suffix == '_TRITON'
    assert triton.base_url == 'https://triton.orca.tools'
    assert triton.routing == {'to': ['users@tritontankers.com'], 'cc': ['ops@tritontankers.com']}
    assert triton.company_name == 'Triton Tankers'
    assert triton.logo_key == 'triton'
    assert config.company_logos['triton'].name == 'trans_logo_triton.png'


def test_triton_requires_to_recipients(tri_config, triton_source):
    from src.alerts.master_change import MasterChangeAlert
    triton_source.routing['to'] = []
    with pytest.raises(ValueError, match='TRITON_EMAIL_TO_RECIPIENTS'):
        MasterChangeAlert(tri_config, triton_source)


def test_main_registers_one_alert_per_database_in_order(tri_config, triton_source):
    from src.main import register_alerts
    tri_config.data_sources = [tri_config.data_sources[0], triton_source]
    scheduler = MagicMock()

    register_alerts(scheduler, tri_config)

    registered = [call.args[0].__self__ for call in scheduler.register_alert.call_args_list]
    assert [alert.source.name for alert in registered] == ['prominence', 'triton']


# ---------------------------------------------------------------------------
# Database selection
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('which, expected_suffix', [('prominence', ''), ('triton', '_TRITON')])
def test_fetch_data_uses_the_instance_database(prominence_alert, triton_alert, tri_config, monkeypatch,
                                               which, expected_suffix):
    alert = prominence_alert if which == 'prominence' else triton_alert
    (tri_config.queries_dir / 'MasterChanges.sql').write_text('SELECT 1', encoding='utf-8')
    captured = {}

    @contextmanager
    def fake_connection(db_env_suffix=''):
        captured['db_env_suffix'] = db_env_suffix
        yield 'conn'

    monkeypatch.setattr('src.alerts.master_change.get_db_connection', fake_connection)
    monkeypatch.setattr('src.alerts.master_change.pd.read_sql_query', lambda *a, **k: make_df(raw_row()))

    alert.fetch_data()
    assert captured['db_env_suffix'] == expected_suffix


def test_get_db_connection_triton_direct(monkeypatch):
    from src.db_utils import get_db_connection
    set_triton_env(monkeypatch)
    with patch('src.db_utils.USE_SSH_TUNNEL', False), patch('src.db_utils.create_engine') as create_engine:
        with get_db_connection('_TRITON'):
            pass
    assert create_engine.call_args.args[0] == 'postgresql://tri_user:tri_pass@tri.host:5433/core_triton'


def test_get_db_connection_triton_through_shared_tunnel(monkeypatch):
    from src.db_utils import get_db_connection
    set_triton_env(monkeypatch)
    tunnel = MagicMock()
    tunnel.return_value.__enter__.return_value.local_bind_port = 5555
    with patch('src.db_utils.USE_SSH_TUNNEL', True), \
         patch('src.db_utils.SSH_HOST', 'ssh.example.com'), \
         patch('src.db_utils.SSH_KEY_PATH', '/key'), \
         patch('os.path.exists', return_value=True), \
         patch('src.db_utils.SSHTunnelForwarder', tunnel), \
         patch('src.db_utils.create_engine') as create_engine:
        with get_db_connection('_TRITON'):
            pass
    assert tunnel.call_args.kwargs['remote_bind_address'] == ('tri.host', 5433)
    assert tunnel.call_args.args[0][0] == 'ssh.example.com'
    assert create_engine.call_args.args[0] == 'postgresql://tri_user:tri_pass@localhost:5555/core_triton'


def test_get_db_connection_default_database_unchanged():
    from src.db_utils import get_db_connection
    with patch('src.db_utils.USE_SSH_TUNNEL', False), \
         patch('src.db_utils.DB_USER', 'u'), patch('src.db_utils.DB_PASS', 'p'), \
         patch('src.db_utils.DB_HOST', 'prom.host'), patch('src.db_utils.DB_PORT', 5432), \
         patch('src.db_utils.DB_NAME', 'core_prominence'), \
         patch('src.db_utils.create_engine') as create_engine:
        with get_db_connection():
            pass
    assert create_engine.call_args.args[0] == 'postgresql://u:p@prom.host:5432/core_prominence'


# ---------------------------------------------------------------------------
# Routing, company, logo
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('vsl_email', ['vessel@prominencemaritime.com', 'vessel@seatraders.com',
                                       'vessel@tritontankers.com', None])
def test_triton_routes_every_change_to_triton(triton_alert, vsl_email):
    job = triton_alert.route_notifications(triton_alert.filter_data(make_df(raw_row(vsl_email=vsl_email))))[0]
    assert job['recipients'] == TRITON_TO
    assert job['cc_recipients'] == ['internal@test.com']
    assert job['metadata']['company_name'] == 'Triton Tankers'
    assert job['metadata']['logo_keys'] == ['triton']


def test_triton_cc_recipients_and_internal(triton_alert, triton_source):
    triton_source.routing['cc'] = ['ops@tritontankers.com', 'internal@test.com']
    job = triton_alert.route_notifications(triton_alert.filter_data(make_df(raw_row())))[0]
    assert job['cc_recipients'] == ['ops@tritontankers.com', 'internal@test.com']


def test_prominence_routing_unchanged_alongside_triton(prominence_alert):
    job = prominence_alert.route_notifications(prominence_alert.filter_data(make_df(raw_row())))[0]
    assert job['recipients'] == ['ict@prominencemaritime.com']
    assert job['metadata']['company_name'] == 'Prominence Maritime S.A.'
    assert job['metadata']['logo_keys'] == ['prominence']


def test_crew_list_link_uses_each_database_address(prominence_alert, triton_alert, tri_config):
    from urllib.parse import urlparse
    assert urlparse(triton_alert._crew_list_url(11)).netloc == 'triton.orca.tools'
    assert urlparse(prominence_alert._crew_list_url(11)).netloc == urlparse(tri_config.base_url).netloc
    assert urlparse(triton_alert._crew_list_url(11)).path == '/crew-list'


# ---------------------------------------------------------------------------
# Tracking and health files
# ---------------------------------------------------------------------------

def test_tracking_keys_per_database(prominence_alert, triton_alert):
    row = pd.Series(raw_row())
    assert prominence_alert.get_tracking_key(row) == 'master_change__crew_contract_id_50001__crew_member_id_301'
    assert triton_alert.get_tracking_key(row) == 'master_change__triton__crew_contract_id_50001__crew_member_id_301'


def test_same_contract_id_in_both_databases_is_notified_by_both(prominence_alert, triton_alert, tri_config,
                                                                  mock_event_tracker, mock_email_sender, monkeypatch):
    wire_runtime(tri_config, mock_event_tracker, mock_email_sender)
    for alert in (prominence_alert, triton_alert):
        monkeypatch.setattr(alert, 'fetch_data', lambda: make_df(raw_row()))
        monkeypatch.setattr(alert, '_write_health_status', lambda *a, **k: None)

    assert prominence_alert.run() is True
    assert triton_alert.run() is True

    sent_to = [call.kwargs['recipients'] for call in mock_email_sender.send.call_args_list]
    assert sent_to == [['ict@prominencemaritime.com'], TRITON_TO]


def test_health_file_per_database(prominence_alert, triton_alert):
    assert prominence_alert.health_file_name == 'health_status.txt'
    assert triton_alert.health_file_name == 'health_status_triton.txt'


# ---------------------------------------------------------------------------
# End-to-end email and log tags
# ---------------------------------------------------------------------------

def test_triton_email_end_to_end(triton_alert, tri_config, mock_event_tracker, mock_email_sender, monkeypatch):
    wire_runtime(tri_config, mock_event_tracker, mock_email_sender)
    monkeypatch.setattr(triton_alert, 'fetch_data', lambda: make_df(raw_row()))
    monkeypatch.setattr(triton_alert, '_write_health_status', lambda *a, **k: None)

    assert triton_alert.run() is True
    sent = mock_email_sender.send.call_args.kwargs
    assert sent['recipients'] == TRITON_TO
    assert sent['subject'] == 'AlertDev | PROM STAR Master Change'
    assert sent['logo_keys'] == ['triton']
    assert 'automated notification from Triton Tankers.' in sent['html_content']
    assert 'https://triton.orca.tools/crew-list?' in sent['html_content']
    assert mock_event_tracker.is_sent('master_change__triton__crew_contract_id_50001__crew_member_id_301')


def test_log_lines_of_a_run_are_tagged_with_the_database(triton_alert, tri_config, mock_event_tracker,
                                                         mock_email_sender, monkeypatch, caplog):
    from src.core.log_context import SourceFilter, current_source
    wire_runtime(tri_config, mock_event_tracker, mock_email_sender)
    monkeypatch.setattr(triton_alert, 'fetch_data', lambda: make_df(raw_row()))
    monkeypatch.setattr(triton_alert, '_write_health_status', lambda *a, **k: None)
    caplog.handler.addFilter(SourceFilter())

    with caplog.at_level(logging.INFO):
        triton_alert.run()

    assert caplog.records
    assert {r.source_tag for r in caplog.records} == {'[triton] '}
    # Lines from shared modules (here the tracker) are tagged too
    assert any(r.name == 'src.core.tracking' for r in caplog.records)
    assert current_source.get() == ''
