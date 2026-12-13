"""Loopback HTTPS/WSS and Windows Qt integration checks."""

import asyncio
import hashlib
import json
import secrets
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import httpx
import uvicorn
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

from call_api import CallService
from call_store import LOCATIONS, CallError, CallStore
from device_config import load_token, save_token

PREFIX = "/api/v1"
LOCATION_LABELS = dict(zip(LOCATIONS, ("1-CARM", "2-CARM", "초음파실", "진료")))


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


class TLSFixture:
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.cert = Path(directory.name) / "localhost.crt"
        cls.key = Path(directory.name) / "localhost.key"
        openssl = shutil.which("openssl")
        if openssl is None:
            raise unittest.SkipTest("OpenSSL is required to generate a loopback certificate")
        subprocess.run(
            [
                openssl, "req", "-x509", "-newkey", "rsa:2048", "-noenc", "-days", "1",
                "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                "-keyout", str(cls.key), "-out", str(cls.cert),
            ],
            check=True,
            capture_output=True,
            timeout=15,
        )
        cls.tls = ssl.create_default_context(cafile=str(cls.cert))

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store_path = Path(directory.name) / "calls.db"
        self.store = CallStore(self.store_path)
        self.owner_token = secrets.token_hex(32)
        self.other_token = secrets.token_hex(32)
        device_hashes = {
            sender: hashlib.sha256(token.encode()).hexdigest()
            for sender, token in (("nurse", self.owner_token), ("other", self.other_token))
        }
        self.service = CallService(self.store, device_hashes)

    def wait_for(self, predicate, message, tick=time.sleep, timeout=6):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            tick(0.01)
        self.fail(message)


class CallAPIIntegrationTests(TLSFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.service.ready.set()
        self.server = uvicorn.Server(uvicorn.Config(
            self.service.app, host="127.0.0.1", port=0, ssl_certfile=str(self.cert),
            ssl_keyfile=str(self.key), log_level="error", access_log=False, proxy_headers=False,
            ws="websockets-sansio", timeout_graceful_shutdown=2,
        ))
        worker = threading.Thread(target=self.server.run, daemon=True)
        worker.start()
        self.addCleanup(self.stop_server, worker)
        self.wait_for(lambda: self.server.started, "HTTPS server did not start")
        port = self.server.servers[0].sockets[0].getsockname()[1]
        self.port = port
        self.url = f"https://127.0.0.1:{port}{PREFIX}"
        self.events_url = f"wss://127.0.0.1:{port}{PREFIX}/events"
        self.api = httpx.Client(
            base_url=self.url, verify=self.tls, headers=bearer(self.owner_token),
            trust_env=False, timeout=3,
        )
        self.addCleanup(self.api.close)

    def stop_server(self, worker):
        self.server.should_exit = True
        worker.join(timeout=5)
        self.assertFalse(worker.is_alive(), "HTTPS server did not stop")

    def subscribe(self, token):
        return connect(
            self.events_url, ssl=self.tls, additional_headers=bearer(token),
            proxy=None, open_timeout=3, close_timeout=2,
        )

    def next_event(self, events, kind):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            event = json.loads(events.recv(timeout=max(0, deadline - time.monotonic())))
            if event["type"] != "heartbeat":
                self.assertEqual(event["type"], kind)
                return event["call"]
        self.fail(f"missing {kind} event")

    def create(self, location=LOCATIONS[0], request_id=None):
        return self.api.post("/calls", json={
            "request_id": request_id or str(uuid4()), "location": location,
        })

    def cancel(self, call_id, operation_id, headers=None):
        return self.api.post(
            f"/calls/{call_id}/cancel", json={"operation_id": operation_id}, headers=headers,
        )

    def test_authenticated_creation_events_and_independent_calls(self):
        self.assertEqual(self.api.get("/health").json(), {"ready": True})
        with self.subscribe(self.owner_token) as events:
            received = []
            for location in LOCATIONS:
                response = self.create(location)
                self.assertEqual(response.status_code, 201, response.text)
                call = response.json()
                self.assertEqual(call["location"], location)
                self.assertEqual(call["status"], "pending")
                self.assertEqual(self.next_event(events, "call.created"), call)
                self.assertEqual(CallStore(self.store_path).get(call["call_id"]), call)
                received.append(call)
            self.assertEqual(self.api.get("/calls", params={"status": "pending"}).json(), received)
            path = f"/calls/{received[0]['call_id']}/ack"
            self.assertEqual(self.api.post(path).status_code, 404)
            acknowledged = self.service.acknowledge(received[0]["call_id"])
            self.assertEqual(acknowledged["status"], "acknowledged")
            self.assertEqual(self.next_event(events, "call.acknowledged"), acknowledged)
            self.assertEqual(self.api.get("/calls", params={"status": "pending"}).json(), received[1:])

    def test_auth_and_tls_rejection(self):
        request = {"request_id": str(uuid4()), "location": LOCATIONS[0]}
        response = self.api.post("/calls", json=request, headers=bearer("invalid-token"))
        self.assertEqual(response.status_code, 401)
        with self.assertRaises(InvalidStatus) as rejected:
            self.subscribe("invalid-token")
        self.assertEqual(rejected.exception.response.status_code, 401)
        with httpx.Client(trust_env=False, timeout=3) as untrusted:
            with self.assertRaises(httpx.ConnectError) as rejected:
                untrusted.get(f"{self.url}/health", headers=bearer(self.owner_token))
            self.assertIn("CERTIFICATE_VERIFY_FAILED", str(rejected.exception))
        with httpx.Client(verify=self.tls, trust_env=False, timeout=3) as mismatched:
            with self.assertRaises(httpx.ConnectError) as rejected:
                mismatched.get(
                    f"https://localhost:{self.port}{PREFIX}/health",
                    headers=bearer(self.owner_token),
                )
            self.assertIn("CERTIFICATE_VERIFY_FAILED", str(rejected.exception))
        with self.assertRaises(ssl.SSLCertVerificationError):
            connect(
                f"wss://localhost:{self.port}{PREFIX}/events",
                ssl=self.tls, additional_headers=bearer(self.owner_token),
                proxy=None, open_timeout=3,
            )
        self.assertEqual(self.store.calls(), [])

    def test_readiness_and_strict_input(self):
        self.service.ready.clear()
        self.assertEqual(self.api.get("/health").status_code, 503)
        self.assertEqual(self.create().status_code, 503)
        self.service.ready.set()
        self.assertEqual(self.create("INVALID").status_code, 422)
        extra = self.api.post("/calls", json={
            "request_id": str(uuid4()), "location": LOCATIONS[0], "note": "unused",
        })
        self.assertEqual(extra.status_code, 422)
        oversized = self.api.post("/calls", json={
            "request_id": str(uuid4()), "location": LOCATIONS[0], "note": "x" * 4096,
        })
        self.assertEqual(oversized.status_code, 413)
        self.assertEqual(self.store.calls(), [])

    def test_authenticated_rate_limit_has_a_separate_bucket_per_device(self):
        # Control the rate-limit clock so server load cannot affect token refill.
        with patch("call_api.monotonic", return_value=0) as now:
            self.assertEqual([self.api.get("/health").status_code for _ in range(10)], [200] * 10)
            self.assertEqual(self.api.get("/health").status_code, 429)
            self.assertEqual(self.api.get("/health", headers=bearer(self.other_token)).status_code, 200)
            now.return_value = 0.19
            self.assertEqual(self.api.get("/health").status_code, 429)
            now.return_value = 0.20
            self.assertEqual(self.api.get("/health").status_code, 200)
            self.assertEqual(self.api.get("/health").status_code, 429)

    def test_request_alias_resolves_latest_call_and_conflicts_on_changed_location(self):
        request_id, alias = str(uuid4()), str(uuid4())
        original = self.create(request_id=request_id).json()
        duplicated = self.create(request_id=alias)
        self.assertEqual(duplicated.status_code, 200)
        self.assertEqual(duplicated.json(), original)
        self.assertEqual(self.create(LOCATIONS[1], alias).status_code, 409)
        self.assertEqual(
            self.api.get(f"/requests/{alias}", headers=bearer(self.other_token)).status_code, 404
        )
        latest = self.service.acknowledge(original["call_id"])
        self.assertEqual(self.api.get(f"/requests/{alias}").json(), latest)
        self.assertEqual(self.store.calls(), [latest])

    def test_cancel_permission_and_replay_after_unread_https_response(self):
        call = self.create().json()
        call_id, operation_id = call["call_id"], str(uuid4())
        unauthorized = self.cancel(call_id, operation_id, bearer(self.other_token))
        self.assertEqual(unauthorized.status_code, 403)
        self.assertEqual(self.store.get(call_id), call)
        with self.subscribe(self.owner_token) as events:
            body = json.dumps({"operation_id": operation_id}).encode()
            request = (
                f"POST {PREFIX}/calls/{call_id}/cancel HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                f"Authorization: Bearer {self.owner_token}\r\n"
                "Content-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\n"
                "Connection: close\r\n\r\n"
            ).encode()
            with socket.create_connection(("127.0.0.1", self.port), timeout=3) as raw:
                with self.tls.wrap_socket(raw, server_hostname="127.0.0.1") as https:
                    https.sendall(request + body)
                    cancelled = self.next_event(events, "call.cancelled")
                    # The issuing connection closes without reading the cancellation response.
            replay = self.cancel(call_id, operation_id)
            self.assertEqual(replay.status_code, 200)
            self.assertEqual(replay.json(), cancelled)
            self.assertEqual(cancelled["status"], "cancelled")
            self.assertEqual(self.api.get("/calls", params={"status": "pending"}).json(), [])
            replacement = self.create()
            self.assertEqual(replacement.status_code, 201)
            self.assertNotEqual(replacement.json()["call_id"], call_id)

    def test_local_acknowledgement_and_remote_cancellation_race(self):
        call_id = self.create().json()["call_id"]
        barrier = threading.Barrier(2)

        def acknowledge():
            barrier.wait(timeout=3)
            try:
                return 200, self.service.acknowledge(call_id)
            except CallError as error:
                return error.status, error.call

        def cancel():
            barrier.wait(timeout=3)
            response = self.cancel(call_id, str(uuid4()))
            body = response.json()
            return response.status_code, body if response.is_success else body["detail"]["call"]

        with ThreadPoolExecutor(max_workers=2) as executor:
            receiver = executor.submit(acknowledge)
            sender = executor.submit(cancel)
            outcomes = [receiver.result(timeout=5), sender.result(timeout=5)]
        latest = self.api.get(f"/calls/{call_id}").json()
        self.assertEqual(sorted(status for status, _ in outcomes), [200, 409])
        self.assertEqual([result for _, result in outcomes], [latest, latest])
        self.assertEqual(latest["revision"], 2)


class QtCallIntegrationTests(TLSFixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.qt = QApplication.instance() or QApplication([])
        cls.qt.setQuitOnLastWindowClosed(False)

    def setUp(self):
        super().setUp()
        from clinic_call import ReceiverWindow

        self.receiver = ReceiverWindow(
            self.service, "127.0.0.1", 0, str(self.cert), str(self.key)
        )
        self.addCleanup(self.receiver.close)
        self.receiver.show()
        self.receiver.start()
        self.qt_wait(
            lambda: self.receiver.server is not None and self.receiver.server.started,
            "Receiver window failed to start TLS service",
        )
        self.port = self.receiver.server.servers[0].sockets[0].getsockname()[1]
        self.pending_path = self.store_path.with_name("sender.db")
        self.sender = self.make_sender()
        self.qt_wait(lambda: self.sender.buttons[LOCATIONS[0]].isEnabled(), "Sender did not connect")

    def make_sender(self):
        from clinic_call import SenderWindow
        from sender_client import SenderClient

        sender = SenderWindow(SenderClient(
            f"https://127.0.0.1:{self.port}", self.cert, self.owner_token,
            pending_path=self.pending_path,
        ))
        self.addCleanup(sender.close)
        sender.show()
        sender.start()
        return sender

    def qt_wait(self, predicate, message, timeout=6):
        def dispatch(seconds):
            self.qt.processEvents()
            time.sleep(seconds)

        self.wait_for(predicate, message, tick=dispatch, timeout=timeout)

    @staticmethod
    def click(button):
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)

    def test_click_four_locations_confirm_and_cancel_with_live_updates(self):
        for button in self.sender.buttons.values():
            self.click(button)
        self.qt_wait(lambda: len(self.receiver.pending) == 4, "Receiver missed a location")
        pending = self.store.calls(pending=True)
        self.assertCountEqual([row["location"] for row in pending], LOCATIONS)
        self.assertEqual(self.receiver.pending, pending)
        first, second, third, _ = (row["location"] for row in pending)
        self.assertEqual(self.receiver.popup.location.text(), LOCATION_LABELS[first])
        self.qt_wait(
            lambda: "원장 확인 대기" in self.sender.buttons[first].text(),
            "Sender did not show committed pending state",
        )
        self.click(self.receiver.popup.confirm)
        self.qt_wait(
            lambda: len(self.receiver.pending) == 3 and self.sender.buttons[first].isEnabled(),
            "Acknowledgement did not propagate to both windows",
        )
        self.assertEqual(self.receiver.popup.location.text(), LOCATION_LABELS[second])
        self.assertEqual([row["status"] for row in self.store.calls()], [
            "pending", "pending", "pending", "acknowledged",
        ])
        for index in range(self.sender.history.count()):
            if LOCATION_LABELS[second] in self.sender.history.item(index).text():
                self.sender.history.setCurrentRow(index)
                break
        self.assertTrue(self.sender.cancel_button.isEnabled(), "Pending row is not cancellable")
        self.click(self.sender.cancel_button)
        self.qt_wait(
            lambda: len(self.receiver.pending) == 2 and self.sender.buttons[second].isEnabled(),
            "Cancellation did not propagate to both windows",
        )
        self.assertEqual(self.receiver.popup.location.text(), LOCATION_LABELS[third])
        self.assertEqual([row["status"] for row in self.store.calls()], [
            "pending", "pending", "cancelled", "acknowledged",
        ])
        self.click(self.sender.buttons[second])
        self.qt_wait(lambda: len(self.receiver.pending) == 3, "Cancelled location could not reopen")

    def test_rapid_duplicate_click_only_stores_and_beeps_once(self):
        with patch.object(QApplication, "beep") as beep:
            button = self.sender.buttons[LOCATIONS[0]]
            for _ in range(10):
                self.click(button)
            self.qt_wait(
                lambda: bool(self.receiver.pending) and "원장 확인 대기" in button.text(),
                "Receiver and sender did not agree on the pending call",
            )
            self.assertEqual(len(self.store.calls()), 1)
            self.assertEqual(self.receiver.popup.location.text(), "1-CARM")
            beep.assert_called_once_with()

    def test_muted_call_can_be_hidden_and_reopened_without_acknowledgement(self):
        self.receiver.mute.setChecked(True)
        with patch.object(QApplication, "beep") as beep:
            self.click(self.sender.buttons[LOCATIONS[0]])
            self.qt_wait(self.receiver.popup.isVisible, "Muted call did not display")
            self.receiver.popup.close()
            self.assertFalse(self.receiver.popup.isVisible())
            self.assertEqual(self.store.calls()[0]["status"], "pending")
            self.click(self.receiver.reopen)
            self.assertTrue(self.receiver.popup.isVisible())
            self.assertEqual(self.receiver.popup.location.text(), "1-CARM")
            beep.assert_not_called()

    def test_committed_create_with_lost_response_retries_same_id(self):
        original = httpx.AsyncClient.post
        request_ids = []

        async def drop_first_response(client, path, *, json):
            request_ids.append(json["request_id"])
            result = await original(client, path, json=json)
            if len(request_ids) == 1:
                raise httpx.ReadError("committed response lost")
            return result

        with patch.object(httpx.AsyncClient, "post", drop_first_response):
            self.click(self.sender.buttons[LOCATIONS[0]])
            self.qt_wait(lambda: not self.sender.requests, "Same-ID retry did not resolve")
        self.assertEqual(len(request_ids), 2)
        self.assertEqual(request_ids[0], request_ids[1])
        self.assertEqual(len(self.store.calls()), 1)
        self.assertEqual(self.sender.client.pending.entries, {})

    def test_lost_response_recovers_after_sender_restart_with_lookup_only(self):
        original_post = httpx.AsyncClient.post
        original_get = httpx.AsyncClient.get
        request_ids = []

        async def interrupted_post(client, path, *, json):
            request_ids.append(json["request_id"])
            if len(request_ids) == 1:
                await original_post(client, path, json=json)
                raise httpx.ReadError("LAN interrupted after commit")
            raise httpx.ConnectError("LAN interrupted")

        async def interrupted_lookup(client, path, **kwargs):
            if path.startswith("requests/"):
                raise httpx.ConnectError("LAN interrupted")
            return await original_get(client, path, **kwargs)

        button = self.sender.buttons[LOCATIONS[0]]
        with patch.object(httpx.AsyncClient, "post", interrupted_post), patch.object(
            httpx.AsyncClient, "get", interrupted_lookup,
        ):
            self.click(button)
            self.qt_wait(lambda: "결과 확인 필요" in button.text(), "Uncertain state missing")
            self.assertIn("직접 연락", self.sender.message.text())
            self.sender.close()
        self.assertEqual(len(set(request_ids)), 1)
        committed = self.store.calls()[0]
        self.service.acknowledge(committed["call_id"])
        with patch.object(httpx.AsyncClient, "post", side_effect=AssertionError("Unexpected POST")) as post:
            sender = self.make_sender()
            self.assertIn(request_ids[0], sender.requests)
            self.qt_wait(lambda: sender.connected and not sender.requests, "Restart lookup did not resolve")
            post.assert_not_called()
        self.assertEqual(sender.calls[committed["call_id"]]["status"], "acknowledged")
        self.assertEqual(len(self.store.calls()), 1)

    def test_expired_unknown_request_is_not_automatically_sent(self):
        with patch.object(httpx.AsyncClient, "post", side_effect=httpx.ReadError("no response")) as post:
            with patch("sender_client.monotonic", side_effect=[0, 0, 31]):
                self.click(self.sender.buttons[LOCATIONS[0]])
                self.qt_wait(lambda: "결과 확인 필요" in self.sender.buttons[LOCATIONS[0]].text(),
                             "Unresolved request was not shown")
            self.assertEqual(post.call_count, 1)
            self.sender.close()
            sender = self.make_sender()
            self.qt_wait(lambda: sender.connected, "Sender failed to reconnect")
            self.assertEqual(post.call_count, 1)
            self.click(sender.buttons[LOCATIONS[0]])
            self.qt_wait(lambda: "결과 확인 필요" in sender.buttons[LOCATIONS[0]].text(),
                         "Manual resend did not return to the unresolved state")
            self.assertEqual(post.call_count, 2)
            self.assertEqual(post.call_args_list[0], post.call_args_list[1])
        self.assertEqual(self.store.calls(), [])
        self.assertEqual(len(sender.requests), 1)

    def test_receiver_restart_restores_only_pending_popup_without_beep(self):
        from clinic_call import ReceiverWindow

        for location in LOCATIONS[:3]:
            self.click(self.sender.buttons[location])
        self.qt_wait(lambda: len(self.receiver.pending) == 3 and not self.sender.requests,
                     "Calls were not saved and confirmed by the API")
        first, second, remaining = self.receiver.pending
        self.service.acknowledge(first["call_id"])
        self.service.cancel("nurse", second["call_id"], str(uuid4()))
        self.receiver.close()
        self.qt_wait(lambda: not self.sender.connected, "Sender still connected after shutdown")
        self.assertIn("직접 연락", self.sender.connection.text())
        self.assertTrue(all(not button.isEnabled() for button in self.sender.buttons.values()))

        devices = {"nurse": hashlib.sha256(self.owner_token.encode()).hexdigest()}
        service = CallService(CallStore(self.store_path), devices)
        receiver = ReceiverWindow(service, "127.0.0.1", self.port, str(self.cert), str(self.key))
        self.addCleanup(receiver.close)
        with patch.object(QApplication, "beep") as beep:
            receiver.show()
            receiver.start()
            self.qt_wait(receiver.popup.isVisible, "Receiver restart did not restore popup")
            self.qt_wait(lambda: self.sender.connected, "Sender did not reconnect after Receiver restart")
            beep.assert_not_called()
        self.assertEqual([call["call_id"] for call in receiver.pending], [remaining["call_id"]])
        self.assertIn("복원", receiver.popup.message.text())

    def test_event_disconnect_recovers_state_from_rest(self):
        self.click(self.sender.buttons[LOCATIONS[0]])
        self.qt_wait(lambda: bool(self.receiver.pending) and not self.sender.requests, "Call missing")
        call_id = self.receiver.pending[0]["call_id"]
        with self.service._subscriber_lock:
            queue, loop = next(iter(self.service._subscribers.items()))
            # Change the database without publishing an event, then close only WSS.
            self.store.acknowledge(call_id)
            loop.call_soon_threadsafe(queue.put_nowait, None)
        self.qt_wait(lambda: self.sender.connected and self.sender.calls.get(call_id, {}).get(
            "status") == "acknowledged", "REST resync did not recover missed acknowledgement")
        self.assertTrue(self.receiver.server.started)

    def test_heartbeat_loss_blocks_new_calls_within_fifteen_seconds(self):
        async def silent_after_handshake(websocket, queue):
            await websocket.send_json({"type": "heartbeat"})
            await asyncio.Future()

        self.sender.close()
        with patch.object(self.service, "_send_events", silent_after_handshake):
            sender = self.make_sender()
            try:
                self.qt_wait(lambda: sender.connected, "Sender handshake did not complete")
                self.qt_wait(lambda: not sender.connected, "Heartbeat loss did not go offline",
                             timeout=15)
                self.assertIn("직접 연락", sender.connection.text())
                self.assertTrue(all(not button.isEnabled() for button in sender.buttons.values()))
            finally:
                sender.close()

    def test_full_database_during_confirmation_preserves_pending_popup(self):
        self.click(self.sender.buttons[LOCATIONS[0]])
        self.qt_wait(lambda: bool(self.receiver.pending) and not self.sender.requests, "Call missing")
        call_id = self.receiver.pending[0]["call_id"]
        error = sqlite3.OperationalError("database or disk is full")
        error.sqlite_errorcode = sqlite3.SQLITE_FULL
        error.sqlite_errorname = "SQLITE_FULL"
        with patch.object(self.store, "acknowledge", side_effect=error):
            self.click(self.receiver.popup.confirm)
            self.qt_wait(lambda: "저장할 수 없습니다" in self.receiver.popup.message.text(),
                         "Confirmation error not visible")
        self.assertTrue(self.receiver.popup.isVisible())
        self.assertFalse(self.service.ready.is_set())
        self.assertIn("수신할 수 없습니다", self.receiver.state.text())
        self.assertEqual(self.store.get(call_id)["status"], "pending")
        self.qt_wait(lambda: not self.sender.connected, "Sender did not detect the unavailable Receiver")
        self.assertEqual(self.sender.calls[call_id]["status"], "pending")

    def test_corrupt_database_is_preserved(self):
        corrupt_path = self.store_path.with_name("corrupt.db")
        content = b"damaged database content"
        corrupt_path.write_bytes(content)
        with self.assertRaises(sqlite3.DatabaseError):
            CallStore(corrupt_path)
        self.assertEqual(corrupt_path.read_bytes(), content)


@unittest.skipUnless(sys.platform == "win32", "Device token storage uses Windows DPAPI")
class DeviceTokenIntegrationTests(unittest.TestCase):
    def test_token_round_trip_uses_dpapi(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "device.dpapi"
            token = secrets.token_hex(32)
            save_token(path, token)
            self.assertNotIn(token.encode(), path.read_bytes())
            self.assertEqual(load_token(path), token)


if __name__ == "__main__":
    unittest.main()
