"""Bounded, resumable Notion migration. One owner per page, one global API budget.

Uses the existing approved plan and n7 ledger. No new content processing.
"""
import argparse
import base64
import concurrent.futures as futures
import fcntl
import http.client
import json
import math
import os
from pathlib import Path
import queue
import random
import signal
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

from .notion_migrate import (REST, ScopeError, UncertainWrite, authorized, operations,
                            batches, content_hash, plain)
from .image_policy import active, require_export_context


class ReadFailure(RuntimeError):
    pass


class APIError(RuntimeError):
    def __init__(self, status, code):
        self.status = status
        super().__init__('Notion HTTP %s %s' % (status, code))


class Stopping(RuntimeError):
    pass


class GlobalLimiter:
    """Spaced global starts; adaptive 3–5 in-flight permits and shared Retry-After."""
    def __init__(self, maximum=5, interval=.36):
        self.maximum = maximum
        self.slots = min(3, maximum)
        self.minimum = interval
        self.interval = interval
        self.active = 0
        self.next_start = 0.
        self.cooldown = 0.
        self.last_throttle = 0.
        self.good = 0
        self.latency = 1.
        self.cv = threading.Condition()

    def acquire(self):
        started = time.monotonic()
        with self.cv:
            while True:
                now = time.monotonic()
                delay = max(self.next_start, self.cooldown) - now
                if self.active < self.slots and delay <= 0:
                    self.active += 1
                    self.next_start = now + self.interval
                    return time.monotonic() - started
                self.cv.wait(timeout=max(.01, min(1., delay if delay > 0 else .2)))

    def release(self, seconds, status, retry_after=0.):
        with self.cv:
            self.active -= 1
            now = time.monotonic()
            self.latency = .8 * self.latency + .2 * seconds
            if status in (429, 529):
                self.cooldown = max(self.cooldown, now + retry_after)
                self.last_throttle = now
                self.interval = min(2., self.interval * 1.4)
                self.slots = max(1, self.slots - 1)
                self.good = 0
            elif status and 200 <= status < 300:
                self.good += 1
                if self.good >= 30 and now - self.last_throttle >= 30:
                    self.interval = max(self.minimum, self.interval * .9)
                    needed = max(3, math.ceil(self.latency / self.interval) + 1)
                    self.slots = min(self.maximum, self.slots + 1, needed)
                    self.good = 0
            self.cv.notify_all()

    def snapshot(self):
        with self.cv:
            return {'slots': self.slots, 'interval': self.interval, 'inflight': self.active}


class ConnectionPool:
    """HTTP/1.1 keep-alive pool. Preserve the configured local CONNECT proxy."""
    def __init__(self, size=5):
        self.items = queue.LifoQueue()
        for _ in range(size):
            self.items.put(None)
        self.context = ssl.create_default_context()
        raw = urllib.request.getproxies().get('https')
        self.proxy = urllib.parse.urlsplit(raw) if raw else None
        if self.proxy and self.proxy.scheme != 'http':
            raise RuntimeError('Configured HTTPS proxy transport unsupported; no writes attempted')

    def new_connection(self):
        if not self.proxy:
            return http.client.HTTPSConnection('api.notion.com', timeout=90, context=self.context)
        headers = {}
        if self.proxy.username:
            value = urllib.parse.unquote(self.proxy.username) + ':' + urllib.parse.unquote(self.proxy.password or '')
            headers['Proxy-Authorization'] = 'Basic ' + base64.b64encode(value.encode()).decode()
        connection = http.client.HTTPSConnection(self.proxy.hostname, self.proxy.port or 80,
                                                 timeout=90, context=self.context)
        connection.set_tunnel('api.notion.com', 443, headers=headers)
        return connection

    def acquire(self):
        connection = self.items.get()
        return (connection or self.new_connection()), bool(connection and connection.sock)

    def release(self, connection, usable):
        if not usable:
            connection.close()
            connection = None
        self.items.put(connection)

    def close(self):
        while not self.items.empty():
            connection = self.items.get_nowait()
            if connection:
                connection.close()


class PooledREST(REST):
    def __init__(self, token, metrics_path, maximum=5):
        self.token = token
        self.pool = ConnectionPool(maximum)
        self.limiter = GlobalLimiter(maximum)
        self.metrics_path = Path(metrics_path)
        self.metrics_lock = threading.Lock()
        self.parent_locks = {}
        self.parent_cache = {}
        self.cache_lock = threading.Lock()
        self.stats = {'requests': 0, 'errors': 0, '429': 0, '529': 0,
                      'reused_connections': 0, 'network_seconds': 0., 'wait_seconds': 0.}
        self.started = time.time()

    def log(self, record):
        with self.metrics_lock:
            self.stats['requests'] += 1
            self.stats['errors'] += int(record['status'] == 0 or record['status'] >= 400)
            if str(record['status']) in ('429', '529'):
                self.stats[str(record['status'])] += 1
            self.stats['reused_connections'] += int(record['reused'])
            self.stats['network_seconds'] += record['network_seconds']
            self.stats['wait_seconds'] += record['wait_seconds']
            with self.metrics_path.open('a') as stream:
                stream.write(json.dumps(record) + '\n')

    def metrics(self):
        with self.metrics_lock:
            data = dict(self.stats)
        data.update(self.limiter.snapshot())
        data['elapsed_seconds'] = time.time() - self.started
        return data

    def request(self, method, path, data=None):
        payload = None if data is None else json.dumps(data, ensure_ascii=False).encode()
        for attempt in range(6):
            waited = self.limiter.acquire()
            connection, reused = self.pool.acquire()
            start = time.monotonic()
            status = 0
            detail = {}
            retry_after = 0.
            usable = False
            transport_failed = False
            decode_failed = False
            try:
                connection.request(method, '/v1/' + path, body=payload,
                                   headers={'Authorization': 'Bearer ' + self.token,
                                            'Notion-Version': '2026-12-01',
                                            'Content-Type': 'application/json'})
                response = connection.getresponse()
                status = response.status
                raw = response.read()
                usable = not response.will_close
                try:
                    detail = json.loads(raw)
                except (ValueError, UnicodeError):
                    decode_failed = True
                if status in (429, 529):
                    try:
                        retry_after = float(response.getheader('Retry-After') or
                                            detail.get('additional_data', {}).get('retry_after') or
                                            min(2 ** attempt, 30)) + random.random() / 4
                    except (ValueError, TypeError):
                        retry_after = min(2 ** attempt, 30)
            except (OSError, http.client.HTTPException):
                transport_failed = True
            finally:
                seconds = time.monotonic() - start
                self.pool.release(connection, usable and not transport_failed)
                self.limiter.release(seconds, status, retry_after)
                self.log({'time': time.time(), 'method': method, 'kind': path.split('/')[0],
                          'attempt': attempt, 'status': status, 'network_seconds': seconds,
                          'wait_seconds': waited, 'reused': reused,
                          'retry_after': retry_after})
            if transport_failed or decode_failed:
                if method != 'GET':
                    raise UncertainWrite('Write receipt unavailable; reconcile stable remote marker')
                if attempt == 5:
                    raise ReadFailure('GET transport exhausted')
                time.sleep(min(2 ** attempt, 10))
                continue
            if 200 <= status < 300:
                return detail
            blocked = detail.get('additional_data', {}).get('rate_limit_reason') == 'public_api_request_blocked'
            if status in (429, 529) and not blocked and attempt < 5:
                continue  # All workers obey the shared cooldown at acquire().
            if method == 'GET' and status in (500, 502, 503, 504) and attempt < 5:
                time.sleep(min(2 ** attempt, 10))
                continue
            if method != 'GET' and status >= 500:
                raise UncertainWrite('Write HTTP outcome uncertain; no blind resend')
            raise APIError(status, detail.get('code', 'unknown'))

    def siblings(self, parent, fresh=False):
        with self.cache_lock:
            lock = self.parent_locks.setdefault(parent, threading.Lock())
        with lock:
            if fresh or parent not in self.parent_cache:
                self.parent_cache[parent] = self.children(parent)
            return list(self.parent_cache[parent])

    def remember_child(self, parent, child):
        with self.cache_lock:
            lock = self.parent_locks.setdefault(parent, threading.Lock())
        with lock:
            if parent in self.parent_cache and not any(x['id'] == child['id'] for x in self.parent_cache[parent]):
                self.parent_cache[parent].append(child)


