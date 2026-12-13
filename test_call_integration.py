"""Loopback HTTPS/WSS and Windows Qt integration checks for S02."""

import hashlib
import json
import secrets
import shutil
import socket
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

    def wait_for(self, predicate, message, tick=time.sleep):
        deadline = time.monotonic() + 6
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
        from clinic_call import ReceiverWindow, SenderWindow
        from sender_client import SenderClient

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
        port = self.receiver.server.servers[0].sockets[0].getsockname()[1]
        self.sender = SenderWindow(SenderClient(f"https://127.0.0.1:{port}", self.cert, self.owner_token))
        self.addCleanup(self.sender.close)
        self.sender.show()
        self.sender.start()
        self.qt_wait(lambda: self.sender.buttons[LOCATIONS[0]].isEnabled(), "Sender did not connect")

    def qt_wait(self, predicate, message):
        def dispatch(seconds):
            self.qt.processEvents()
            time.sleep(seconds)

        self.wait_for(predicate, message, tick=dispatch)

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
