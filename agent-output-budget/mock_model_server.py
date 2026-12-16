#!/usr/bin/env python3
"""OpenAI-compatible chat completions double for the output-budget evidence.

The service answers ``POST /v1/chat/completions`` with a server-sent event
stream and writes one JSON line per request to ``--log``. The log holds the
output budget each request asked for and the reason the answer ended with.
It never records headers, message content or client addresses.

Modes (``--mode``):

``budget-sensitive``
    Mirrors the reported endpoint. A budget of 8192 tokens or less is spent
    on reasoning alone and the answer ends with ``length``. A larger budget
    produces reasoning, then an answer, and ends with ``stop``.
``always-exhausts``
    Every budget is spent on reasoning alone; the answer ends with ``length``.
``refuses-larger-budget``
    A budget above 8192 is refused with HTTP 400. The admitted budget of 8192
    produces an answer.
``slow-reasoning``
    Reasoning streams for ``--reasoning-seconds`` (default 25) in chunks every
    half second, as a reasoning model does; then the answer follows and ends
    with ``stop``. The budget does not change the answer.

Usage::

    python mock_model_server.py --port 12345 --mode budget-sensitive \
        --log requests.jsonl
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time

ADMITTED_BUDGET = 8192
MODES = ('budget-sensitive', 'always-exhausts', 'refuses-larger-budget', 'slow-reasoning')
REASONING = (
    'The user wants a short plan for a product video. ',
    'Check the request for missing details before answering. ',
    'List the shots in order and keep each step small. ',
    'Confirm that no project tool is needed for this answer. ',
)
ANSWER_EN = (
    'Here is a plan for the product video:\n\n',
    '1. Open on the product in use, three seconds.\n',
    '2. Show the two details that set it apart.\n',
    '3. Close on the call to action.\n',
)
ANSWER_ZH = (
    '这是一个产品视频的方案：\n\n',
    '1. 开场展示使用中的产品，三秒。\n',
    '2. 展示两个与众不同的细节。\n',
    '3. 以行动号召收尾。\n',
)


class RequestLog:
    """One JSON line per request, numbered in arrival order."""

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self.sequence = 0
        path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, value: dict) -> None:
        with self.lock:
            self.sequence += 1
            with self.path.open('a', encoding='utf-8') as output:
                output.write(json.dumps({'seq': self.sequence, **value}, ensure_ascii=False) + '\n')


def chunk(delta: dict, finish: str | None, usage: dict | None = None) -> bytes:
    value = {'id': 'chatcmpl-fixture', 'object': 'chat.completion.chunk', 'created': 1, 'model': 'fixture',
             'choices': [{'index': 0, 'delta': delta, 'finish_reason': finish}]}
    if usage is not None:
        value['usage'] = usage
    return ('data: ' + json.dumps(value, ensure_ascii=False) + '\n\n').encode('utf-8')


def answer_for(messages: list) -> tuple[str, ...]:
    """Answer in the language of the user message."""
    text = json.dumps(messages[-1], ensure_ascii=False) if messages else ''
    return ANSWER_ZH if any('\u4e00' <= character <= '\u9fff' for character in text) else ANSWER_EN


def handler(mode: str, log: RequestLog, frame_delay: float, reasoning_seconds: float):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, format, *args):  # noqa: A002 - signature of the base class
            """Keep the server's own log free of addresses and request lines."""

        def reply(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Connection', 'close')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            log.record({'mode': mode, 'method': 'GET', 'path': self.path, 'status': 404, 'finishReason': None})
            self.reply(404, b'{"error":{"message":"Not found","type":"invalid_request_error"}}', 'application/json')

        def do_POST(self):
            length = int(self.headers.get('Content-Length') or 0)
            try:
                payload = json.loads(self.rfile.read(length) if length else b'{}')
            except ValueError:
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            budget = payload.get('max_tokens')
            if budget is None:
                budget = payload.get('max_completion_tokens')
            budget = budget if isinstance(budget, int) and not isinstance(budget, bool) else None
            messages = payload.get('messages') if isinstance(payload.get('messages'), list) else []
            tools = payload.get('tools') if isinstance(payload.get('tools'), list) else []
            record = {'mode': mode, 'method': 'POST', 'path': self.path,
                      'model': payload.get('model') if isinstance(payload.get('model'), str) else None,
                      'stream': payload.get('stream') is True, 'maxTokens': budget,
                      'messageCount': len(messages), 'toolCount': len(tools)}
            if self.path.rstrip('/') != '/v1/chat/completions' or budget is None or not messages:
                log.record({**record, 'status': 400, 'finishReason': None})
                self.reply(400, b'{"error":{"message":"Unsupported request","type":"invalid_request_error"}}',
                           'application/json')
                return
            if mode == 'refuses-larger-budget' and budget > ADMITTED_BUDGET:
                log.record({**record, 'status': 400, 'finishReason': None})
                self.reply(400, json.dumps({'error': {
                    'message': f'max_tokens must be at most {ADMITTED_BUDGET} for this model',
                    'type': 'invalid_request_error', 'code': 'max_tokens_exceeds_model_limit'}}).encode('utf-8'),
                    'application/json')
                return
            exhausted = mode == 'always-exhausts' or (mode == 'budget-sensitive' and budget <= ADMITTED_BUDGET)
            frames = [(chunk({'role': 'assistant', 'content': ''}, None), frame_delay)]
            frames += [(chunk({'reasoning_content': text}, None), frame_delay) for text in REASONING]
            if mode == 'slow-reasoning':
                # Reasoning keeps streaming for a while, half a second between two chunks.
                frames += [(chunk({'reasoning_content': 'still thinking '}, None), 0.5)] * int(reasoning_seconds * 2)
            if exhausted:
                usage = {'prompt_tokens': 120, 'completion_tokens': budget, 'total_tokens': 120 + budget,
                         'completion_tokens_details': {'reasoning_tokens': budget}}
                frames.append((chunk({}, 'length', usage), frame_delay))
                reason = 'length'
            else:
                usage = {'prompt_tokens': 120, 'completion_tokens': 56, 'total_tokens': 176,
                         'completion_tokens_details': {'reasoning_tokens': 24}}
                frames += [(chunk({'content': text}, None), frame_delay) for text in answer_for(messages)]
                frames.append((chunk({}, 'stop', usage), frame_delay))
                reason = 'stop'
            frames.append((b'data: [DONE]\n\n', 0))
            log.record({**record, 'status': 200, 'finishReason': reason})
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Cache-Control', 'no-cache')
            self.send_header('Connection', 'close')
            self.end_headers()
            try:
                for frame, delay in frames:
                    self.wfile.write(frame)
                    self.wfile.flush()
                    time.sleep(delay)
            except (BrokenPipeError, ConnectionResetError):
                # The consumer closed the stream early. The request line above is kept; this
                # second line says that the answer was not delivered to the end.
                log.record({'mode': mode, 'event': 'clientClosedDuringStream', 'path': self.path, 'maxTokens': budget})
                return

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--port', type=int, default=12345)
    parser.add_argument('--mode', choices=MODES, required=True)
    parser.add_argument('--log', type=Path, required=True, help='JSONL file that receives one line per request')
    parser.add_argument('--reasoning-seconds', type=float, default=25,
                        help='Seconds of streamed reasoning in the slow-reasoning mode')
    parser.add_argument('--frame-delay', type=float, default=0.25,
                        help='Seconds between two streamed frames; keeps the thinking state visible on screen')
    args = parser.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1', args.port),
                                handler(args.mode, RequestLog(args.log), args.frame_delay, args.reasoning_seconds))
    server.daemon_threads = True
    print(f'mock model server mode={args.mode} port={args.port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
