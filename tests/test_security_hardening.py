"""Security fixes from the 1.2 audit: browser forgery, dns rebinding, key guessing,
malformed requests, streaming leaks, sandbox network, job and board limits."""
import json
import os
import pathlib
import socket
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "gateway"))
import aureon_gateway as gw  # noqa: E402
import features  # noqa: E402
import tools  # noqa: E402


class Echo(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["content-length"]))
        data = json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode()
        self.send_response(200)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture()
def gateway():
    model = ThreadingHTTPServer(("127.0.0.1", 0), Echo)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    g = gw.BoundedServer(("127.0.0.1", 0), gw.Gateway, 8)
    port = g.server_port
    gw.Gateway.cfg = dict(upstream=f"http://127.0.0.1:{model.server_port}", keys={"k"}, limiter=gw.RateLimiter(60, 3),
                          max_body=10000, max_steps=3, tools=set(), persona=None,
                          hosts={f"127.0.0.1:{port}", f"localhost:{port}"}, origins={"https://aureon.asherin.com"})
    threading.Thread(target=g.serve_forever, daemon=True).start()
    yield port
    g.shutdown(); model.shutdown()


BODY = b'{"messages":[{"role":"user","content":"hi"}]}'


def raw(port, headers, body=BODY, path="/v1/chat/completions"):
    s = socket.create_connection(("127.0.0.1", port))
    head = f"POST {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items()) + "\r\n"
    s.sendall(head.encode() + body)
    reply = s.recv(4096).decode()
    s.close()
    return int(reply.split()[1])


def base(port, **extra):
    h = {"host": f"127.0.0.1:{port}", "authorization": "Bearer k", "content-type": "application/json",
         "content-length": str(len(BODY)), "connection": "close"}
    h.update(extra)
    return h


def test_normal_request_passes(gateway):
    assert raw(gateway, base(gateway)) == 200


def test_web_page_origin_refused_but_allowed_origin_passes(gateway):
    assert raw(gateway, base(gateway, origin="https://evil.example")) == 403
    assert raw(gateway, base(gateway, origin="https://aureon.asherin.com")) == 200


def test_form_post_from_a_page_refused(gateway):
    # a page can send text/plain cross-site without a preflight; it must not run anything
    assert raw(gateway, base(gateway, **{"content-type": "text/plain"})) == 415


def test_dns_rebinding_host_refused(gateway):
    assert raw(gateway, base(gateway, host="attacker.example:80")) == 421


def test_bad_content_length_and_nested_json(gateway):
    assert raw(gateway, base(gateway, **{"content-length": "abc"})) == 400
    deep = b"[" * 50000 + b"]" * 50000
    assert raw(gateway, base(gateway, **{"content-length": str(len(deep))}), body=deep) in (400, 413)


def test_key_guessing_is_rate_limited(gateway):
    codes = [raw(gateway, base(gateway, authorization=f"Bearer guess{i}")) for i in range(6)]
    assert codes[0] == 401 and 429 in codes


def test_stream_guard_catches_secret_split_across_chunks():
    secret = "sk-test-51Hxx-DO-NOT-SHARE"
    g = gw.StreamGuard({secret})
    out = b""
    for piece in ["the key is ", "sk-test-51H", "xx-DO-NOT-", "SHARE. bye"]:
        chunk = {"choices": [{"delta": {"content": piece}}]}
        out += b"".join(g.feed(b"data: " + json.dumps(chunk).encode() + b"\n"))
    out += b"".join(g.feed(b"data: [DONE]\n"))
    text = "".join(json.loads(l[5:])["choices"][0]["delta"]["content"]
                   for l in out.decode().split("\n\n") if l.startswith("data: {"))
    assert secret not in text and "[redacted]" in text and text.endswith("bye")
    assert out.decode().rstrip().endswith("[DONE]")


def test_stream_guard_passes_tool_call_chunks_in_order():
    g = gw.StreamGuard(set())
    a = g.feed(b'data: {"choices":[{"delta":{"content":"hi"}}]}\n')
    b = g.feed(b'data: {"choices":[{"delta":{"tool_calls":[{"id":"1"}]}}]}\n')
    assert a == [] and b"hi" in b[0] and b"tool_calls" in b[1]


def test_connect_refuses_private_addresses_at_connect_time(monkeypatch):
    # the name looked public when checked, then resolves inside the network: refused when connecting
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 80))])
    with pytest.raises(OSError):
        tools._connect_public("rebind.example", 80, 5)


def test_python_has_no_network_when_supported(monkeypatch):
    monkeypatch.setenv("AUREON_ENABLE_PYTHON", "1")
    if not tools._no_network():
        pytest.skip("this system doesn't allow unprivileged network namespaces")
    out = tools.run_python("import socket\ntry:\n    socket.create_connection(('1.1.1.1', 80), timeout=3); print('NET')\nexcept OSError: print('blocked')")
    assert "blocked" in out and "NET" not in out


def test_job_limits(tmp_path):
    jobs = features.Jobs(str(tmp_path), lambda spec, on: __import__("time").sleep(2) or {})
    for _ in range(features.Jobs.MAX_ACTIVE_PER_OWNER):
        jobs.submit({"goal": "x"}, "a")
    with pytest.raises(ValueError):
        jobs.submit({"goal": "x"}, "a")
    jobs.submit({"goal": "x"}, "b")  # someone else still can


def test_board_limit(tmp_path):
    b = features.Board(str(tmp_path / "b.json"))
    (tmp_path / "b.json").write_text(json.dumps([{"id": i, "title": "t", "status": "open"} for i in range(1000)]))
    with pytest.raises(ValueError):
        b.act("post", "x", title="one more")


def test_agent_answer_goes_through_output_guard(monkeypatch):
    monkeypatch.setattr(gw, "post_json", lambda url, body, **k: {"choices": [{"message": {"content": "token ghp_abcdefghijklmnopqrstuvwxyz12"}}]})
    out = gw.run_agent("http://x", "hi", [])
    assert "ghp_" not in out["answer"]


def test_upstream_key_sent_only_to_upstream(monkeypatch):
    monkeypatch.setitem(gw.UPSTREAM, "url", "http://127.0.0.1:8080")
    monkeypatch.setitem(gw.UPSTREAM, "headers", {"authorization": "Bearer local"})
    assert gw.upstream_headers("http://127.0.0.1:8080/v1/chat/completions") == {"authorization": "Bearer local"}
    assert gw.upstream_headers("https://strong.example/v1/chat/completions") == {}
