#!/bin/bash
# Recording machine setup (Ubuntu 24.04): virtual desktop tools, fonts, Chromium and a Python environment under ~/nd.
set -eu
export DEBIAN_FRONTEND=noninteractive
sudo apt-get update -q
sudo apt-get install -yq xvfb openbox xdotool wmctrl x11-utils x11-xserver-utils fonts-noto-cjk fonts-dejavu fonts-liberation python3-venv python3-dev libgl1 > /dev/null
mkdir -p ~/nd
python3 -m venv ~/nd/venv
~/nd/venv/bin/pip install -q --upgrade pip
~/nd/venv/bin/pip install -q numpy pillow mss aiohttp pypinyin playwright
~/nd/venv/bin/playwright install --with-deps chromium > /dev/null
echo SETUP_DONE
