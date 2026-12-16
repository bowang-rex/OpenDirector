#!/usr/bin/env python3
"""Measure the wait, the read timeout and the cancellation of the model gateway.

    python3 gateway_probe.py --checkout /path/to/OpenDirector --out /path/to/out \
        [--label NAME] [--stream-seconds 200] [--teardown-seconds 30]

The script starts the checkout's ModelGateway on a loopback port, the way the
assistant starts it for one turn, in front of a local OpenAI-compatible double,
and sends one request through it for each probe:

    wait      The double streams reasoning chunks every half second for
              --stream-seconds, then a reply and [DONE].
    silence   The double sends its response headers and one chunk, then nothing.
    teardown  The double streams reasoning for --teardown-seconds. After 3 s the
              gateway is shut down in the order the assistant of the base and
              the head commit (7c0ee8fc, d80c6512) uses when a turn ends: mark
              it closed, close the listening socket, cancel the requests still
              running, wait for them to finish, then wait for the listening
              socket to close. The probe repeats the order of these statements;
              it does not run the turn code of native.py.
    cancel    The same double; after 3 s only the running request is cancelled
              while the listener stays open.

The label defaults to the checkout's HEAD commit. Results go to
<out>/<label>/gateway-probe.json, with the gateway traces and the double's log
beside it. The gateway's code is imported from the checkout; nothing in the
checkout is changed.
"""
import argparse
import asyncio
import inspect
import json
import platform
from pathlib import Path
import select
import socket
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from time import monotonic, sleep, time

TOKEN = "probe-token"
SILENT = "silent"
STREAMING = "streaming"
BRIEF = "brief"
UPSTREAM_LOG = []
SETTINGS = {"streamSeconds": 200, "teardownSeconds": 30}


def sse(delta, finish=None):
    chunk = {"id": "probe", "object": "chat.completion.chunk", "created": 1, "model": "probe",
             "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    return f"data: {json.dumps(chunk)}\n\n".encode()


class Double(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def wait_for_close(self, seconds):
        """Seconds until the client closes the connection, or None."""
        started = monotonic()
        while monotonic() - started < seconds:
            readable, _, _ = select.select([self.connection], [], [], 0.2)
            if readable:
                try:
                    if self.connection.recv(1, socket.MSG_PEEK) == b"":
                        return round(monotonic() - started, 2)
                except OSError:
                    return round(monotonic() - started, 2)
        return None

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        record = {
            "model": body.get("model"),
            "maxTokens": body.get("max_tokens", body.get("max_completion_tokens")),
            "receivedAt": time(),
        }
        kind = self.path.split("/")[1]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        if kind == SILENT:
            self.wfile.write(sse({"role": "assistant", "content": ""}))
            self.wfile.flush()
            record["clientClosedAfter"] = self.wait_for_close(900)
        elif kind in (STREAMING, BRIEF):
            seconds = SETTINGS["streamSeconds" if kind == STREAMING else "teardownSeconds"]
            sent = 0
            try:
                while sent < seconds * 2:
                    self.wfile.write(sse({"reasoning_content": "thinking "}))
                    self.wfile.flush()
                    sent += 1
                    sleep(0.5)
                for delta, finish in (({"content": "A reply after the reasoning."}, None), ({}, "stop")):
                    self.wfile.write(sse(delta, finish))
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
                record["finishedStreamingAt"] = time()
            except OSError:
                record["clientClosedWhileStreamingAt"] = time()
        record["handlerDoneAt"] = time()
        UPSTREAM_LOG.append(record)


def make_gateway(config, trace_path):
    from opendirector.agent.model_gateway import ModelGateway

    kwargs = {"trace_path": trace_path}
    accepted = inspect.signature(ModelGateway).parameters
    if "ceiling" in accepted:
        kwargs["ceiling"] = None
    if "refused_budgets" in accepted:
        kwargs["refused_budgets"] = set()
    return ModelGateway(config, "auto", TOKEN, "probe-project", "probe-turn", None, **kwargs)


async def send(port):
    """One request to the gateway, written the way the runtime writes it."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    body = json.dumps({
        "model": "as-sent-by-the-runtime",
        "messages": [{"role": "user", "content": "Hello"}],
        "stream": True,
        "max_tokens": 1234,
    }).encode()
    writer.write(
        b"POST /chat/completions HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer " + TOKEN.encode()
        + b"\r\nContent-Type: application/json\r\nContent-Length: " + str(len(body)).encode()
        + b"\r\nConnection: close\r\n\r\n" + body
    )
    await writer.drain()
    result = {"sentAt": time()}
    data = bytearray()
    while True:
        chunk = await reader.read(65536)
        if not chunk:
            break
        data.extend(chunk)
    result["endedAt"] = time()
    writer.close()
    text = data.decode("utf-8", "replace")
    result.update({
        "statusLine": text.split("\r\n", 1)[0],
        "bytes": len(data),
        "replySeen": "A reply after the reasoning." in text,
        "doneSeen": "data: [DONE]" in text,
        "completeBody": text.endswith("0\r\n\r\n"),
    })
    return result


async def cancel_requests(gateway):
    """Cancel the gateway's running requests, as the assistant does when a turn ends."""
    active = list(gateway.active)
    for pending in active:
        pending.cancel()
    await asyncio.gather(*active, return_exceptions=True)


def trace_events(path):
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        event = {"event": record["event"]}
        payload = record.get("payload")
        if isinstance(payload, dict):
            event["maxTokens"] = payload.get("max_tokens", payload.get("max_completion_tokens"))
        for key in ("status", "elapsedMs", "error", "forwardedBytes"):
            if key in record:
                event[key] = record[key]
        events.append(event)
    return events


async def run_probe(base_url, out, name, kind):
    trace = out / f"gateway-probe-{name}.trace.jsonl"
    config = {"url": f"{base_url}/{kind}/v1", "modelId": "gateway-probe", "apiKey": "dummy-key",
              "connectionType": "self_hosted", "protocol": "openai"}
    gateway = make_gateway(config, trace)
    server = await asyncio.start_server(gateway.connect, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        if name in ("teardown", "cancel"):
            task = asyncio.create_task(send(port))
            await asyncio.sleep(3)
            shutdown_at = time()
            gateway.closed = True
            if name == "teardown":
                server.close()
                await cancel_requests(gateway)
                await server.wait_closed()
                connections_dropped_at = time()
                gateway.close()
            else:
                await cancel_requests(gateway)
                connections_dropped_at = time()
            result = await asyncio.wait_for(task, 1200)
            result.update({
                "connectionsDroppedAfterShutdownSeconds": round(connections_dropped_at - shutdown_at, 2),
            })
        else:
            result = await asyncio.wait_for(send(port), 1200)
    finally:
        server.close()
        await server.wait_closed()
        active = list(gateway.active)
        for pending in active:
            pending.cancel()
        await asyncio.gather(*active, return_exceptions=True)
    result["trace"] = trace_events(trace)
    return result


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkout", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--label")
    parser.add_argument("--stream-seconds", type=int, default=200)
    parser.add_argument("--teardown-seconds", type=int, default=30)
    args = parser.parse_args()
    checkout = args.checkout.resolve()
    SETTINGS["streamSeconds"] = args.stream_seconds
    SETTINGS["teardownSeconds"] = args.teardown_seconds
    label = args.label or subprocess.run(
        ["git", "-C", str(checkout), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()[:8]
    sys.path.insert(0, str(checkout / "packages" / "core" / "src"))
    import opendirector  # noqa: E402

    if not Path(opendirector.__file__).resolve().is_relative_to(checkout):
        raise SystemExit("the gateway was not imported from the checkout")

    out = args.out / label
    out.mkdir(parents=True, exist_ok=True)
    double = ThreadingHTTPServer(("127.0.0.1", 0), Double)
    double.daemon_threads = True
    import threading

    threading.Thread(target=double.serve_forever, daemon=True).start()
    base_url = f"http://127.0.0.1:{double.server_address[1]}"
    started = time()
    probes = {"teardown": BRIEF, "cancel": BRIEF, "silence": SILENT, "wait": STREAMING}
    results = await asyncio.gather(*(run_probe(base_url, out, name, kind) for name, kind in probes.items()))
    double.shutdown()
    report = {
        "commit": label,
        "python": platform.python_version(),
        "system": platform.system(),
        "machine": platform.machine(),
        "streamSeconds": args.stream_seconds,
        "teardownSeconds": args.teardown_seconds,
        "startedAt": started,
        "probes": dict(zip(probes, results)),
        "upstream": UPSTREAM_LOG,
    }
    (out / "gateway-probe.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for name, result in report["probes"].items():
        events = [e["event"] for e in result["trace"]]
        print(f"{label} {name}: {events} "
              f"bytes={result['bytes']} done={result['doneSeen']} complete={result['completeBody']} "
              f"seconds={round(result['endedAt'] - result['sentAt'], 1)}")
    print(f"written: {out / 'gateway-probe.json'}")


if __name__ == "__main__":
    asyncio.run(main())
