@echo off
REM Builds Dure.exe on this Windows laptop. Double-click this file.
REM Result: the folder dist\Dure (run dist\Dure\Dure.exe) and Dure-windows.zip to copy elsewhere.
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Install Python 3.12 from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" on the first screen, then run this file again.
  pause & exit /b 1
)
py -3.12 -c "import sys" >nul 2>nul
if errorlevel 1 (
  echo Python 3.12 is needed for the build. Install the latest Python 3.12.x from https://www.python.org/downloads/windows/
  pause & exit /b 1
)
echo [1/6] Preparing a clean build environment...
if exist .venv-build rmdir /s /q .venv-build
py -3.12 -m venv .venv-build || (echo Could not create the build environment. & pause & exit /b 1)
set PY=.venv-build\Scripts\python.exe
%PY% -m pip install --disable-pip-version-check -q --upgrade pip
echo [2/6] Installing Dure and the build tools (needs internet, a few minutes)...
%PY% -m pip install --disable-pip-version-check -q -r requirements-core.txt pyinstaller==6.16.0 pytest==9.1.1 httpx==0.28.1 || (echo Installing packages failed. Check the internet connection. & pause & exit /b 1)
echo [3/6] Installing the optional parts: local AI and the app window...
%PY% -m pip install --disable-pip-version-check -q "llama_cpp_python @ https://github.com/abetlen/llama-cpp-python/releases/download/v0.3.19/llama_cpp_python-0.3.19-cp312-cp312-win_amd64.whl#sha256=1843b30d90e35296dbd9bd0b2b753b42f0fafa6aec6d2b1c0fff352f801bc89b"
if errorlevel 1 (echo   Local AI could not be installed: Dure will read SMS with rules only.) else (echo   Local AI installed.)
%PY% -m pip install --disable-pip-version-check -q pywebview==5.4 pythonnet==3.0.5 clr_loader==0.2.10 cffi==2.1.1 pycparser==3.12 proxy_tools==0.1.0 bottle==0.13.4 typing_extensions==4.16.0 || (echo The app window could not be installed. Check the internet connection. & pause & exit /b 1)
echo   App window installed.
echo [4/6] Running the tests (about 2 minutes)...
%PY% -m pytest -q -p no:cacheprovider || (echo Tests failed: the build was stopped. Send the messages above to Claude. & pause & exit /b 1)
echo [5/6] Downloading and checking adb (the tool that talks to the Android phones)...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0packaging\get-adb.ps1"
if errorlevel 1 (echo adb download failed or did not match its fingerprint. & pause & exit /b 1)
echo [6/6] Building Dure.exe...
%PY% -m pip uninstall -y -q diskcache >nul 2>nul
set PYTHONPATH=%~dp0;%~dp0packaging\stubs
pushd packaging
..\%PY% -m PyInstaller --noconfirm --log-level WARN --distpath ..\dist --workpath ..\build\pyi dure.spec
set RC=%errorlevel%
popd
if not "%RC%"=="0" (echo Building the exe failed. Send the messages above to Claude. & pause & exit /b 1)
copy /y packaging\Dure-demo.bat dist\Dure\ >nul
copy /y packaging\Pair-sell-phone.bat dist\Dure\ >nul
copy /y packaging\Pair-buy-phone.bat dist\Dure\ >nul
powershell -NoProfile -Command "Compress-Archive -Path dist\Dure -DestinationPath Dure-windows.zip -Force"
echo.
echo Done.
echo   Run:   dist\Dure\Dure.exe          (live market)
echo          dist\Dure\Dure-demo.bat     (simulated market)
echo   Copy:  Dure-windows.zip  (unzip on another Windows laptop and run Dure\Dure.exe)
explorer dist\Dure
pause
