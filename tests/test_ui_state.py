import copy
from uuid import uuid4

import pytest

from backend.journal import Journal
from backend.schema import DomainError
from backend.ui_state import DEFAULT_UI, apply_patch
from test_backend import setup_backend  # noqa: F401 -- shared fake-worker fixture


def packet(changes=None, prefixes=None):
    return {'type': 'ui.patch', 'client_id': str(uuid4()), 'mutation_id': str(uuid4()),
            'changes': changes or {}, 'remove_prefixes': prefixes or []}


def test_ui_patch_broadcasts_without_device_dispatch_and_late_join_restores(setup_backend):
    client, worker, app = setup_backend
    before = copy.deepcopy(worker.calls)
    with client.websocket_connect('/api/v1/ws') as first, client.websocket_connect('/api/v1/ws') as second:
        assert first.receive_json()['payload']['ui_state']['values']['shell.path'] == '/control'
        second.receive_json()
        change = packet({'control.device': 'winecellar', 'control.winecellar.selected': 'temperature', 'wine.temperature.value': 11})
        first.send_json(change)
        one, two = first.receive_json(), second.receive_json()
        assert one == two
        assert one['type'] == 'ui.state'
        assert one['payload']['values']['wine.temperature.value'] == 11
        assert client.get('/api/v1/state').json()['data']['pending_commands'] == []
        assert worker.calls == before
        with client.websocket_connect('/api/v1/ws') as late:
            assert late.receive_json()['payload']['ui_state']['values'] == one['payload']['values']
        second.send_json(packet({'control.winecellar.expanded': True}))
        assert first.receive_json()['payload']['values']['control.winecellar.expanded'] is True
        assert second.receive_json()['type'] == 'ui.state'
        assert worker.calls == before


def test_ui_state_survives_restart_without_replaying_commands(tmp_path):
    path = tmp_path / 'journal.db'
    journal = Journal(path)
    values = apply_patch(DEFAULT_UI, packet({'shell.path': '/dashboard', 'wine.form.values': {'name': '공유 와인', 'count': 2}}))
    journal.put_ui_state(values)
    journal.close()
    reopened = Journal(path)
    assert reopened.ui_state() == values
    assert reopened.recent() == []
    reopened.close()


def test_ui_form_reset_is_atomic_and_keeps_other_state():
    original = {**DEFAULT_UI, 'wine.form.values': {'name': 'old'}, 'wine.form.requestId': 'old-id', 'shoe.part': 'upper'}
    result = apply_patch(original, packet({'wine.collection.edit': 'new'}, ['wine.form.']))
    assert 'wine.form.values' not in result
    assert 'wine.form.requestId' not in result
    assert result['wine.collection.edit'] == 'new'
    assert result['shoe.part'] == 'upper'
    assert original['wine.form.values']['name'] == 'old'


@pytest.mark.parametrize('changes', [
    {'shell.path': 'https://example.com'}, {'shell.path': None}, {'control.device': 'other'},
    {'payload.action': 'operation.start'}, {'wine.value': float('nan')}, {'wine.notes': 'x' * 256001},
])
def test_invalid_ui_state_does_not_mutate_current(changes):
    current = copy.deepcopy(DEFAULT_UI)
    with pytest.raises(DomainError):
        apply_patch(current, packet(changes))
    assert current == DEFAULT_UI


def test_invalid_websocket_ui_packet_does_not_dispatch(setup_backend):
    client, worker, app = setup_backend
    before = copy.deepcopy(worker.calls)
    with client.websocket_connect('/api/v1/ws') as socket:
        socket.receive_json()
        socket.send_json(packet({'shell.path': '/not-a-screen'}))
        error = socket.receive_json()
        assert error['type'] == 'error'
        assert error['payload']['error']['code'] == 'INVALID_ARGUMENT'
        assert app.state.backend.ui_values == DEFAULT_UI
        assert worker.calls == before


def test_late_join_keeps_unresolved_shared_form_request_blocked(setup_backend):
    client, worker, app = setup_backend
    request_id = str(uuid4())
    with client.websocket_connect('/api/v1/ws') as socket:
        socket.receive_json()
        socket.send_json(packet({'wine.form.requestId': request_id, 'wine.collection.edit': 'new'}))
        assert socket.receive_json()['type'] == 'ui.state'
    result = next(value for value in client.get('/api/v1/state').json()['data']['recent_commands'] if value['request_id'] == request_id)
    assert result['status'] == 'uncertain'
    assert app.state.backend.queue.empty()
