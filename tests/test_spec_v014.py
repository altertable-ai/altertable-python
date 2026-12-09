"""Exercise the tagged server fixtures through the public HTTP transport."""

import copy
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import ClassVar

import pytest

from altertable import Altertable
from altertable.client import ApiError

FIXTURES = Path(__file__).parents[1] / "specs/product-analytics/fixtures"


@pytest.fixture
def transport():
    class Handler(BaseHTTPRequestHandler):
        records: ClassVar[list] = []

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.records.append((self.path, self.headers["X-API-Key"], payload))
            rejected = self.headers["X-API-Key"] == "unbound-key"
            self.send_response(400 if rejected else 200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                b'{"message":"environment-not-found"}' if rejected else b'{"ok":true}'
            )

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", Handler.records
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_audience_raw_batch_fixture_over_http(transport):
    url, records = transport
    fixture = json.loads((FIXTURES / "audience_raw_batch.json").read_text())
    events = copy.deepcopy(fixture["input"])
    client = Altertable("bound-key", url, "ignored", mode="audience")
    assert client.track(events) == {"ok": True}
    assert records == [("/track", "bound-key", fixture["output"]["payloads"])]
    assert events == fixture["input"]
    assert client.identify(None) is None
    assert client.alias(None) is None
    assert len(records) == 1


@pytest.mark.parametrize("method", ["track", "identify", "alias"])
def test_environment_fixture_at_each_endpoint(transport, method):
    url, records = transport
    fixture = json.loads((FIXTURES / "environment_deprecation.json").read_text())
    record = copy.deepcopy(fixture["input"])
    client = Altertable("bound-key", url, "ignored")
    assert getattr(client, method)([record]) == {"ok": True}
    assert records == [(f"/{method}", "bound-key", [fixture["output"]["payload"]])]
    assert record == fixture["input"]
    assert not hasattr(client, "environment")


def test_unbound_key_error_never_retries_with_environment(transport):
    url, records = transport
    client = Altertable("unbound-key", url, "legacy-environment")
    with pytest.raises(ApiError, match="environment-not-found"):
        client.track("Opened", "user")
    assert len(records) == 1
    assert "environment" not in records[0][2]
