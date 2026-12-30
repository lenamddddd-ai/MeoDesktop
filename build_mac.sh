#!/usr/bin/env bash
set -euo pipefail

pyinstaller --noconfirm --windowed \
  --name "ConMeoAssist" \
  --add-data "assets:assets" \
  --add-data "modules:modules" \
  --hidden-import "google.genai" \
  --hidden-import "google.genai.types" \
  --hidden-import "PIL._tkinter_finder" \
  --hidden-import "PIL.ImageTk" \
  --hidden-import "pyperclip" \
  --hidden-import "speech_recognition" \
  --hidden-import "sounddevice" \
  --hidden-import "numpy" \
  --hidden-import "pyautogui" \
  --hidden-import "psutil" \
  --hidden-import "pynput" \
  --collect-data "google.genai" \
  --collect-data "speech_recognition" \
  code.py
