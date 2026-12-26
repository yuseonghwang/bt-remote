# 📱 블루리모트 (BT Remote)

인터넷·회원가입·광고 없이 **블루투스만으로 스마트폰에서 PC를 조종**하는 무료 프로그램입니다.

- **PC 서버** (`pc-server/`): Windows용 Python 3 + tkinter 상태 창. PyInstaller로 단일 EXE(`BT-Remote-Server.exe`)로 만들 수 있습니다.
- **폰 앱** (`android-app/`): Android(Kotlin + Jetpack Compose) 앱. 앱 이름은 **블루리모트**입니다.
- **자동 빌드** (`.github/workflows/build.yml`): `main` 브랜치에 푸시하면 GitHub Actions가
  - `ubuntu-latest`에서 Android 디버그 APK(`app-debug.apk`)
  - `windows-latest`에서 PyInstaller EXE(`BT-Remote-Server.exe`)
  를 각각 만들어 artifact로 올려 줍니다. PC에 안드로이드 스튜디오 같은 무거운 프로그램을 설치하지 않아도 됩니다.

---

## 솔직하게 먼저 알려 드릴 것 (설계 이유와 한계)

- **실시간 영상 미러링은 넣지 않았습니다.** 블루투스(RFCOMM) 대역폭은 영상 스트리밍에 충분하지 않아서, "지금 PC에 무슨 창이 떠 있나?" 확인용 **스냅샷**을 원할 때 가져오는 방식(최대 1초에 1장, 저화질 JPEG, 가로 폭·품질 조절, 확대/축소)으로 간편하게 설계했습니다. 마우스·키보드·볼륨·전원은 바로바로 반응합니다.
- **인터넷이 필요 없습니다.** 폰 앱에는 INTERNET 권한 자체가 없고, PC 서버도 블루투스 RFCOMM 소켓만 엽니다. 외부 서버로 아무것도 보내지 않습니다.
- **Windows 10/11 + Bluetooth Classic(RFCOMM)** 이 필요합니다.
- PC 쪽은 Python이 RFCOMM 채널을 직접 열기 때문에 SDP 서비스 등록이 없습니다. 그래서 폰 앱은 ① 채널 직접 연결(기본 채널 3) → ② SDP 조회 순서로 시도합니다. 기기·ROM에 따라 블루투스 연결 방식이 달라 연결이 안 될 수 있고, 그때는 **PC 설정 창의 RFCOMM 채널과 앱 '기기 선택' 창의 채널**을 같은 값(1~30)으로 맞춰 보세요.
- APK는 **디버그 서명**입니다. 스토어 배포 없이 파일로 나눠 쓰는 용도이며, 업데이트할 때는 기존 앱 위에 덮어 설치됩니다(서명이 같아 데이터 유지).

---

## 주요 기능

| 탭 | 기능 |
|---|---|
| 연결 바 (항상 상단) | 블루투스 기기 선택·주변 검색·페어링 요청, 연결/연결 끊기, 재연결, 연결 상태 표시, PIN·채널 입력 |
| ✋ 터치패드 | 한 손가락 끌기 = 마우스 이동, 탭 = 왼쪽 클릭, 두 번 탭 = 더블클릭, 길게 누르기 = 오른쪽 클릭, 오른쪽 세로 스크롤 바(끌기 + ▲/▼ 버튼), 하단 큰 클릭 버튼 3개 |
| ⌨ 키보드 | 글자 입력 후 전송(한글은 클립보드 붙여넣기로 PC에 입력), Enter/Backspace/Delete/Tab/Esc/방향키/PgUp·PgDn/PrtSc/F5, Ctrl+C·V·X·Z·A·S·W, Alt+Tab, Alt+F4, Win+D·E, Ctrl+Shift+Esc |
| 🔊 미디어·전원 | 볼륨 －/음소거/＋, 이전/재생·일시정지/다음, 절전·다시 시작·종료(확인 창 필수) |
| 🖥 화면 | "스냅샷 새로고침" 버튼, "1초 자동" 저속 새로고침 토글, 화질 3단계(절약/보통/선명), ± 확대/축소(100~400%)와 확대 후 끌어 이동 |

PC 서버(tkinter) 창:

- 연결 대기/인증 중/연결됨 상태와 상세 메시지, 연결 로그
- 알 수 없는 기기 연결 시 **연결 허용 확인** 창([허용]을 누르면 '허용된 기기'에 저장)
- 허용된 기기 목록과 선택 삭제
- 설정: 페어링 PIN(4~8자리, 비우면 미사용), RFCOMM 채널, 스냅샷 가로 폭, JPEG 품질 → `%APPDATA%\BTRemote\config.json`에 저장
- 서버 시작/중지 버튼, 로그 지우기, (pystray가 있으면) 트레이로 숨기기

---

## 폴더 구조

```
bt-remote/
├── README.md
├── .gitignore
├── .github/workflows/build.yml        # Android APK + Windows EXE 자동 빌드
├── pc-server/                         # Windows PC 서버 (Python 3)
│   ├── main.py                        # 실행 진입점 (PyInstaller entry)
│   ├── btremote/
│   │   ├── protocol.py                # 프레임(헤더+JSON/이미지) 인코딩·파서
│   │   ├── config.py                  # 설정 JSON(채널·PIN·허용 기기·화면 기본값)
│   │   ├── auth.py                    # 허용 기기 / PIN / 승인 콜백 인증
│   │   ├── power.py                   # 전원 명령 2단계 확인(PowerGuard, 일회용 nonce)
│   │   ├── actions.py                 # 명령 검증·디스패치, 키 화이트리스트
│   │   ├── input_backend.py           # 입력 백엔드 인터페이스
│   │   ├── windows_input.py           # SendInput 마우스·키보드(+한글 클립보드)
│   │   ├── system_control.py          # 볼륨·미디어 키, 종료/재시작/절전
│   │   ├── screen.py                  # mss 캡처 + Pillow JPEG 압축·리사이즈
│   │   ├── server.py                  # RFCOMM 서버(accept 루프, Session 스레드)
│   │   ├── gui.py                     # tkinter 상태 창
│   │   ├── tray.py                    # 선택적 트레이 아이콘(pystray)
│   │   └── app.py                     # CLI 인자, GUI/헤드리스 실행
│   ├── tests/                         # Linux에서도 도는 unittest (178개)
│   ├── assets/bt_remote.ico
│   ├── requirements.txt
│   ├── bt_remote_server.spec          # PyInstaller (one-file, windowed)
│   └── build_exe.bat                  # 더블클릭: 설치→테스트→EXE 빌드
├── android-app/                       # Android 앱 (Kotlin + Compose)
│   ├── settings.gradle.kts, build.gradle.kts, gradle.properties
│   ├── gradlew, gradlew.bat, gradle/wrapper/     (Gradle 8.11.1 Wrapper)
│   └── app/
│       ├── build.gradle.kts
│       └── src/
│           ├── main/AndroidManifest.xml
│           ├── main/java/com/btremote/app/
│           │   ├── MainActivity.kt
│           │   ├── Protocol.kt        (프레임·명령 빌더, 서버와 동일 규칙)
│           │   ├── KeyCodes.kt        (서버 키 화이트리스트와 동일한 이름표)
│           │   ├── BtConnectionManager.kt (연결·인증·송수신·검색·페어링)
│           │   └── ui/ (Theme, BtRemoteApp, TouchpadScreen, KeyboardScreen, MediaPowerScreen, ScreenViewScreen)
│           ├── main/res/...           (문자열·테마·아이콘, mipmap-anydpi-v26 어댑티브 아이콘)
│           └── test/java/com/btremote/app/ProtocolTest.kt (JVM 단위 테스트)
└── promo/                             # 티스토리·네이버 블로그 초안
    ├── 티스토리_글_초안.md
    └── 네이버_블로그_글_초안.md
```

---

## PC 서버 사용법 (Windows)

### 방법 A — GitHub Actions에서 만든 EXE 받기 (권장)
1. GitHub 저장소 → **Actions** 탭 → 가장 최근 성공한 **Build BT Remote (Android APK + Windows EXE)** 실행 선택
2. 페이지 아래 **Artifacts** → `BT-Remote-Server-EXE` 다운로드 → 압축 풀기 → `BT-Remote-Server.exe`
3. exe 더블클릭. 서명 없는 무료 프로그램이라 "Windows의 PC 보호" 창이 한 번 뜰 수 있습니다 → **추가 정보 → 실행**
4. 창에 "연결 대기 중 · RFCOMM 채널 3"이 보이면 준비 완료

### 방법 B — 직접 빌드하기
- `pc-server` 폴더에서 `build_exe.bat` 더블클릭(Python 3 설치 필요): 패키지 설치 → 테스트 → EXE 빌드까지 자동
- 결과: `pc-server\dist\BT-Remote-Server.exe`
- 개발 중에는 `python main.py` 로 바로 실행, GUI 없이 쓰려면 `python main.py --headless` (허용 기기/PIN만 사용)

### PC와 폰 페어링
1. **Windows 설정 → Bluetooth 및 장치 → 장치 추가 → Bluetooth** → 폰 선택 → 양쪽에 표시되는 6자리 PIN 확인 → 페어링
2. PC에서 `BT-Remote-Server.exe` 실행 ("연결 대기 중")
3. 폰 앱 → **[기기 선택]** → 목록에서 PC 선택 → 자동으로 연결·인증
4. 처음 보는 기기면 PC 서버 창에 **연결 허용 확인** 창이 뜹니다 → **[허용]** → 이 기기가 '허용된 기기'에 저장되어 다음부터는 묻지 않고 붙습니다
5. (선택) PC 창 설정에서 **페어링 PIN**(4~8자리)을 정하면, 새 기기에서 PIN을 입력해야만 연결됩니다(PIN을 정하면 승인 창 대신 PIN 확인만 함)

> 연결이 안 된다면: PC와 폰의 블루투스가 켜져 있는지, 이미 페어링돼 있는지 확인하고, 앱 '기기 선택' 창의 **채널**을 PC 창의 **RFCOMM 채널**과 같게 맞춰 보세요.

---

## Android 앱 설치

1. GitHub 저장소 → **Actions** 탭 → 최근 성공한 실행 → **Artifacts** → `BT-Remote-Android-APK` 다운로드 → 압축 풀면 `app-debug.apk`
2. 폰으로 apk 파일 열기 → "출처를 알 수 없는 앱 설치" 허용 한 번 → 설치 → 앱 이름 **블루리모트**
3. 첫 실행 때 나오는 **근처 기기(블루투스) 권한**을 허용
4. Android Studio가 있다면 직접 빌드도 가능: `cd android-app` → `gradle assembleDebug` (또는 Android Studio에서 열고 Run)

---

## 사용 팁

- **터치패드**: 한 손가락으로 끌면 커서가 따라 움직이고, 가볍게 탭하면 왼쪽 클릭입니다. 오른쪽은 세로 스크롤 바를 끌거나 ▲/▼ 버튼, 또는 터치패드를 길게 누르세요.
- **한글 입력**: 키보드 탭 입력창에 한글을 쓰고 [전송] → PC 클립보드는 그대로 유지하고 붙여넣기(Ctrl+V)로 입력합니다. 짧은 영문·숫자는 키 입력 방식이라 더 빠릅니다.
- **전원 버튼**: 누르면 앱 확인 창 → 확인 → PC 서버가 일회용 번호(nonce)를 발급 → 앱이 `confirm=true`로 다시 확인 → 그때만 실행. 확인을 두 번 거쳐야 PC가 꺼집니다.
- **화면 스냅샷**: [스냅샷 새로고침] 한 번 = 1장. "1초 자동"을 켜면 초당 1장씩 저속으로 갱신합니다. 화질은 절약/보통/선명 3단계, ± 버튼으로 100~400% 확대 후 화면을 끌어 이동할 수 있습니다.

---

## 보안 정책

- **외부 통신 없음**: 앱에 INTERNET 권한이 없습니다. PC 서버는 Bluetooth RFCOMM 소켓만 엽니다. 광고 SDK·분석 도구·로그인 없음
- **인증**: 허용된 기기 목록(로컬 JSON) → 또는 설정한 PIN(상수 시간 비교) → 또는 PC 화면 승인 창
- **인증 전 차단**: HELLO 전에는 모든 명령을 거부하고, 잘못된 요청이 3회 반복되면 연결을 닫습니다
- **전원 2단계 확인**: `POWER_REQ` → 일회용 nonce(기본 30초 만료, 1회용, 그 세션에만 유효) → `POWER {confirm: true, nonce}`
- **세션 종료 시 권한 해제**: 연결이 끊기면 세션 상태(대기 중인 nonce 포함)가 모두 폐기됩니다
- 설정 파일: `%APPDATA%\BTRemote\config.json` (로컬에만 저장)

---

## 통신 프로토콜 요약

모든 프레임은 같은 헤더를 씁니다(빅엔디언).

```
+------+------+------+-----------------+------------------+
| 'B'  | 'R'  | type | length (4B BE)  | payload (length) |
+------+------+------+-----------------+------------------+
type 'J' (0x4A): UTF-8 JSON 메시지 (명령·응답)
type 'I' (0x49):  meta 길이(4B) + meta JSON + JPEG 바이트
```

| 방향 | `t` | 필드 | 설명 |
|---|---|---|---|
| 폰→PC | `HELLO` | `v`, `device`, `pin` | 연결 직후 1회. 인증 결과 `AUTH_OK` / `AUTH_PENDING` / `AUTH_DENIED` |
| 폰→PC | `MOUSE_MOVE` | `dx`, `dy` (±1000) | 상대 이동 |
| 폰→PC | `MOUSE_CLICK` / `MOUSE_DOUBLE` | `button`: left/right/middle | 클릭 / 더블클릭 |
| 폰→PC | `MOUSE_SCROLL` | `amount` (±20, +위) | 휠 스크롤 |
| 폰→PC | `TEXT` | `text` (≤2000자) | 글자 입력(한글은 클립보드+Ctrl+V) |
| 폰→PC | `KEY` | `keys`: `["CTRL","C"]` 등 1~4개 | 키 조합 (허용 목록만) |
| 폰→PC | `VOLUME` | `up` / `down` / `mute` | 시스템 볼륨 |
| 폰→PC | `MEDIA` | `play_pause` / `next` / `prev` / `stop` | 미디어 키 |
| 폰→PC | `POWER_REQ` | `shutdown` / `restart` / `sleep` | → `POWER_CHALLENGE {nonce, expires_in}` |
| 폰→PC | `POWER` | `action`, `confirm: true`, `nonce` | 확인 통과 시에만 실행 → `RESULT` |
| 폰→PC | `SCREEN` | `seq`, `width`(160~4096), `quality`(5~100) | → `I` 프레임(meta `t: SCREEN`) |
| 폰→PC | `PING` / `BYE` | – | `PONG` / 세션 종료 |
| PC→폰 | `ERROR` | `code`, `message` | 검증·실행 오류 |

---

## 개발·테스트

```bash
# PC 서버 테스트 (Windows·Linux 모두 통과)
cd pc-server
python -m unittest discover -s tests -v
```

- OS/블루투스 호출은 주입(mock)하고 **프로토콜 프레이밍·부분 수신·크기 제한, 인증(허용 기기/PIN/승인), 전원 확인 가드(nonce·만료·재사용·confirm 플래그), 이미지 압축·리사이즈·용량 초과 대비, 세션·accept 루프(실제 socketpair), Windows 입력 구조체(가짜 user32/kernel32), Kotlin 소스와의 상수 일치**를 실제로 검증합니다.

```bash
# Android 단위 테스트 + APK 빌드 (JDK 17, Android SDK 필요)
cd android-app
./gradlew testDebugUnitTest assembleDebug      # Windows는 gradlew.bat testDebugUnitTest assembleDebug
```

- 표준 Gradle Wrapper(`gradlew`, `gradle/wrapper/gradle-wrapper.jar`, Gradle 8.11.1)가 들어 있어 별도 Gradle 설치 없이 빌드됩니다. CI에서는 `gradle/actions/setup-gradle@v4`로 캐시를 켜고 같은 `./gradlew` 명령을 실행합니다.
- `pc-server/tests/test_kotlin_sync.py`가 Kotlin 쪽 상수(프레임·명령 이름·키 목록·동작 이름·한도)가 Python 서버와 같은지 검사합니다.

---

## 라이선스

자유롭게 사용·수정·배포할 수 있습니다. 광고·유료 결제·회원가입·개인정보 수집이 없습니다.
