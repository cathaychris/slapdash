'''A 500 must leave the keep-alive connection usable.'''
import threading
import time

import pytest
import requests
import uvicorn

from slapdash.model import Model
from slapdash.web import web_api


class Boom:
    @property
    def value(self) -> float:
        return 1.0

    def fail(self) -> int:
        raise RuntimeError('instrument offline')


@pytest.fixture
def server():
    app = web_api(Model(Boom()), info={'name': 'test'})
    config = uvicorn.Config(app, host='127.0.0.1', port=0, log_level='warning')
    srv = uvicorn.Server(config)
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    while not srv.started:
        time.sleep(0.01)
    port = srv.servers[0].sockets[0].getsockname()[1]
    yield f'http://127.0.0.1:{port}'
    srv.should_exit = True
    t.join(5)


def test_request_after_500_on_same_session(server):
    s = requests.Session()
    for _ in range(20):
        r = s.post(f'{server}/fail', json={})
        assert r.status_code == 500
        assert r.json()['detail'] == 'RuntimeError: instrument offline'
        # immediately, no sleep: used to raise ConnectionResetError
        r = s.get(f'{server}/value')
        assert r.status_code == 200


def test_500_detail_with_testclient():
    from fastapi.testclient import TestClient
    app = web_api(Model(Boom()), info={'name': 'test'})
    with TestClient(app, raise_server_exceptions=False) as client:
        r = client.post('/fail', json={})
        assert r.status_code == 500
        assert r.json() == {'detail': 'RuntimeError: instrument offline'}


class Flaky:
    broken = False

    @property
    def value(self) -> float:
        if Flaky.broken:
            raise RuntimeError('instrument offline')
        return 1.0


@pytest.fixture
def flaky_server():
    app = web_api(Model(Flaky()), info={'name': 'test'})
    Flaky.broken = True
    config = uvicorn.Config(app, host='127.0.0.1', port=0, log_level='warning')
    srv = uvicorn.Server(config)
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    while not srv.started:
        time.sleep(0.01)
    port = srv.servers[0].sockets[0].getsockname()[1]
    yield port
    srv.should_exit = True
    t.join(5)
    Flaky.broken = False


def test_clients_raise_on_server_error(flaky_server):
    '''A JSON 500 must raise in the clients, never come back as the value.'''
    from slapdash.client import RemoteError, RequestClient, SimpleRequestClient
    rc = RequestClient('127.0.0.1', port=flaky_server)
    with pytest.raises(RemoteError, match='instrument offline'):
        rc.get_param('value')
    sc = SimpleRequestClient('127.0.0.1', port=flaky_server)
    with pytest.raises(RemoteError, match='instrument offline'):
        sc.get('value')
