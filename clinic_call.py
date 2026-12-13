"""Run the Clinic Call sender or receiver on Windows."""

import argparse
import os
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import partial
from hashlib import sha256
from pathlib import Path
from threading import Thread
from uuid import uuid4

import uvicorn
from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from call_api import CallService
from call_store import LOCATIONS, CallError, CallStore
from device_config import load_device_hashes, load_token
from prototype import CONFIRMED, LOCATIONS as LOCATION_LABELS, SENDING, WAITING
from prototype import Call as PopupCall
from prototype import Receiver as CallPopup
from sender_client import DIRECT_CONTACT, UNKNOWN, SenderClient

LABELS = dict(zip(LOCATIONS, LOCATION_LABELS, strict=True))
STATUS = {"pending": WAITING, "acknowledged": CONFIRMED, "cancelled": "호출 취소됨"}
SEOUL = timezone(timedelta(hours=9))
UNKNOWN_STATUS = "전송 결과 확인 필요"


def local_time(call):
    return datetime.fromisoformat(call["created_at"]).astimezone(SEOUL)


def call_text(call):
    return f"{local_time(call):%H:%M:%S}   {LABELS[call['location']]}   {STATUS[call['status']]}"


def show_history(history, calls):
    selected = history.currentItem()
    selected_id = selected.data(Qt.ItemDataRole.UserRole) if selected else None
    history.clear()
    for call in calls:
        row = QListWidgetItem(call_text(call))
        row.setData(Qt.ItemDataRole.UserRole, call["call_id"])
        history.addItem(row)
        if call["call_id"] == selected_id:
            history.setCurrentItem(row)


class SenderWindow(QWidget):
    def __init__(self, client):
        super().__init__()
        self.client = client
        self.connected = False
        self.calls = {}
        self.requests = {
            request_id: (location, UNKNOWN_STATUS)
            for request_id, location in client.pending.entries.items()
        }
        self.cancellations = {}
        self.setWindowTitle("1원장 호출")
        self.resize(420, 360)
        self.setMinimumSize(360, 320)

        heading = QHBoxLayout()
        heading.addWidget(QLabel("1원장 호출"))
        heading.addStretch()
        self.connection = QLabel("연결 확인 중")
        heading.addWidget(self.connection)
        self.message = QLabel()
        self.message.setWordWrap(True)
        if self.requests:
            self.message.setText(UNKNOWN)
        self.history = QListWidget()
        self.history.currentItemChanged.connect(self.refresh_cancel_button)
        self.cancel_button = QPushButton("선택한 호출 취소")
        self.cancel_button.clicked.connect(self.cancel)

        places = QGridLayout()
        self.buttons = {}
        for index, location in enumerate(LOCATIONS):
            button = QPushButton(LABELS[location])
            button.setMinimumHeight(64)
            button.clicked.connect(partial(self.send, location))
            places.addWidget(button, index // 2, index % 2)
            self.buttons[location] = button

        layout = QVBoxLayout(self)
        layout.addLayout(heading)
        layout.addWidget(self.message)
        layout.addLayout(places)
        layout.addWidget(QLabel("최근 호출"))
        layout.addWidget(self.history, 1)
        layout.addWidget(self.cancel_button, alignment=Qt.AlignmentFlag.AlignRight)

        self.client.ready_changed.connect(self.set_ready)
        self.client.snapshot.connect(self.set_snapshot)
        self.client.created.connect(self.created)
        self.client.cancelled.connect(self.cancelled)
        self.client.failed.connect(self.failed)
        self.refresh_buttons()
        self.refresh_cancel_button()
        clock = QTimer(self)
        clock.timeout.connect(self.refresh_buttons)
        clock.start(1000)

    def start(self):
        self.client.start()

    @Slot(bool)
    def set_ready(self, connected):
        self.connected = connected
        if connected:
            self.connection.setText("● 연결됨")
            self.connection.setStyleSheet("color: #146944")
        else:
            self.connection.setText("● 연결 끊김 — 직접 연락")
            self.connection.setStyleSheet("color: #ab2424")
        self.refresh_buttons()
        self.refresh_cancel_button()

    @Slot(list)
    def set_snapshot(self, calls):
        self.calls = {call["call_id"]: call for call in calls}
        self.refresh()

    def apply_call(self, call):
        previous = self.calls.get(call["call_id"])
        if previous is None or previous["revision"] <= call["revision"]:
            self.calls[call["call_id"]] = call

    def send(self, location):
        if not self.buttons[location].isEnabled():
            return
        request_id = next(
            (key for key, (place, _) in self.requests.items() if place == location),
            None,
        ) or str(uuid4())
        self.requests[request_id] = (location, SENDING)
        self.message.clear()
        self.refresh_buttons()
        self.client.create(request_id, location)

    @Slot(str, dict)
    def created(self, request_id, call):
        resolved = self.requests.pop(request_id, None)
        self.apply_call(call)
        if resolved and resolved[1] == UNKNOWN_STATUS and not any(
            status == UNKNOWN_STATUS for _, status in self.requests.values()
        ):
            self.message.clear()
        self.refresh()

    def selected_call(self):
        selected = self.history.currentItem()
        if selected is not None:
            return self.calls.get(selected.data(Qt.ItemDataRole.UserRole))
        return None

    @Slot()
    def cancel(self):
        call = self.selected_call()
        if call is None or not self.cancel_button.isEnabled():
            return
        operation_id = str(uuid4())
        self.cancellations[operation_id] = call["call_id"]
        self.message.clear()
        self.refresh_cancel_button()
        self.client.cancel(call["call_id"], operation_id)

    @Slot(str, dict)
    def cancelled(self, operation_id, call):
        self.cancellations.pop(operation_id, None)
        self.apply_call(call)
        self.refresh()

    @Slot(str, str, bool)
    def failed(self, operation_id, message, uncertain):
        if operation_id in self.requests:
            location, _ = self.requests[operation_id]
            if uncertain:
                self.requests[operation_id] = (location, UNKNOWN_STATUS)
            else:
                del self.requests[operation_id]
            status = UNKNOWN_STATUS if uncertain else "전송 실패"
            self.message.setText(f"{LABELS[location]} {status}. {message}")
        elif operation_id in self.cancellations:
            self.cancellations.pop(operation_id)
            status = "취소 결과 확인 필요" if uncertain else "취소 실패"
            self.message.setText(f"{status}. {message}")
        self.refresh_buttons()
        self.refresh_cancel_button()

    def refresh_buttons(self):
        requests = dict(self.requests.values())
        pending = {call["location"]: call for call in self.calls.values() if call["status"] == "pending"}
        now = datetime.now(SEOUL)
        for location, button in self.buttons.items():
            label = LABELS[location]
            if location in requests:
                label += f"\n{requests[location]}"
                if requests[location] == UNKNOWN_STATUS:
                    label += "\n같은 요청 다시 보내기"
            elif location in pending:
                elapsed = max(0, int((now - local_time(pending[location])).total_seconds()))
                minutes, seconds = divmod(elapsed, 60)
                label += f"\n{WAITING} · {minutes:02}:{seconds:02}"
            button.setText(label)
            button.setEnabled(self.connected and (
                requests.get(location) == UNKNOWN_STATUS
                or (location not in requests and location not in pending)
            ))

    @Slot()
    def refresh_cancel_button(self):
        call = self.selected_call()
        self.cancel_button.setEnabled(
            self.connected
            and call is not None
            and call["status"] == "pending"
            and call["call_id"] not in self.cancellations.values()
        )

    def refresh(self):
        self.refresh_buttons()
        newest = sorted(
            self.calls.values(), key=lambda call: call["created_at"], reverse=True
        )
        shown = newest[:5]
        shown.extend(call for call in newest[5:] if call["status"] == "pending")
        show_history(self.history, shown)
        self.refresh_cancel_button()

    def closeEvent(self, event):
        self.client.stop()
        super().closeEvent(event)


class ReceiverSignals(QObject):
    initial = Signal(list)
    event = Signal(dict)
    server_failed = Signal()
    database_failed = Signal()
    ack_finished = Signal(str, object, bool)


class ReceiverWindow(QWidget):
    def __init__(self, service, host, port, cert_file, key_file):
        super().__init__()
        self.service = service
        self.calls = {}
        self.confirming = None
        self.shown_id = None
        self.restored = set()
        self.closed = False
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="receiver-store")
        self.server = uvicorn.Server(
            uvicorn.Config(
                service.app, host=host, port=port, ssl_certfile=cert_file, ssl_keyfile=key_file,
                ws="websockets-sansio", ws_max_size=4096, access_log=False,
                proxy_headers=False, timeout_graceful_shutdown=2,
            )
        )
        self.server_thread = Thread(target=self.serve, name="receiver-server", daemon=True)
        self.signals = ReceiverSignals(self)
        self.signals.initial.connect(self.restored_calls)
        self.signals.event.connect(self.state_changed)
        self.signals.server_failed.connect(self.server_failed)
        self.signals.database_failed.connect(self.database_failed)
        self.signals.ack_finished.connect(self.ack_finished)
        self.service.on_event = self.signals.event.emit
        self.service.on_database_failure = self.signals.database_failed.emit

        self.setWindowTitle("간호실 호출 · 수신")
        self.resize(380, 280)
        self.state = QLabel("수신 준비 중")
        self.history = QListWidget()
        self.reopen = QPushButton("미확인 팝업 보기")
        self.reopen.clicked.connect(self.show_pending)
        self.reopen.setEnabled(False)
        self.mute = QCheckBox("알림음 음소거")
        self.popup = CallPopup(self)
        self.startup_check = QTimer(self)
        self.startup_check.timeout.connect(self.check_server_started)

        footer = QHBoxLayout()
        footer.addWidget(self.mute)
        footer.addStretch()
        footer.addWidget(self.reopen)
        layout = QVBoxLayout(self)
        layout.addWidget(self.state)
        layout.addWidget(QLabel("최근 호출"))
        layout.addWidget(self.history, 1)
        layout.addLayout(footer)

    def start(self):
        self.worker.submit(self.load_calls)

    def load_calls(self):
        try:
            calls = self.service.store.calls()
            calls.extend(self.service.store.calls(pending=True))
        except sqlite3.Error:
            self.signals.database_failed.emit()
        else:
            self.signals.initial.emit(calls)

    @Slot(list)
    def restored_calls(self, calls):
        if self.closed:
            return
        self.calls = {call["call_id"]: call for call in calls}
        self.restored = {call["call_id"] for call in self.pending}
        self.refresh()
        self.show_pending()
        self.service.ready.set()
        self.state.setText("수신 시작 중")
        self.startup_check.start(100)
        self.server_thread.start()

    def serve(self):
        try:
            self.server.run()
        except (Exception, SystemExit):
            self.service.ready.clear()
            self.signals.server_failed.emit()

    @Slot()
    def server_failed(self):
        self.startup_check.stop()
        self.state.setText("수신을 시작할 수 없습니다. 저장 경로와 통신 설정을 확인해 주세요.")

    @Slot()
    def database_failed(self):
        self.startup_check.stop()
        self.state.setText(f"저장소 오류로 수신할 수 없습니다. {DIRECT_CONTACT}")

    @Slot()
    def check_server_started(self):
        if self.server.started:
            self.startup_check.stop()
            self.state.setText("● 호출 수신 가능")

    @property
    def pending(self):
        pending = (call for call in self.calls.values() if call["status"] == "pending")
        return sorted(pending, key=lambda call: call["created_at"])

    @Slot(dict)
    def state_changed(self, event):
        call = event["call"]
        call_id = call["call_id"]
        previous = self.calls.get(call_id)
        if previous is not None and previous["revision"] >= call["revision"]:
            return
        self.calls[call_id] = call
        self.refresh()
        if event["type"] == "call.created":
            self.show_pending()
            if not self.mute.isChecked():
                QApplication.beep()
        elif self.popup.isVisible():
            self.show_pending()

    @Slot()
    def show_pending(self):
        pending = self.pending
        if not pending:
            self.shown_id = None
            self.popup.hide()
            return
        call = pending[0]
        old_id = self.shown_id
        self.shown_id = call["call_id"]
        if self.shown_id != old_id:
            self.popup.message.setText(
                "복원된 미확인 호출입니다" if self.shown_id in self.restored else "호출이 있습니다"
            )
        self.popup.confirm.setEnabled(self.confirming is None)
        self.popup.show_call(PopupCall(LABELS[call["location"]], local_time(call)), len(pending))

    @Slot()
    def confirm(self):
        if self.shown_id is None or self.confirming is not None:
            return
        self.confirming = self.shown_id
        self.popup.confirm.setEnabled(False)
        self.worker.submit(self.save_confirmation, self.confirming)

    def save_confirmation(self, call_id):
        try:
            call = self.service.acknowledge(call_id)
        except CallError as error:
            self.signals.ack_finished.emit(call_id, error.call, error.call is None)
        except sqlite3.Error:
            self.signals.ack_finished.emit(call_id, None, True)
        else:
            self.signals.ack_finished.emit(call_id, call, False)

    @Slot(str, object, bool)
    def ack_finished(self, call_id, call, failed):
        self.confirming = None
        if call is not None:
            self.state_changed({"type": "call.acknowledged", "call": call})
        if failed and self.shown_id == call_id:
            self.popup.message.setText("확인을 저장할 수 없습니다. 다시 시도해 주세요.")
        self.popup.confirm.setEnabled(True)

    def refresh(self):
        show_history(
            self.history, sorted(self.calls.values(), key=lambda call: call["created_at"], reverse=True)[:5]
        )
        self.reopen.setEnabled(bool(self.pending))

    def closeEvent(self, event):
        self.closed = True
        self.startup_check.stop()
        self.service.ready.clear()
        self.server.should_exit = True
        self.worker.shutdown(wait=True, cancel_futures=True)
        if self.server_thread.is_alive():
            self.server_thread.join()
        self.popup.hide()
        super().closeEvent(event)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    roles = parser.add_subparsers(dest="role", required=True)
    sender = roles.add_parser("sender")
    sender.add_argument("--url", required=True)
    sender.add_argument("--ca", type=Path, required=True)
    sender.add_argument("--token-file", type=Path, required=True)
    receiver = roles.add_parser("receiver")
    receiver.add_argument("--host", default="127.0.0.1")
    receiver.add_argument("--port", type=int, default=8765)
    receiver.add_argument("--cert", type=Path, required=True)
    receiver.add_argument("--key", type=Path, required=True)
    receiver.add_argument("--device-hashes", type=Path, required=True)
    receiver.add_argument("--db", type=Path, required=True)
    args = parser.parse_args(argv)
    app = QApplication([sys.argv[0]])
    try:
        if args.role == "sender":
            token = load_token(args.token_file)
        else:
            service = CallService(CallStore(args.db), load_device_hashes(args.device_hashes))
    except sqlite3.Error as error:
        QMessageBox.critical(
            None, "Clinic Call 수신 불가",
            f"호출 저장소를 열 수 없습니다. {DIRECT_CONTACT}\n({type(error).__name__})",
        )
        return 2
    except (OSError, ValueError) as error:
        parser.exit(2, f"실행 설정을 불러올 수 없습니다 ({type(error).__name__}).\n")

    if args.role == "sender":
        try:
            identity = sha256(f"{args.url.rstrip('/')}\0{token}".encode()).hexdigest()
            pending_path = Path(os.environ["LOCALAPPDATA"]) / "ClinicCall" / "sender" / f"{identity}.db"
            client = SenderClient(args.url, args.ca, token, pending_path=pending_path)
        except (OSError, sqlite3.Error) as error:
            QMessageBox.critical(
                None, "Clinic Call 송신 불가",
                f"로컬 요청 기록 또는 인증서 파일을 열 수 없습니다. {DIRECT_CONTACT}\n({type(error).__name__})",
            )
            return 2
        except ValueError as error:
            parser.exit(2, f"송신 통신 설정을 불러올 수 없습니다 ({type(error).__name__}).\n")
        window = SenderWindow(client)
    else:
        window = ReceiverWindow(service, args.host, args.port, args.cert, args.key)
    window.show()
    window.start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
