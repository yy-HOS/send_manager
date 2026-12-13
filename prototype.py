"""Run the Clinic Call S01 sender and receiver together on one PC."""

import sys
from dataclasses import dataclass
from datetime import datetime
from functools import partial

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

LOCATIONS = ("1-CARM", "2-CARM", "초음파실", "진료")
SENDING = "전송 중"
WAITING = "원장 확인 대기"
CONFIRMED = "원장 확인 완료"
NOTE_LIMIT = 80


@dataclass
class Call:
    location: str
    time: datetime
    note: str = ""
    status: str = SENDING


class Receiver(QWidget):
    def __init__(self, sender):
        super().__init__(sender, Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("간호실 호출")
        self.setFixedSize(320, 200)
        self.time = QLabel()
        self.location = QLabel()
        self.location.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.location.setStyleSheet("font-size: 24px; font-weight: bold")
        self.note = QPlainTextEdit()
        self.note.setAccessibleName("호출 메모")
        self.note.setReadOnly(True)
        self.note.setFixedHeight(78)
        self.note.hide()
        self.count = QLabel()
        self.confirm = QPushButton("확인")
        self.confirm.setMinimumHeight(36)
        self.confirm.clicked.connect(sender.confirm)
        heading = QHBoxLayout()
        heading.addWidget(QLabel("간호실 호출"))
        heading.addStretch()
        heading.addWidget(self.time)
        layout = QVBoxLayout(self)
        layout.addLayout(heading)
        layout.addWidget(self.location, 1)
        self.message = QLabel("호출이 있습니다", alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.message)
        layout.addWidget(self.note)
        layout.addWidget(self.confirm)
        layout.addWidget(self.count)

    def show_call(self, call, count):
        self.time.setText(call.time.strftime("%H:%M:%S"))
        self.location.setText(call.location)
        self.note.setPlainText(call.note)
        self.note.setVisible(bool(call.note))
        self.setFixedSize(320, 284 if call.note else 200)
        self.count.setText(f"미확인 호출 {count}건")
        self.show()
        area = QApplication.primaryScreen().availableGeometry()
        frame = self.frameGeometry()
        self.move(
            max(area.left(), area.right() - frame.width() - 11),
            max(area.top(), area.bottom() - frame.height() - 11),
        )


class Sender(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("1원장 호출 · 로컬 시연")
        self.resize(420, 410)
        self.setMinimumSize(360, 370)
        self.recent = []
        self.active = {}
        self.outbox = []
        self.pending = []
        self.receiver = Receiver(self)

        heading = QHBoxLayout()
        heading.addWidget(QLabel("1원장 호출"))
        heading.addStretch()
        connected = QLabel("● 연결됨 (모의)")
        connected.setStyleSheet("color: #146944")
        heading.addWidget(connected)

        grid = QGridLayout()
        self.buttons = {}
        for index, location in enumerate(LOCATIONS):
            button = QPushButton(location)
            button.setMinimumHeight(64)
            button.clicked.connect(partial(self.send, location))
            grid.addWidget(button, index // 2, index % 2)
            self.buttons[location] = button

        self.note = QLineEdit()
        self.note.setMaxLength(NOTE_LIMIT)
        self.note.setPlaceholderText(f"장소를 누르면 첨부 · 최대 {NOTE_LIMIT}자")
        note_label = QLabel("호출 메모 (선택) · 환자 정보 입력 금지")
        note_label.setBuddy(self.note)
        self.history = QListWidget()
        self.mute = QCheckBox("원장실 알림음 음소거")
        self.reopen = QPushButton("미확인 팝업 보기")
        self.reopen.clicked.connect(self.show_pending)
        footer = QHBoxLayout()
        footer.addWidget(self.mute)
        footer.addStretch()
        footer.addWidget(self.reopen)

        layout = QVBoxLayout(self)
        layout.addLayout(heading)
        layout.addWidget(note_label)
        layout.addWidget(self.note)
        layout.addLayout(grid)
        layout.addWidget(QLabel("최근 호출"))
        layout.addWidget(self.history, 1)
        layout.addLayout(footer)
        self.refresh()
        clock = QTimer(self)
        clock.timeout.connect(self.refresh_buttons)
        clock.start(1000)

    def send(self, location):
        if location in self.active:
            return
        call = Call(location, datetime.now(), self.note.text().strip())
        self.note.clear()
        self.active[location] = call
        self.outbox.append(call)
        self.recent.insert(0, call)
        del self.recent[5:]
        self.refresh()
        QTimer.singleShot(250, self, self.receive)

    def receive(self):
        call = self.outbox.pop(0)
        call.status = WAITING
        self.pending.append(call)
        self.refresh()
        self.show_pending()
        if not self.mute.isChecked():
            QApplication.beep()

    def confirm(self):
        if not self.pending:
            return
        call = self.pending.pop(0)
        call.status = CONFIRMED
        call.note = ""
        del self.active[call.location]
        self.refresh()
        self.show_pending()

    def show_pending(self):
        if self.pending:
            self.receiver.show_call(self.pending[0], len(self.pending))
        else:
            self.receiver.note.clear()
            self.receiver.hide()

    def refresh_buttons(self):
        now = datetime.now()
        for location, button in self.buttons.items():
            call = self.active.get(location)
            label = location
            if call:
                label += f"\n{call.status}"
                if call.status == WAITING:
                    elapsed = max(0, int((now - call.time).total_seconds()))
                    minutes, seconds = divmod(elapsed, 60)
                    label += f" · {minutes:02}:{seconds:02}"
            button.setText(label)
            button.setEnabled(call is None)

    def refresh(self):
        self.refresh_buttons()
        self.history.clear()
        for call in self.recent:
            self.history.addItem(f"{call.time:%H:%M:%S}   {call.location}   {call.status}")
        self.reopen.setEnabled(bool(self.pending))

    def closeEvent(self, event):
        self.receiver.hide()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    sender = Sender()
    sender.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
