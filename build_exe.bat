@echo off
cd /d "%~dp0"
if not exist .venv (
    python -m venv .venv
    call .venv\Scripts\activate.bat
    pip install -r requirements.txt
) else (
    call .venv\Scripts\activate.bat
)
pip install pyinstaller
pyinstaller --noconsole --onefile --name ScreenStudio ^
  --icon assets\logo.ico --add-data "assets;assets" ^
  --collect-all soundcard --collect-all imageio_ffmpeg ^
  screen_studio.py
echo.
echo Done: dist\ScreenStudio.exe
pause
