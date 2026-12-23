"""Test the current checkout on its own ephemeral loopback port."""
import threading
from http.server import ThreadingHTTPServer

import pytest

import vault
from server import Handler
from sources import discover


@pytest.fixture(scope='session')
def base_url():
    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture(scope='session')
def runs():
    data = vault.verified()
    if not data:
        pytest.skip('Requires local, signed API responses')
    return data


@pytest.fixture(scope='session')
def sources(runs):
    return discover(runs)


@pytest.fixture(scope='session')
def full_id(sources):
    if not sources.base:
        pytest.skip('Requires a signed full routing trial and its calibration')
    return sources.base


@pytest.fixture(scope='session')
def ref_id(full_id, sources):
    return sources.controls[full_id]
