# Screen Studio

<img src="assets/logo.png" width="96" align="right">

Smart Windows screen recorder built with **Python + PyQt5**.
Made by **Prabhath Kelum — Pixel Forge Studio** (https://pixelforgestudioprabhath.netlify.app)

## Features
- Social media templates (TikTok/Reels 9:16, Instagram 4:5 & 1:1, Pinterest 2:3, YouTube 16:9, HD 16:9) – records only the cropped area
- Auto mouse follow (smooth), zoom, mouse alignment (center / left / right / top / bottom / manual) and fixed manual area
- 10 click effects (Ripple, Pulse, Double Ring, Focus In, Starburst, Crosshair, Sparkles, Glow, Square Wave, Bullseye) + colors/size
- Cursor highlight, spotlight, numbered click-path trail
- Blur: pick areas manually, auto-blur password / username / account fields (UI Automation), optional OCR blur for emails, card & account numbers
- Audio: microphone + device (system) audio, device selection, manual volumes, auto balance (device audio ducks while you speak)
- Resolution, FPS and quality (H.264 via bundled ffmpeg)
- Screenshot of a selected area on a gradient / solid / pattern / custom-image background (padding, rounded corners, shadow, live preview)
- Export a .txt with paths, devices, files saved and the click-path log
- Loading screen, About tab with developer details

## Run
```
run.bat
```
(or manually)
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python screen_studio.py
```
Hotkeys: **F9** start/stop recording, **F10** screenshot.

## Update checker
The app checks `UPDATE_URL` (top of `screen_studio.py`) on startup and from **About -> Check for updates**.
If a newer version exists it shows the notes and a **Download** button.

Two ways to publish an update:
1. Host `update_server/version.json` at `https://pixelforgestudioprabhath.netlify.app/screen-studio/version.json`
   (put it in your Netlify site folder under `screen-studio/`) and edit `version`, `download_url`, `notes` for every release.
2. Or set `UPDATE_URL` to your GitHub releases API URL
   (`https://api.github.com/repos/<user>/<repo>/releases/latest`) and publish releases with tags like `v1.2.0`.

When you ship a new build, also raise `APP_VERSION` in `screen_studio.py`.

## Build .exe
```
build_exe.bat
```
Output: `dist\ScreenStudio.exe`

## Notes
- Windows 10/11, primary monitor only.
- Device audio uses WASAPI loopback, so it records what plays on the selected output device. Use headphones while recording the mic.
- Auto-blur is best-effort: for banking / password screens also add a manual blur area.
- OCR blur needs Tesseract-OCR installed + `pip install pytesseract`.
- While recording or taking a screenshot the app window hides itself to the system tray (so it never appears in the video and never goes black). Stop with **F9** or the tray icon; screenshots with **F10**. You can turn this off with "Hide window while recording / screenshots" in the Record tab.

## Project layout
```
ScreenStudio/
  screen_studio.py     main application
  assets/logo.png      logo (window, splash, About)
  assets/logo.ico      exe / taskbar icon
  requirements.txt
  run.bat  build_exe.bat
  update_server/version.json   sample file for the update checker
```
