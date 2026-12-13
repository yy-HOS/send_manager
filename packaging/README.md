# Clinic Call Windows 패키지

## 빌드

Windows x64 빌드 환경에서 WAL 수정이 적용된 SQLite를 포함하는 Python을 사용한다. S04 빌드에 사용한 조합은 Python 3.13.18, SQLite 3.55.0이다. 아래에서 `$buildPython`은 해당 Python으로 만든 가상환경의 실행 파일 경로다.

```powershell
& $buildPython -m pip install -r packaging/requirements.txt
& $buildPython -B packaging/build.py --output "$env:LOCALAPPDATA\ClinicCall\s04\package"
```

`dist` 아래 `ClinicCall-Sender`, `ClinicCall-Receiver` 폴더를 각각 통째로 복사한다. 각 폴더에 앱 실행 파일, 내장 Python 및 Qt 플랫폼 플러그인이 들어 있다. 앱은 GUI와 실행 진단용 콘솔을 함께 사용한다. 운영 설정, 인증서·개인 키 및 DB는 배포 폴더와 분리한 로컬 경로에 둔다.

## 설치 및 첫 실행

1. 병원 IT와 Windows 버전, 설치 권한, Receiver 주소 및 포트, 접속을 허용할 간호 PC를 확인한다. Receiver에는 서버 주소가 인증서 SAN과 일치하는 인증서와 개인 키를 준비하고, Sender에는 신뢰할 CA 파일을 배치한다.
2. 승인된 간호 PC의 Windows 사용자로 로그인한 뒤 아래 명령으로 장치 설정을 만든다. `token.dpapi`는 해당 PC와 사용자 계정에서 사용한다. Receiver에 복사할 파일은 `devices.json`이다. 예시 명령의 현재 위치는 각 실행 파일이 있는 폴더이며, 구성 파일의 상위 폴더는 미리 만든다.

   ```powershell
   .\ClinicCall-Sender.exe configure-device generate-local nurse 'C:\ClinicCallData\token.dpapi' 'C:\ClinicCallData\devices.json'
   ```

3. Receiver PC에 해시 파일을 배치하고 승인된 내부 인터페이스 주소에 바인딩한다. Windows 방화벽에서는 승인된 간호 PC IP 또는 네트워크에서만 해당 TCP 포트에 접속하도록 허용한다. 아래의 `$receiverIp`와 `$receiverDns`는 승인된 주소와 인증서 SAN에 맞춰 설정한다.

   ```powershell
   .\ClinicCall-Receiver.exe --host $receiverIp --port 8765 --cert 'C:\ClinicCallData\receiver.pem' --key 'C:\ClinicCallData\receiver.key' --device-hashes 'C:\ClinicCallData\devices.json' --db 'C:\ClinicCallData\calls.db'
   ```

4. 간호 PC에서 포트 연결을 확인하고 Sender를 실행한다.

   ```powershell
   Test-NetConnection $receiverDns -Port 8765
   .\ClinicCall-Sender.exe --url "https://${receiverDns}:8765" --ca 'C:\ClinicCallData\ca.pem' --token-file 'C:\ClinicCallData\token.dpapi'
   ```

5. Receiver 준비와 Sender 연결 상태를 확인한다. 네 장소별 호출과 원장 확인 회신, 취소, 새 호출의 알림음과 음소거를 시험한다. 운영 PC에서는 실제 LAN과 호출 지연, 화면 배율 100/125/150%, 잠금 해제 후 복구, EMR 입력 중 팝업의 포커스도 기록한다. 앱 장애 시 구두나 전화로 직접 연락한다. 설치 버전과 운영 담당자는 병원 인수 기록에 남긴다.

## Python 미설치 PC 검증

Windows 테스트 PC에서 설치된 앱 목록과 실행 환경을 확인하고 OS 버전 및 아키텍처를 기록한다. 두 패키지를 복사한 뒤, 테스트 전용 인증서와 장치 해시를 사용해 두 앱을 실행한다. 같은 PC에서 검증할 때는 Receiver에 `--host 127.0.0.1`을 지정하고 Sender에는 인증서 SAN과 일치하는 루프백 주소를 사용한다. 두 UI가 열리고 Sender가 연결되면 실제 버튼으로 호출 및 확인을 진행한 뒤 역할별 실행 결과를 기록한다.

## 업데이트 및 롤백

두 앱을 종료하고 승인된 로컬 위치에 DB 및 설정을 일관되게 백업한다. 새 버전의 두 폴더를 배치한 뒤 연결, 호출, 확인을 검사한다. 실패하면 이전 실행 파일과 호환되는 DB·설정 백업으로 복원한다. 최신 호출 기록이 손실될 수 있으므로 롤백 전에 운영 중 호출을 확인하고 직원에게 알린다. 제거할 때는 해당 방화벽 예외와 승인으로 등록한 자동 시작 설정을 정리하고 기록 보존은 병원 정책을 따른다.
