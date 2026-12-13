"""Sender transport. Qt signals carry updates from the network thread."""

import asyncio
import json
import random
import ssl
from threading import Thread
from urllib.parse import urlsplit

import httpx
from PySide6.QtCore import QObject, Signal
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException


class SenderClient(QObject):
    snapshot = Signal(list)
    ready_changed = Signal(bool)
    created = Signal(str, dict)
    cancelled = Signal(str, dict)
    failed = Signal(str, str, bool)

    def __init__(self, base_url, ca_file, token):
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
        ) as http:
            self.http = http
            delay = 1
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
                            self.set_online(True)
                            delay = 1
                            while True:
                                raw = await asyncio.wait_for(events.recv(), timeout=16)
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
                for task in self.commands:
                    task.cancel()
                await asyncio.gather(*self.commands, return_exceptions=True)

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
        for query in ("status=pending", "limit=50"):
            response = await http.get(f"calls?{query}")
            response.raise_for_status()
            for call in response.json():
                self.merge(self.calls, call)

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
        if not self.online:
            self.failed.emit(operation_id, "연결되지 않았습니다. 직접 연락해 주세요.", False)
            return
        task = self.loop.create_task(self.send(operation_id, path, payload))
        self.commands.add(task)
        task.add_done_callback(self.commands.discard)

    async def send(self, operation_id, path, payload):
        creating = path == "calls"
        uncertain = False
        for attempt in range(2):
            try:
                response = await self.http.post(path, json=payload)
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
                break
            except httpx.RequestError:
                uncertain = True
                if attempt == 0:
                    await asyncio.sleep(1)
                continue

            if response.is_success:
                signal = self.created if creating else self.cancelled
                call = response.json()
                self.merge(self.calls, call)
                signal.emit(operation_id, self.calls.get(call["call_id"], call))
                return
            if not uncertain:
                message = {
                    401: "장치 인증에 실패했습니다.",
                    403: "이 호출을 취소할 권한이 없습니다.",
                    409: "호출 상태가 변경되었거나 요청이 충돌했습니다.",
                    429: "요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.",
                    503: "수신 앱이 준비되지 않았습니다. 직접 연락해 주세요.",
                }.get(response.status_code, "요청이 거절되었습니다.")
                self.failed.emit(operation_id, message, False)
                return
            break

        if uncertain and creating:
            try:
                response = await self.http.get(f"requests/{operation_id}")
                if response.is_success:
                    call = response.json()
                    self.merge(self.calls, call)
                    self.created.emit(operation_id, self.calls.get(call["call_id"], call))
                    return
            except httpx.RequestError:
                pass
        message = (
            "처리 결과를 확인할 수 없습니다. 직접 연락해 주세요."
            if uncertain else "연결되지 않았습니다. 직접 연락해 주세요."
        )
        self.failed.emit(operation_id, message, uncertain)
