"""Sender transport. Qt signals carry updates from the network thread."""

import asyncio
import json
import random
import sqlite3
import ssl
from threading import Thread
from time import monotonic
from urllib.parse import urlsplit

import httpx
from PySide6.QtCore import QObject, Signal
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from pending_requests import PendingRequests

DIRECT_CONTACT = "직접 연락해 주세요."
UNKNOWN = f"처리 결과를 확인할 수 없습니다. {DIRECT_CONTACT}"
OFFLINE = f"연결되지 않았습니다. {DIRECT_CONTACT}"


class SenderClient(QObject):
    snapshot = Signal(list)
    ready_changed = Signal(bool)
    created = Signal(str, dict)
    cancelled = Signal(str, dict)
    failed = Signal(str, str, bool)

    def __init__(self, base_url, ca_file, token, *, pending_path=None):
        super().__init__()
        url = urlsplit(base_url)
        if (
            url.scheme != "https" or not url.hostname or url.username is not None
            or url.path not in ("", "/") or url.query or url.fragment
        ):
            raise ValueError("HTTPS origin required")
        self.base_url = base_url.rstrip("/") + "/api/v1"
        self.events_url = f"wss://{url.netloc}/api/v1/events"
        self.tls = ssl.create_default_context(cafile=str(ca_file))
        self.headers = {"Authorization": f"Bearer {token}"}
        self.thread = None
        self.loop = None
        self.main_task = None
        self.commands = set()
        self.active_requests = set()
        self.pending = PendingRequests(pending_path)
        self.calls = {}
        self.online = None

    def start(self):
        if self.thread is None:
            self.loop = asyncio.new_event_loop()
            self.main_task = self.loop.create_task(self.run())
            self.thread = Thread(target=self.run_loop, name="clinic-call-sender", daemon=True)
            self.thread.start()

    def run_loop(self):
        try:
            self.loop.run_until_complete(self.main_task)
        except asyncio.CancelledError:
            pass
        finally:
            self.loop.close()

    def stop(self):
        if self.thread is not None:
            self.loop.call_soon_threadsafe(self.main_task.cancel)
            self.thread.join()
            self.thread = None

    def set_online(self, online):
        if self.online != online:
            self.online = online
            self.ready_changed.emit(online)

    async def run(self):
        async with httpx.AsyncClient(
            base_url=self.base_url, verify=self.tls, headers=self.headers,
            timeout=httpx.Timeout(3, connect=2), trust_env=False,
            # A Receiver restart can leave an idle Windows TLS socket in the pool.
            limits=httpx.Limits(max_keepalive_connections=0),
        ) as http:
            self.http = http
            delay = 1
            reconcile = asyncio.create_task(self.poll_pending())
            try:
                while True:
                    try:
                        async with connect(
                            self.events_url, ssl=self.tls, additional_headers=self.headers,
                            proxy=None, open_timeout=2, close_timeout=1, max_size=16384,
                            happy_eyeballs_delay=0.25,
                        ) as events:
                            # The server registers the subscription before sending its first heartbeat.
                            await asyncio.wait_for(events.recv(), timeout=5)
                            self.calls = {}
                            await self.fetch_snapshot(http)
                            self.snapshot.emit(list(self.calls.values()))
                            await self.resolve_pending()
                            self.set_online(True)
                            delay = 1
                            while True:
                                raw = await asyncio.wait_for(events.recv(), timeout=13)
                                message = json.loads(raw)
                                call = message.get("call")
                                if call is not None and self.merge(self.calls, call):
                                    self.snapshot.emit(list(self.calls.values()))
                    except (OSError, TimeoutError, ValueError, WebSocketException, httpx.HTTPError):
                        self.set_online(False)
                        await asyncio.sleep(min(15, delay + random.uniform(0, 0.25)))
                        delay = min(15, delay * 2)
            finally:
                self.set_online(False)
                reconcile.cancel()
                for task in self.commands:
                    task.cancel()
                await asyncio.gather(reconcile, *self.commands, return_exceptions=True)

    @staticmethod
    def merge(calls, call):
        call_id = call["call_id"]
        previous = calls.get(call_id)
        if previous is not None and previous["revision"] >= call["revision"]:
            return False
        calls[call_id] = call
        ended = sorted(
            (item for item in calls.values() if item["status"] != "pending"),
            key=lambda item: item["created_at"], reverse=True,
        )
        for item in ended[50:]:
            calls.pop(item["call_id"])
        return True

    async def fetch_snapshot(self, http):
        for query in ("limit=50", "status=pending"):
            response = await http.get(f"calls?{query}")
            response.raise_for_status()
            for call in response.json():
                self.merge(self.calls, call)

    async def poll_pending(self):
        while True:
            await asyncio.sleep(5)
            if self.online:
                await self.resolve_pending()

    async def resolve_pending(self):
        await asyncio.gather(*(
            self.lookup(request_id)
            for request_id in self.pending.entries.keys() - self.active_requests
        ))

    async def lookup(self, request_id, *, during_send=False):
        try:
            async with asyncio.timeout(5):
                response = await self.http.get(f"requests/{request_id}")
            call = response.json() if response.is_success else None
        except (httpx.RequestError, TimeoutError, ValueError):
            return False
        if request_id not in self.pending.entries or (
            not during_send and request_id in self.active_requests
        ):
            return False
        if call is not None:
            self.complete_create(request_id, call)
            return True
        return False

    def forget(self, request_id):
        try:
            self.pending.remove(request_id)
        except (OSError, sqlite3.Error):
            self.failed.emit(request_id, f"로컬 요청 기록을 정리할 수 없습니다. {DIRECT_CONTACT}", True)
            return False
        return True

    def complete_create(self, request_id, call):
        self.merge(self.calls, call)
        if self.forget(request_id):
            self.created.emit(request_id, self.calls.get(call["call_id"], call))
        else:
            self.snapshot.emit(list(self.calls.values()))

    def create(self, request_id, location):
        self.submit(request_id, "calls", {"request_id": request_id, "location": location})

    def cancel(self, call_id, operation_id):
        self.submit(operation_id, f"calls/{call_id}/cancel", {"operation_id": operation_id})

    def submit(self, operation_id, path, payload):
        if self.thread is None:
            self.failed.emit(operation_id, "연결되지 않았습니다. 직접 연락해 주세요.", False)
            return
        self.loop.call_soon_threadsafe(self.enqueue, operation_id, path, payload)

    def enqueue(self, operation_id, path, payload):
        creating = path == "calls"
        previous = creating and operation_id in self.pending.entries
        if not self.online:
            self.failed.emit(operation_id, OFFLINE, previous)
            return
        if creating:
            if operation_id in self.active_requests:
                return
            if not previous:
                try:
                    self.pending.add(operation_id, payload["location"])
                except (OSError, sqlite3.Error):
                    self.failed.emit(operation_id, f"로컬 요청을 저장할 수 없습니다. {DIRECT_CONTACT}", False)
                    return
            self.active_requests.add(operation_id)
        task = self.loop.create_task(self.send(operation_id, path, payload, previous))
        self.commands.add(task)
        task.add_done_callback(self.commands.discard)
        if creating:
            task.add_done_callback(lambda _: self.active_requests.discard(operation_id))

    async def send(self, operation_id, path, payload, uncertain=False):
        creating = path == "calls"
        deadline = monotonic() + 30
        retry_delays = (0,) if uncertain else (0, 1, 2)
        for delay in retry_delays:
            if delay:
                await asyncio.sleep(delay)
            if monotonic() >= deadline or (delay and not self.online):
                break
            try:
                async with asyncio.timeout(5):
                    response = await self.http.post(path, json=payload)
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
                break
            except (httpx.RequestError, TimeoutError):
                uncertain = True
                continue

            if response.is_success:
                try:
                    call = response.json()
                except ValueError:
                    uncertain = True
                    break
                if creating:
                    self.complete_create(operation_id, call)
                else:
                    self.merge(self.calls, call)
                    self.cancelled.emit(operation_id, self.calls.get(call["call_id"], call))
                return
            if response.status_code >= 500 and response.status_code != 503:
                uncertain = True
                break
            if not uncertain:
                message = {
                    401: "장치 인증에 실패했습니다.",
                    403: "이 호출을 취소할 권한이 없습니다.",
                    409: "호출 상태가 변경되었거나 요청이 충돌했습니다.",
                    429: "요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.",
                    503: "수신 앱이 준비되지 않았습니다. 직접 연락해 주세요.",
                }.get(response.status_code, "요청이 거절되었습니다.")
                if not creating or self.forget(operation_id):
                    self.failed.emit(operation_id, message, False)
                return
            break

        if uncertain and creating and await self.lookup(operation_id, during_send=True):
            return
        if uncertain or not creating or self.forget(operation_id):
            self.failed.emit(operation_id, UNKNOWN if uncertain else OFFLINE, uncertain)
