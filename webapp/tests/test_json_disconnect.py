"""Exercise the response writer without starting the app or broker clients."""
import json
from pathlib import Path
from textwrap import dedent
from unittest.mock import Mock

import pytest


@pytest.fixture
def respond():
    source = (Path(__file__).parents[1] / "app.py").read_text(encoding="utf-8")
    start = source.index("    def send_json(self,")
    end = source.index("    def log_message(", start)
    env = {"json": json, "json_safe_default": str, "Any": object}
    exec(dedent(source[start:end]), env)
    return env["send_json"]


@pytest.mark.parametrize("error", [ConnectionAbortedError, ConnectionResetError, BrokenPipeError])
@pytest.mark.parametrize("headers", [True, False])
def test_disconnect_stops_delivery(respond, error, headers):
    handler = Mock(close_connection=False)
    writer = handler.end_headers if headers else handler.wfile.write
    writer.side_effect = error(10053, "Client disconnected")
    respond(handler, {"candidates": []})
    assert handler.close_connection is True
    handler.send_response.assert_called_once_with(200)
    handler.end_headers.assert_called_once()
    assert handler.wfile.write.call_count == (0 if headers else 1)


def test_normal_response_and_unrelated_error(respond):
    handler = Mock(close_connection=False)
    payload = {"candidates": [{"price": 495.3}]}
    respond(handler, payload)
    body = handler.wfile.write.call_args.args[0]
    assert json.loads(body) == payload
    handler.send_header.assert_any_call("Content-Length", str(len(body)))
    assert handler.close_connection is False
    handler.wfile.write.side_effect = OSError("Unexpected I/O failure")
    with pytest.raises(OSError, match="Unexpected I/O failure"):
        respond(handler, payload)
