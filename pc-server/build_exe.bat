@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo [오류] Python 3가 설치되어 있지 않습니다. python.org 에서 Python 3를 먼저 설치해 주세요.
  pause
  exit /b 1
)

echo [1/3] 필요한 패키지를 설치합니다...
python -m pip install -r requirements.txt pyinstaller
if errorlevel 1 (
  echo [오류] 패키지 설치에 실패했습니다. 인터넷 연결을 확인해 주세요.
  pause
  exit /b 1
)

echo [2/3] 테스트를 실행합니다...
python -m unittest discover -s tests
if errorlevel 1 (
  echo [오류] 테스트가 실패했습니다. 빌드를 중단합니다.
  pause
  exit /b 1
)

echo [3/3] EXE 파일을 만듭니다...
python -m PyInstaller --noconfirm --clean bt_remote_server.spec
if errorlevel 1 (
  echo [오류] EXE 빌드에 실패했습니다.
  pause
  exit /b 1
)

echo.
echo 완성: %~dp0dist\BT-Remote-Server.exe
echo 이 파일 하나만 있으면 다른 PC에서도 실행됩니다.
pause
