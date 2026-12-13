# Clinic Call 개발 세션 계획

기준 문서는 [제품 요구사항 v1.1](./prd_v1.1.md)과 [개발 실행 프롬프트 v1.2](./prd_v1.2.md)다.

## 재개

새 채팅에서 `dev-sessions.md의 현재 세션을 이어서 진행해줘`라고 요청한다. 특정 단계는 `dev-sessions.md의 S03을 진행해줘`처럼 지정한다.

1. 프로젝트 지침과 `git status --short`를 확인하고, 아래 **현재 상태**와 선택한 세션 블록만 읽는다.
2. 블록의 입력과 선행 완료 조건을 확인한다. 세부 계약, 승인 여부, 변경된 요구사항 때문에 원문이 필요하면 블록에 나온 PRD 절이나 ID만 찾아 읽는다.
3. 완료 조건을 검증한 뒤 현재 상태를 갱신한다. 미완료면 같은 세션 ID와 다음 작업을 남긴다. 승인과 현장 확인은 실제 결과가 있을 때 기록한다.
4. 첫 채팅의 컨텍스트 사용량이 50% 이상으로 확인되거나 새 개발 세션으로 넘어갈 때, 변경 파일과 검증 결과 및 다음 작업을 저장하고 Orca에 새 Codex 채팅을 연다. 같은 작업을 이어가는 경우 현재 세션 ID를 넘긴다. 새 채팅에는 사용자 확인 요청만 전달하고, 그 채팅에서 사용자가 명시적으로 시작을 확인할 때까지 개발 작업을 진행하지 않는다. 사용량을 조회할 수 없는 환경에서는 비율을 추정하지 않고, 개발 세션이 바뀔 때 이 절차를 적용한다.

## 현재 상태

- 현재 세션: S05 현장 파일럿 및 운영 인수. 사용자가 이 세션의 채팅에서 착수를 직접 확인했다. S04 Windows x64 Sender·Receiver 배포 폴더와 Python 미설치 검증 로그의 최종 상태 `S04 CLEAN WINDOWS PASS`를 확인했다. 현장 검증과 운영 인수는 대기 중이다.
- S05 다음 작업: 아래 자체 시험 체크리스트에 따라 본인이 같은 LAN의 두 Windows PC에서 S04 패키지를 실행하고 결과를 기록한다. 기존 권한이나 시험 환경으로 진행하기 어려운 항목은 미실행 사유와 재시험 조건을 남긴다. 정식 출시와 운영 인수는 S05 완료 조건을 따른다.
- S04 산출물: PRD v1.1 §10의 Windows 설치 산출물과 안내를 `packaging/`에 추가했다. PyInstaller 6.22.3과 hooks-contrib 2026.11로 Sender·Receiver를 각각 `onedir`로 빌드했다. 설치 후 Python 없이 DPAPI 장치 설정을 만들 수 있도록 Sender에 기존 `device_config.py` 명령을 연결했다. 시작 오류와 수신 로그를 볼 수 있도록 콘솔을 유지했다. 로컬 패키지는 `%LOCALAPPDATA%/ClinicCall/s04/package/dist`에 있으며 두 폴더에 `qwindows.dll`과 SQLite 3.55.0 DLL을 확인했다.
- S04 검증: FR-01~11·19의 로컬 범위를 Python 3.13.18에서 `python -B -m unittest -q test_call_store test_call_integration`으로 Windows Qt·offscreen 각각 23건 통과했다. 네 장소, 중복 클릭, 저장 후 응답 유실, 재시작 복구, 인증·인증서 실패, 확인·취소 경합을 포함한다. FR-11 및 TC-22에 대해 음소거 상태에서 팝업 닫기·재표시와 미확인 보존을 추가 검증했다. 개발 Windows 11 x64에서 Python 경로와 관련 환경 변수를 제외한 상태로 패키지의 DPAPI 설정, HTTPS 준비, 인증된 WSS 구독, Windows UI Automation을 통한 네 장소 클릭 및 원장 확인의 DB 반영을 검증했다. `uv pip check`도 통과했다.
- S04 Python 미설치 검증(2026-12-13): 네트워크 어댑터가 없는 새 QEMU 가상 PC에 Windows 11 IoT Enterprise LTSC Evaluation x64(빌드 26100)를 설치했다. 설치 앱 목록, Python 등록 레지스트리, 명령 경로를 확인했으며 Microsoft Store 별칭을 제외한 Python 설치 항목은 없었다. 배포 실행 파일의 SHA-256이 `12e827b` 빌드와 일치함을 확인했다. Sender의 DPAPI 장치 설정, Receiver HTTPS 준비, Sender 인증 WSS 연결을 통과했다. 게스트 화면에서 네 장소를 직접 눌러 장소별 호출이 한 건씩 저장된 것을 확인했다. 양쪽 앱을 재실행하자 Receiver가 남은 미확인 3건을 복원했고, 각 팝업에서 확인한 뒤 인증된 API로 네 호출이 모두 `acknowledged`이며 총 4건인지 확인했다. 첫 UI 자동화의 버튼 탐색과 첫 수동 검증의 PowerShell 배열 집계에 실패해 직접 조작 및 응답 배열의 행별 재검증으로 마쳤다. 최종 로그 `%LOCALAPPDATA%/ClinicCall/s04/clean-vm/guest.log`의 마지막 상태는 `S04 CLEAN WINDOWS PASS`다.
- S04 테스트 환경: Microsoft Evaluation Center의 Windows 11 IoT Enterprise LTSC 평가판 ISO를 사용했다. 다운로드의 SHA-256은 같은 파일명으로 공개된 체크섬과 일치했고, Microsoft 검증 PDF에는 다른 값이 기재돼 있었다. [Microsoft 다운로드](https://www.microsoft.com/en-us/evalcenter/download-windows-11-iot-enterprise-ltsc-eval), [체크섬 차이 기록](https://learn.microsoft.com/en-us/answers/questions/6061812/request-for-official-sha-256-verification)
- 현장 대기: 실제 병원 두 PC의 LAN 분리·복구와 목표 지연, 디스크 부족, 화면 배율, 잠금 해제, EMR 포커스, 실제 알림음 및 운영 승인. 로컬 LAN·DB 오류는 장애 주입으로 확인했다. 8시간·500회 운영 검증(TC-20)은 미실행이다.
- S04 문서 조회: Context7 미연결로 공식 자료를 사용했다. PyInstaller / 6.22.3 / [onedir 배포](https://pyinstaller.org/en/v6.22.3/operating-mode.html#bundling-to-one-folder), [QtGui 훅](https://github.com/pyinstaller/pyinstaller/blob/ecd7993d65c43b254f4e3f718e36d5b4a70a3ed5/PyInstaller/hooks/hook-PySide6.QtGui.py#L12-L14), [Windows 콘솔 스트림](https://pyinstaller.org/en/v6.22.3/common-issues-and-pitfalls.html#sys-stdin-sys-stdout-and-sys-stderr-in-noconsole-windowed-applications-windows-only) / 내장 런타임, Qt 플러그인 수집, 진단 출력. pyinstaller-hooks-contrib / 2026.11 / [Uvicorn 훅](https://github.com/pyinstaller/pyinstaller-hooks-contrib/blob/b3958c85c720bc027071c1507f35df330289b7e0/_pyinstaller_hooks_contrib/stdhooks/hook-uvicorn.py#L12-L14) / 동적 프로토콜 모듈 수집. SQLite / 3.55.0 / [WAL 결함 수정 버전](https://www.sqlite.org/wal.html#the_wal_reset_bug) / 빌드 시 수정된 SQLite 런타임 확인.
- S03 구현: FR-07~09. `sender_client.py`, `pending_requests.py`, `clinic_call.py`에서 전송 전에 요청 ID와 장소를 저장하고, 재연결·재시작 후 동일 ID를 조회한다. 오래된 미확정 요청은 직원이 선택할 때만 같은 ID로 한 번 재전송한다. 요청 기록은 Windows 사용자별 `%LOCALAPPDATA%/ClinicCall/sender`에서 서버 URL과 장치 인증 정보의 해시로 구분한다. 수신기 재시작 후 이전 Windows TLS 연결이 재사용되는 문제를 재현해 송신 REST 연결의 keep-alive를 비활성화했다.
- S03 수신 복구: `call_api.py`와 `clinic_call.py`에서 심각한 DB 오류를 감지하면 수신 준비 상태를 해제하고 직접 연락을 안내한다. 확인 저장 실패 시 팝업과 미확인 상태를 유지한다. 재시작 시 저장된 미확인 호출만 소리 없이 복원한다. 심각한 DB 오류로 중단된 수신기는 저장소 문제를 해결한 뒤 재시작한다.
- S03 검증: Windows Qt와 offscreen 각각 `python -B -m unittest -q test_call_store test_call_integration` 22건 통과, `pip check` 및 `git diff --check` 통과. TC-05~10·12·18~19·24·27·33의 로컬 범위에서 응답 유실 후 같은 ID 재시도, heartbeat 중단 후 15초 이내 신규 호출 차단, 송·수신 앱 재시작, WSS 재구독 및 REST 동기화, 인증서 거절, DB 쓰기 실패와 손상 파일 보존, 30초 이후 자동 재전송 차단, 취소·확인 경합을 검증했다. LAN 분리와 디스크 부족은 루프백 장애 주입으로 시험했다. 실제 병원 두 PC의 LAN·절전/잠금·EMR 포커스·화면 배율·알림음 및 운영 승인은 현장 대기다.
- S03 문서 조회: Context7 미연결로 공식 문서를 조회했다. Python / 3.12.10 / [asyncio 시간 제한](https://docs.python.org/3.12/library/asyncio-task.html#asyncio.timeout), [sqlite3 예외](https://docs.python.org/3.12/library/sqlite3.html#sqlite3.Error) / 요청 시간 제한, SQLite 오류 코드 접근. SQLite / 3.49.1 / [오류 코드](https://www.sqlite.org/rescode.html) / 확장 코드에서 기본 오류 분류. HTTPX / 0.29.0 / [예외](https://www.python-httpx.org/exceptions/), [연결 풀 제한](https://www.python-httpx.org/advanced/resource-limits/) / 연결·응답 예외 분류 및 유휴 연결 재사용 제어.
- S02 저장 계층: FR-04~06·19를 `call_store.py`에 구현했다. `test_call_store.py`에서 호출 10건 경합 시 한 건 생성, 네 장소 독립 저장과 재개방, 요청 ID 통합·충돌, 취소 권한·재시도, 확인과 취소의 경합을 검증했다.
- S02 통신·앱 연동: FR-02~06·10·19. `call_api.py`는 저장 완료 후 WSS 이벤트를 발행하며, `sender_client.py`는 인증서와 호스트명을 검증하고 구독 후 스냅샷과 이벤트를 revision으로 병합한다. `device_config.py`는 Windows DPAPI로 송신 토큰을 보호하며 수신기에는 SHA-256 해시를 등록한다. `clinic_call.py`는 Sender와 Receiver를 별도 앱으로 실행하며 확인은 Receiver 화면에서 저장한다. 취소 응답 유실 시 동일 작업 ID를 재사용한다.
- S02 검증: Windows Qt와 offscreen 각각 `python -B -m unittest -v test_call_store test_call_integration` 14건 통과. TC-01~04·11~14·25~27·32~33의 로컬 P0 범위에서 네 장소 팝업과 저장 순서, 확인·취소 회신, 중복 클릭 10회의 저장·알림 각 1회, 인증·인증서 거절, 요청 검증과 제한, 확인·취소 경합, 취소 응답 유실 후 동일 작업 ID 재시도, 요청 ID 매핑을 검증했다. DPAPI 왕복과 별도 CLI 프로세스 실행, IPv6 우선 `localhost`에서 IPv4 수신기로 WSS 구독 및 HTTPS 스냅샷 조회, `pip check`도 통과했다. offscreen 인증서 거절 검증 중 Windows asyncio 연결 정리 경고가 한 차례 발생했고 서버는 종료됐다.
- 로컬 실행: `python -B device_config.py generate-local nurse <token.dpapi> <devices.json>`으로 로컬 장치 설정을 준비한다. SAN이 `localhost`인 개발용 TLS 인증서·키와 신뢰할 CA 파일을 준비한 뒤 Receiver는 `python -B clinic_call.py receiver --cert <cert> --key <key> --device-hashes <devices.json> --db <calls.db>`, Sender는 `python -B clinic_call.py sender --url https://localhost:8765 --ca <ca> --token-file <token.dpapi>`로 실행한다. 인증서 키, 장치 설정, DB 파일은 작업 트리 밖에 둔다.
- S02 통신 문서 조회: FastAPI / 0.168.0 / [본문 크기](https://fastapi.tiangolo.com/advanced/request-body-limits/), [WebSocket](https://fastapi.tiangolo.com/reference/websockets/) / 요청 제한과 인증 거절 응답. Pydantic / 2.14.4 / [ConfigDict](https://pydantic.dev/docs/validation/latest/api/pydantic/config/) / 추가 필드 거절. Uvicorn / 0.56.0 / [설정](https://uvicorn.dev/settings/), [WebSocket](https://uvicorn.dev/concepts/websockets/) / TLS와 SansIO. HTTPX / 0.29.0 / [SSL](https://www.python-httpx.org/advanced/ssl/) / CA와 호스트명 검증. websockets / 17.4 / [asyncio 클라이언트](https://websockets.readthedocs.io/en/17.4/reference/asyncio/client.html) / TLS 컨텍스트, 인증 헤더, 연결 제한 시간. Windows DPAPI / Win32 / [CryptProtectData](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata), [CryptUnprotectData](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptunprotectdata) / 현재 Windows 사용자 범위 암호화와 복호화. Context7 미연결로 공식 문서를 조회했다.
- S02 문서 조회: Python sqlite3 / 3.12.10 / [트랜잭션 제어](https://docs.python.org/3.12/library/sqlite3.html#transaction-control-via-the-isolation-level-attribute) / 명시적 쓰기 트랜잭션. SQLite / 3.49.1 / [트랜잭션](https://www.sqlite.org/lang_transaction.html#deferred_immediate_and_exclusive_transactions), [부분 고유 인덱스](https://www.sqlite.org/partialindex.html#unique_partial_indexes), [외래 키](https://www.sqlite.org/foreignkeys.html#fk_enable), [WAL](https://www.sqlite.org/wal.html#the_wal_reset_bug) / 쓰기 잠금, 장소별 중복 제약, 연결별 외래 키, WAL 결함과 수정 버전. Context7 미연결로 공식 문서를 조회했다.
- S02 로컬 가정: 한 Receiver 프로세스만 DB 파일을 열고 프로세스 내부 SQLite 연결을 직렬화한다. 배포 환경의 SQLite는 WAL 결함 수정 버전으로 검증한다. 메모 전송·저장 승인 및 병원 운영 설정 상태는 아래 기록을 따른다.
- 완료 세션: S00 로컬 착수 준비, S01 화면 프로토타입, S02 통신 및 호출 저장 MVP, S03 장애 대응 및 복구, S04 Windows 패키징 및 P0 통합 검증. 사용자가 S01 화면과 선택 메모 기능을 승인했고 S02~S04 시작을 각 채팅에서 직접 확인했다.
- 마지막 작업 커밋: `git log -1 --oneline -- dev-sessions.md`로 확인.
- 변경 파일·결정·가정: FR-01~04·11 화면 흐름을 `prototype.py`에 구현하고 `requirements.txt`에 PySide6 6.12.1을 고정했다. Python 3.12.10 가상환경에서 두 화면이 메모리 내 모의 호출을 공유한다. 주 모니터 우측 하단 팝업과 Windows 기본 알림음 1회는 시연용이다.
- 승인·현장 대기: v1.1 §14의 병원 PC·LAN·설치 권한과 운영 기본값은 승인 대기 상태다. P1은 범위 승인 후 진행한다.
- 검증 명령·결과: 가상환경의 `python -m pip check` 통과. QtTest 시연 흐름을 offscreen과 Windows 플랫폼에서 각각 실행해 네 장소, 중복 방지, 수신 순서, 확인 회신, 팝업 작업 영역, 알림 호출 횟수·음소거, 팝업 다시 열기, 최근 5건을 검증했다. Windows 시연 창 제목 확인. 실제 음량, EMR 포커스, 현장 DPI는 확인 대기.
- 시연 실행: PowerShell에서 `& "$env:LOCALAPPDATA\ClinicCall\dev-venv\Scripts\python.exe" -B prototype.py`.
- 선택 메모: `prototype.py`와 `prd_v1.2.md`에 반영했다. 최대 80자 한 줄 입력이며, 접수된 호출에만 첨부하고 입력란을 비운다. 팝업에서만 본문을 읽을 수 있고 확인하면 지운다. Windows 및 offscreen QtTest에서 길이 제한, 공백 처리, 중복 호출 시 초안 유지, 호출별 본문 분리, 팝업 다시 열기, 확인 후 삭제 및 기존 호출 흐름을 검증했다.
- 메모 문서 조회: PySide6 / 6.12.1 / [QLineEdit](https://doc.qt.io/qtforpython-6/PySide6/QtWidgets/QLineEdit.html), [QPlainTextEdit](https://doc.qt.io/qtforpython-6/PySide6/QtWidgets/QPlainTextEdit.html) / Qt 공식 문서에서 입력 길이 제한 및 일반 텍스트 표시 API를 확인했다.
- 문서 조회: PySide6 / 6.12.1 / [Qt 창 속성](https://doc.qt.io/qtforpython-6/PySide6/QtCore/Qt.html), [QScreen](https://doc.qt.io/qtforpython-6/PySide6/QtGui/QScreen.html), [시그널과 슬롯](https://doc.qt.io/qtforpython-6/tutorials/basictutorial/signals_and_slots.html), [QApplication](https://doc.qt.io/qtforpython-6/PySide6/QtWidgets/QApplication.html) / Context7 연결이 없어 Qt 공식 문서에서 비활성 표시, 화면 작업 영역, 시그널 연결, 기본 알림음을 확인했다.

## S00 요구 확정 및 로컬 착수 준비

v1.1 §12의 0단계. §14에서 승인 항목과 로컬 가정을 확인하고, v1.2 §1을 기준으로 Python 및 사용할 의존 버전을 확인한다. 완료 조건은 승인 상태, 현장 확인 항목, 로컬 실행 가정이 기록되고 S01 착수에 필요한 조건이 확보되는 것이다.

## S01 송신·수신 화면 프로토타입

v1.1 §12의 1단계. S00의 결정 사항을 입력으로 사용한다. §4, FR-01~04, FR-11을 기준으로 네 장소 버튼, 수신 팝업, 상태 표시와 알림 흐름을 확인한다. 완료 조건은 화면 시연과 버튼·팝업·상태 표현의 승인 여부가 기록되는 것이다.

## S02 통신 및 호출 저장 MVP

S01의 메모 승인은 로컬 시연 범위다. 실제 PC 간 메모 전송과 본문 보존은 PRD v1.2 §2에 따라 별도 승인 대상이다.

v1.1 §12의 2단계. S01 화면 계약을 사용한다. §6~7의 API·저장·인증 계약과 FR-02~06·10·19를 적용한다. 완료 조건은 정상 클릭부터 원장 확인까지 두 앱에서 동작하고, 중복 방지, 독립 호출, 인증 거절, 취소와 확인 경합을 검증하는 것이다. 관련 인수 기준은 TC-01~04·11~14·25~27·32~33이다. 승인된 P0 범위에 적용되는 시나리오를 실행한다.

## S03 장애 대응 및 복구

v1.1 §12의 3단계. S02 통신 계약과 저장 상태를 입력으로 사용한다. FR-07~09와 §6의 복구 규칙을 적용한다. 완료 조건은 저장 후 응답 유실, 연결 장애, 양쪽 앱 재시작, DB 오류, 인증서 실패의 결과를 검증하는 것이다. 관련 인수 기준은 TC-05~10·12·18~19·24·27·33이다.

## S04 Windows 패키징 및 P0 통합 검증

v1.1 §12의 4단계. S03까지 통과한 앱을 입력으로 사용한다. §10의 설치 절차와 v1.2 §3에 따라 Sender와 Receiver를 패키징한다. 완료 조건은 P0 필수 검증 결과와 Python 미설치 Windows 테스트 PC에서 두 역할을 실행한 결과가 기록되는 것이다.

## S05 현장 파일럿 및 운영 인수

v1.1 §12의 5~6단계. S04 패키지와 검증 기록을 사용한다. §11의 출시 조건과 §14의 운영 설정에 따라 실제 두 PC의 LAN 연결, 지연, 화면 배율, 잠금 복구, EMR 중 포커스와 사용성을 확인한다. 완료 조건은 현장 결과, 병원 IT 승인, 사용자 확인, 운영 담당자 인수 기록이 확보되는 것이다.

### 자체 시험 체크리스트

시험자 한 명이 같은 LAN에 있는 두 Windows PC를 번갈아 조작한다. 실행과 장치 설정은 [패키지 설치 안내](./packaging/README.md)를 따른다. 기존 권한으로 진행할 수 있는 항목부터 시험하고, 막힌 항목은 결과 양식에 사유를 적은 뒤 다음 항목으로 넘어간다.

- [ ] **시험 PC와 일정** — 송신용 PC에 Sender, 수신용 PC에 Receiver를 준비하고 두 PC를 직접 조작할 수 있는 시간을 잡는다.
- [ ] **연결 확인** — Receiver를 실행한 뒤 Sender에서 연결 상태를 확인한다. 연결에 실패하면 Receiver의 실행 상태와 주소·포트를 확인한다.
- [ ] **기본 호출** — 환자 정보 없이 네 장소에서 각각 시험 호출을 보낸다. 원장실 팝업의 장소와 알림음, 간호실로 돌아오는 확인 상태를 확인하고 클릭부터 팝업 표시까지 걸린 시간을 기록한다.
- [ ] **업무 중 동작** — 화면 배율 100%·125%·150%에서 창이 잘리지 않는지, 잠금 해제 후 미확인 호출을 확인할 수 있는지, EMR 입력 중 팝업이 표시돼도 입력 포커스가 유지되는지 확인한다.
- [ ] **장애·장시간 시험** — 진료에 영향이 없는 시간이나 별도 시험 환경을 정해 LAN 분리·복구, 디스크 부족, 8시간 운영 및 시험 호출 500회(TC-20)를 검증한다.
- [ ] **시험 마무리** — 시험한 버전, 발견한 문제와 재시험 조건을 기록한다. 운영에 사용할 경우 대체 연락 방법과 백업·업데이트·롤백 절차를 확인한다.

### 두 PC 시험용 TLS 인증서 만들기

OpenSSL 3.x가 설치된 Windows PC 한 대에서 PowerShell로 한 번 실행한다. `$receiverIp`를 수신 PC의 실제 LAN IPv4 주소로 바꾼다. 예시는 서버 인증서의 유효 기간을 7일로 설정하며, 송신 PC에서도 이 IP로 접속한다.

```powershell
$receiverIp = '192.168.1.20'
$tlsDir = Join-Path $env:LOCALAPPDATA ("ClinicCall\s05\tls-" + [guid]::NewGuid())
New-Item -ItemType Directory -Path $tlsDir -ErrorAction Stop | Out-Null
$openssl = (Get-Command openssl -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source

Push-Location $tlsDir
try {
    & $openssl req -x509 -newkey rsa:2048 -noenc -sha256 -days 30 `
        -subj '/CN=Clinic Call S05 Test CA' -keyout ca.key -out ca.pem `
        -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' `
        -addext 'keyUsage=critical,keyCertSign,cRLSign'
    if ($LASTEXITCODE -ne 0) { throw 'Test CA generation failed.' }

    & $openssl req -new -newkey rsa:2048 -noenc -sha256 `
        -subj '/CN=Clinic Call S05 Receiver' -keyout receiver.key -out receiver.csr
    if ($LASTEXITCODE -ne 0) { throw 'Receiver CSR generation failed.' }

    @"
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=IP:$receiverIp
"@ | Set-Content -Encoding ascii receiver.ext -ErrorAction Stop

    & $openssl x509 -req -in receiver.csr -CA ca.pem -CAkey ca.key `
        -CAcreateserial -days 7 -sha256 -extfile receiver.ext -out receiver.pem
    if ($LASTEXITCODE -ne 0) { throw 'Receiver certificate signing failed.' }

    & $openssl verify -CAfile ca.pem -purpose sslserver -verify_ip $receiverIp receiver.pem
    if ($LASTEXITCODE -ne 0) { throw 'Receiver certificate verification failed.' }
    Write-Output $tlsDir
} finally {
    Pop-Location
}
```

`receiver.pem: OK`가 나오면 출력된 폴더에서 `receiver.pem`과 `receiver.key`를 수신 PC의 `C:\ClinicCallData`에 복사한다. 송신 PC에는 `ca.pem`만 같은 경로에 복사한다. CA 개인 키 `ca.key`는 생성한 PC에 보관하고, 시험 중 수신 PC의 IP가 바뀌면 새 IP로 인증서를 다시 생성한다. [OpenSSL 인증서 서명](https://docs.openssl.org/3.5/man1/openssl-x509/), [OpenSSL SAN 설정](https://docs.openssl.org/3.5/man5/x509v3_config/)

### 두 PC에 복사할 파일

두 PC에 `C:\ClinicCallData` 폴더를 먼저 만든다. S04 배포 폴더의 출처는 빌드 PC의 `%LOCALAPPDATA%\ClinicCall\s04\package\dist`다.

| 대상 PC | 복사할 항목 | 출처 | 대상 경로 |
|---|---|---|---|
| 송신 PC | `ClinicCall-Sender` 폴더 전체 | S04 배포 폴더 | 원하는 설치 위치 아래 `ClinicCall-Sender\` |
| 송신 PC | `ca.pem` | 시험용 인증서 생성 명령이 출력한 폴더 | `C:\ClinicCallData\ca.pem` |
| 수신 PC | `ClinicCall-Receiver` 폴더 전체 | S04 배포 폴더 | 원하는 설치 위치 아래 `ClinicCall-Receiver\` |
| 수신 PC | `receiver.pem`, `receiver.key` | 시험용 인증서 생성 명령이 출력한 폴더 | `C:\ClinicCallData\` |
| 수신 PC | `devices.json` | 아래 1단계 실행 후 송신 PC의 `C:\ClinicCallData\devices.json` | `C:\ClinicCallData\devices.json` |

`token.dpapi`는 송신 PC에서 실제 앱을 실행할 Windows 계정으로 생성해 그 PC에 둔다. `calls.db`는 수신 PC의 새 시험에서 Receiver를 실행할 때 지정된 경로에 생성된다. `ca.key`, `ca.srl`, `receiver.csr`, `receiver.ext`는 인증서를 생성한 PC에 둔다.

### 두 PC에서 실행할 PowerShell 명령

각 명령은 해당 실행 파일이 있는 폴더에서 실행한다.

**1. 송신 PC에서 장치 설정 생성**

Sender를 실제로 실행할 Windows 계정에서 첫 설정 시 한 번 실행한다. 생성된 `devices.json`을 수신 PC의 `C:\ClinicCallData`에 복사한다. `token.dpapi`는 생성한 송신 PC와 Windows 계정에서 사용한다.

```powershell
.\ClinicCall-Sender.exe configure-device generate-local nurse 'C:\ClinicCallData\token.dpapi' 'C:\ClinicCallData\devices.json'
```

**2. 수신 PC에서 Receiver 실행**

`192.168.1.20`을 수신 PC의 실제 LAN IPv4 주소로 바꾼다. 주소는 수신 PC에서 `ipconfig`로 확인할 수 있다.

```powershell
$receiverIp = '192.168.1.20'
.\ClinicCall-Receiver.exe --host $receiverIp --port 8765 --cert 'C:\ClinicCallData\receiver.pem' --key 'C:\ClinicCallData\receiver.key' --device-hashes 'C:\ClinicCallData\devices.json' --db 'C:\ClinicCallData\calls.db'
```

**3. 송신 PC에서 연결 확인 후 Sender 실행**

`192.168.1.20`을 수신기 인증서의 SAN에 등록한 실제 LAN IP로 바꾼다. DNS 이름으로 발급된 인증서를 사용하는 경우 해당 SAN과 일치하며 송신 PC에서 접속 가능한 DNS 이름을 입력한다. `TcpTestSucceeded`가 `True`인지 확인한 뒤 Sender를 실행하고 앱에서 연결 상태를 확인한다.

```powershell
$receiverAddress = '192.168.1.20'
Test-NetConnection $receiverAddress -Port 8765
.\ClinicCall-Sender.exe --url "https://${receiverAddress}:8765" --ca 'C:\ClinicCallData\ca.pem' --token-file 'C:\ClinicCallData\token.dpapi'
```

### 두 PC에서 연결이 안 될 때 확인할 순서

1. **수신 PC에서 Receiver 상태를 확인한다.** 실행 창과 콘솔을 열어 두고 수신 준비 상태를 확인한다. 시작 오류가 있으면 `--host`가 수신 PC의 현재 LAN IPv4인지, `--port`가 `8765`인지, 인증서·키·`devices.json` 경로 및 DB 폴더 쓰기 권한이 맞는지 확인한다. 콘솔에 포트 사용 중 오류가 있으면 Receiver가 이미 실행 중인지 확인한다.
2. **송신 PC에서 TCP 포트에 도달하는지 확인한다.** 위 3단계의 `Test-NetConnection $receiverAddress -Port 8765`를 실행한다. `TcpTestSucceeded`가 `False`이면 두 PC의 네트워크 연결과 수신 PC의 현재 IP를 확인한다. DNS 이름으로 실패하면 같은 명령에 수신 PC의 LAN IP를 넣어 이름 해석 문제인지 확인한다. IP로도 실패하면 Receiver의 바인딩 주소와 수신 PC 방화벽에서 송신 PC의 TCP `8765` 접근이 허용되어 있는지 확인한다.
3. **TCP가 통과하면 인증서를 확인한다.** Sender URL의 IP 또는 DNS 이름이 `receiver.pem`의 SAN과 일치하는지, Sender의 `ca.pem`이 해당 인증서에 서명한 CA의 공개 인증서인지, 인증서 유효 기간과 두 PC의 날짜·시간이 맞는지 확인한다. 시험용 IP가 바뀌었다면 위 절차로 새 인증서를 발급하고 두 PC의 파일과 Sender URL을 함께 갱신한다.
4. **장치 인증과 앱 상태를 확인한다.** Sender를 `token.dpapi`를 생성한 PC와 Windows 계정으로 실행하고, Receiver에 같은 생성 작업에서 나온 `devices.json`이 배치됐는지 확인한다. 파일을 교체했다면 Receiver를 다시 실행한 뒤 Sender 연결 상태를 확인한다. TCP가 통과해도 계속 연결되지 않으면 두 앱의 콘솔에서 TLS, 장치 인증, 저장소 오류 중 어느 단계에서 실패했는지 확인한다.
5. **연결을 확인하고 결과를 기록한다.** 두 앱이 준비되면 시험 호출 한 건과 확인 회신을 확인한다. 해결되지 않으면 마지막으로 통과한 단계, 오류 문구, 발생 시각을 아래 양식에 기록한다. 진료 중 호출은 구두나 전화로 전달한다.

### 자체 시험 결과 기록 양식

시험 회차마다 이 양식을 복사해 사용한다. 결과는 `통과 / 실패 / 미실행 / 해당 없음` 중 하나로 적고, 미실행 또는 해당 없음의 사유를 남긴다. 시험 호출과 증빙에는 환자 정보나 장치 토큰을 넣지 않는다.

- 시험 일시·장소, 시험자 —
- Sender(간호실) PC 식별자·Windows 버전·앱 버전 —
- Receiver(원장실) PC 식별자·Windows 버전·앱 버전 —
- 호출 지연 목표 및 측정 방법(클릭부터 팝업 표시까지) —
- 로그·화면 캡처 등 증빙 보관 위치 —

| 시험 항목 | 결과 | 측정값·관찰 내용 또는 사유 |
|---|---|---|
| LAN 연결, Sender 인증 및 TLS 연결 | | |
| 네 장소별 호출과 확인 회신 | | 장소별 팝업 표시, 확인 회신, 클릭부터 팝업까지의 지연(ms) |
| 실제 알림음과 음소거 | | |
| 화면 배율 100%·125%·150% | | 배율별 버튼·팝업 잘림 여부 |
| 잠금 해제 후 미확인 호출 확인 | | |
| EMR 입력 중 수신 팝업 | | 입력 포커스 유지 여부 |
| LAN 분리·복구 | | 분리 중 상태, 재연결 후 호출 결과 |
| 디스크 부족 | | 수신 불가 안내, 미확인 상태 및 기록 보존 |
| 8시간 운영 및 시험 호출 500회(TC-20) | | 시작·종료 시각, 시도·저장·확인 건수, 중복·누락·비정상 종료 건수, 호출 지연 |

- 실패·미실행 항목의 후속 조치 — 항목, 사유, 재시험 조건 및 결과
- 사용 중 불편하거나 개선이 필요한 점 —
- 운영 참고 사항 — 대체 연락 방법, 백업·업데이트·롤백 절차 보관 위치
