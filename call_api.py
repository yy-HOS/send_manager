"""Authenticated Receiver API and committed call events."""

import asyncio
import logging
import re
import sqlite3
from collections.abc import Callable, Mapping
from hashlib import sha256
from hmac import compare_digest
from threading import Event, Lock
from time import monotonic
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from call_store import CallError, CallStore

API_PREFIX = "/api/v1"
BODY_LIMIT = 4096
HEARTBEAT_SECONDS = 5
REQUESTS_PER_SECOND = 5
REQUEST_BURST = 10
EVENT_QUEUE_SIZE = 32
LOG = logging.getLogger(__name__)


class CreateCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    location: Literal["CARM_1", "CARM_2", "ULTRASOUND", "CONSULTATION"]


class CancelCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation_id: UUID


def error_response(error):
    detail = {"code": error.code}
    if error.call is not None:
        detail["call"] = error.call
    headers = {"Cache-Control": "no-store"}
    if error.status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    if error.status == 429:
        headers["Retry-After"] = "1"
    return JSONResponse({"detail": detail}, status_code=error.status, headers=headers)


class CallService:
    def __init__(
        self,
        store: CallStore,
        device_hashes: Mapping[str, str],
        on_event: Callable[[dict], None] | None = None,
    ):
        """Use one Receiver process per store. The GUI callback runs in the caller's thread."""
        if not device_hashes or any(
            not isinstance(device, str)
            or not device
            or not isinstance(digest, str)
            or not re.fullmatch(r"[0-9a-fA-F]{64}", digest)
            for device, digest in device_hashes.items()
        ):
            raise ValueError("Device credentials must map device IDs to SHA-256 hex digests")
        self._device_hashes = {
            device: bytes.fromhex(digest) for device, digest in device_hashes.items()
        }
        if len(set(self._device_hashes.values())) != len(self._device_hashes):
            raise ValueError("Device credentials must be unique")
        self.store = store
        self.ready = Event()
        self.on_event = on_event
        self.on_database_failure = None
        self._rate_lock = Lock()
        self._rate = {}
        self._mutation_lock = Lock()
        self._subscriber_lock = Lock()
        self._subscribers = {}
        self.app = self._make_app()

    def _authorize(self, connection, secure_scheme):
        if connection.scope["scheme"] != secure_scheme:
            raise CallError(400, "tls_required")
        headers = connection.headers.getlist("authorization")
        parts = headers[0].split() if len(headers) == 1 else []
        if (
            len(parts) != 2
            or parts[0].lower() != "bearer"
            or len(parts[1]) > 512
            or not parts[1].isascii()
        ):
            raise CallError(401, "invalid_device_token")
        candidate = sha256(parts[1].encode("ascii")).digest()
        device_id = None
        for device, digest in self._device_hashes.items():
            if compare_digest(candidate, digest):
                device_id = device
        if device_id is None:
            raise CallError(401, "invalid_device_token")
        if not self.ready.is_set():
            raise CallError(503, "receiver_unavailable")
        self._take_request(device_id)
        return device_id

    def _take_request(self, device_id):
        with self._rate_lock:
            now = monotonic()
            tokens, then = self._rate.get(device_id, (REQUEST_BURST, now))
            tokens = min(REQUEST_BURST, tokens + (now - then) * REQUESTS_PER_SECOND)
            if tokens < 1:
                raise CallError(429, "rate_limited")
            self._rate[device_id] = (tokens - 1, now)

    def create(self, device_id, request_id, location):
        with self._mutation_lock:
            created, call = self.store.create(device_id, request_id, location)
            if created:
                self._publish("call.created", call)
            return created, call

    def acknowledge(self, call_id):
        with self._mutation_lock:
            try:
                previous = self.store.get(call_id)
                call = self.store.acknowledge(call_id)
            except sqlite3.Error as error:
                self.database_failed(error)
                raise
            if previous["revision"] != call["revision"]:
                self._publish("call.acknowledged", call)
            return call

    def database_failed(self, error):
        code = getattr(error, "sqlite_errorcode", 0) & 0xff
        LOG.error("Receiver SQLite operation failed (%s)", getattr(error, "sqlite_errorname", "unknown"))
        if code in (
            sqlite3.SQLITE_FULL, sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB,
            sqlite3.SQLITE_IOERR, sqlite3.SQLITE_READONLY, sqlite3.SQLITE_CANTOPEN,
        ):
            self.ready.clear()
            if self.on_database_failure is not None:
                self.on_database_failure()

    def cancel(self, device_id, call_id, operation_id):
        with self._mutation_lock:
            previous = self.store.get(call_id)
            call = self.store.cancel(device_id, call_id, operation_id)
            if previous["revision"] != call["revision"]:
                self._publish("call.cancelled", call)
            return call

    def _publish(self, event_type, call):
        event = {"type": event_type, "call": call}
        with self._subscriber_lock:
            for queue, loop in self._subscribers.items():
                if not loop.is_closed():
                    loop.call_soon_threadsafe(self._enqueue, queue, event)
        if self.on_event is not None:
            try:
                self.on_event(event)
            except Exception:
                LOG.error("Receiver view could not accept a committed call event")

    @staticmethod
    def _enqueue(queue, event):
        if queue.full():
            # Force a slow subscriber to reconnect and load a snapshot.
            while not queue.empty():
                queue.get_nowait()
            queue.put_nowait(None)
        else:
            queue.put_nowait(event)

    async def _send_events(self, websocket, queue):
        await websocket.send_json({"type": "heartbeat"})
        while self.ready.is_set():
            try:
                event = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
            except TimeoutError:
                event = {"type": "heartbeat"}
            if event is None or not self.ready.is_set():
                break
            await websocket.send_json(event)
        await websocket.close(code=1013)

    async def _events(self, websocket):
        try:
            self._authorize(websocket, "wss")
        except CallError as error:
            await websocket.send_denial_response(error_response(error))
            return

        queue = asyncio.Queue(EVENT_QUEUE_SIZE)
        with self._subscriber_lock:
            self._subscribers[queue] = asyncio.get_running_loop()
        try:
            await websocket.accept()
            send = asyncio.create_task(self._send_events(websocket, queue))
            receive = asyncio.create_task(websocket.receive())
            try:
                done, _ = await asyncio.wait({send, receive}, return_when=asyncio.FIRST_COMPLETED)
                if send in done:
                    send.result()
                elif receive.result()["type"] != "websocket.disconnect":
                    send.cancel()
                    await asyncio.gather(send, return_exceptions=True)
                    await websocket.close(code=1008)
            finally:
                send.cancel()
                receive.cancel()
                await asyncio.gather(send, receive, return_exceptions=True)
        except WebSocketDisconnect:
            pass
        finally:
            with self._subscriber_lock:
                del self._subscribers[queue]

    def _make_app(self):
        app = FastAPI(
            openapi_url=None,
            docs_url=None,
            redoc_url=None,
            redirect_slashes=False,
            max_body_size=BODY_LIMIT,
        )

        @app.middleware("http")
        async def authorize(request: Request, call_next):
            if request.scope["path"].startswith(API_PREFIX + "/"):
                try:
                    request.state.device_id = self._authorize(request, "https")
                except CallError as error:
                    return error_response(error)
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            return response

        @app.exception_handler(CallError)
        async def call_error(request, error):
            return error_response(error)

        @app.exception_handler(RequestValidationError)
        async def invalid_input(request, error):
            return error_response(CallError(422, "invalid_input"))

        @app.exception_handler(sqlite3.Error)
        async def database_unavailable(request, error):
            self.database_failed(error)
            return error_response(CallError(503, "database_unavailable"))

        @app.get(API_PREFIX + "/health")
        def health():
            self.store.calls(limit=1)
            return {"ready": True}

        @app.post(API_PREFIX + "/calls", status_code=201)
        def create_call(body: CreateCall, request: Request, response: Response):
            created, call = self.create(
                request.state.device_id, str(body.request_id), body.location
            )
            if not created:
                response.status_code = 200
            return call

        @app.get(API_PREFIX + "/calls")
        def list_calls(
            status: Literal["pending"] | None = None,
            limit: Annotated[int, Query(ge=1, le=50)] = 50,
        ):
            return self.store.calls(pending=status == "pending", limit=limit)

        @app.get(API_PREFIX + "/calls/{call_id}")
        def get_call(call_id: UUID):
            return self.store.get(str(call_id))

        @app.get(API_PREFIX + "/requests/{request_id}")
        def get_request(request_id: UUID, request: Request):
            return self.store.request(request.state.device_id, str(request_id))

        @app.post(API_PREFIX + "/calls/{call_id}/cancel")
        def cancel_call(call_id: UUID, body: CancelCall, request: Request):
            return self.cancel(request.state.device_id, str(call_id), str(body.operation_id))

        @app.websocket(API_PREFIX + "/events")
        async def events(websocket: WebSocket):
            await self._events(websocket)

        return app
