from uuid import uuid4
from contextlib import ExitStack

from backend.journal import Journal
from test_backend import setup_backend  # noqa: F401


def test_websocket_pushes_requests_and_acknowledgements_to_all_receivers(setup_backend):
    client, worker, app = setup_backend
    before = list(worker.calls)
    payload = {'id': str(uuid4()), 'room': '107', 'kind': 'water'}
    with ExitStack() as stack:
        receivers = [stack.enter_context(client.websocket_connect('/api/v1/concierge/ws')) for _ in range(2)]
        for ws in receivers:
            assert ws.receive_json() == {'type': 'concierge.requests', 'data': []}
            ws.send_text('ping')
        assert client.post('/api/v1/concierge/requests', json=payload).status_code == 200
        for ws in receivers:
            message = ws.receive_json()
            assert message['type'] == 'concierge.requests'
            assert [item['id'] for item in message['data']] == [payload['id']]
        assert client.post(f"/api/v1/concierge/requests/{payload['id']}/acknowledge").status_code == 200
        for ws in receivers:
            assert ws.receive_json()['data'] == []
    assert worker.calls == before


def test_websocket_reconnect_receives_current_pending_requests(setup_backend):
    client, worker, app = setup_backend
    with client.websocket_connect('/api/v1/concierge/ws') as ws:
        assert ws.receive_json()['data'] == []
    payload = {'id': str(uuid4()), 'room': '107', 'kind': 'help'}
    client.post('/api/v1/concierge/requests', json=payload)
    with client.websocket_connect('/api/v1/concierge/ws') as ws:
        assert [item['id'] for item in ws.receive_json()['data']] == [payload['id']]


def test_concierge_delivery_deduplication_and_acknowledgement(setup_backend):
    client, worker, app = setup_backend
    before = list(worker.calls)
    payload = {'id': str(uuid4()), 'room': '107', 'kind': 'water'}
    for _ in range(2):
        assert client.post('/api/v1/concierge/requests', json=payload).status_code == 200
    items = client.get('/api/v1/concierge/requests').json()['data']
    assert len(items) == 1
    assert items[0]['room'] == '107' and items[0]['kind'] == 'water'
    assert client.post('/api/v1/concierge/requests', json={**payload, 'kind': 'help'}).status_code == 409
    assert client.post('/api/v1/concierge/requests', json={**payload, 'room': '108'}).status_code == 422
    for _ in range(2):
        assert client.post(f"/api/v1/concierge/requests/{payload['id']}/acknowledge").status_code == 200
    assert client.get('/api/v1/concierge/requests').json()['data'] == []
    assert worker.calls == before


def test_concierge_persists_across_restart(tmp_path):
    path = tmp_path / 'journal.db'
    request_id = str(uuid4())
    journal = Journal(path)
    journal.concierge_create(request_id, '107', 'towel')
    journal.close()
    journal = Journal(path)
    assert journal.concierge_list()[0]['id'] == request_id
    journal.concierge_acknowledge(request_id)
    journal.close()
    journal = Journal(path)
    assert journal.concierge_list() == []
    journal.close()
