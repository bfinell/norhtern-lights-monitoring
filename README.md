# Disclamer trying out Claude Opus 4.6, so this is mostly vibe coded

# AuroraGuard D455 — Northern Lights Monitor

Automated aurora borealis detection for Pietarsaari, Finland using an Intel RealSense D455 camera on an NVIDIA Jetson. When northern lights are detected, a photo is sent straight to your phone via Telegram.

## Features

- **Digital long-exposure** — stacks 60–100 frames to simulate long exposure on the D455's short hardware exposure
- **HSV green-pixel detection** — identifies aurora by analysing green channel intensity
- **Smart scheduling** — only activates the camera when:
  - It's dark enough (sun depression ≥ 12° via `astral` library)
  - Geomagnetic activity is high enough (Kp-index ≥ 3 from NOAA SWPC)
- **Telegram alerts** — sends the captured image with intensity stats
- **Power-conscious** — camera stays off during daytime and quiet geomagnetic periods

## Hardware

- NVIDIA Jetson (Ubuntu / JetPack)
- Intel RealSense D455 (USB)

## Setup

1. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
   > `pyrealsense2` on Jetson may require building from source with the librealsense SDK.

2. **Configure Telegram:**
   Edit `config.json` and replace `YOUR_BOT_TOKEN` and `YOUR_CHAT_ID` with your real Telegram bot credentials.

3. **Adjust settings (optional):**
   All parameters are in `config.json` — location, camera exposure/gain, detection thresholds, Kp threshold, and check interval.

## Usage

```bash
python3 aurora_guard.py
```

The script runs in a continuous loop:
1. Checks if the sun is below the horizon (dark enough)
2. Fetches the current Kp-index from NOAA
3. If conditions are met, powers on the D455 and captures a stacked image
4. Analyses the image for aurora-green pixels
5. If green coverage exceeds the threshold (default 3%), sends a Telegram alert
6. Sleeps for 5 minutes (configurable) and repeats

## Configuration (`config.json`)

| Section | Key | Default | Description |
|---|---|---|---|
| `telegram` | `bot_token` | — | Your Telegram Bot API token |
| `telegram` | `chat_id` | — | Your Telegram chat/user ID |
| `location` | `latitude` / `longitude` | Pietarsaari | Observation coordinates |
| `camera` | `exposure` | 33000 | D455 RGB sensor exposure |
| `camera` | `gain` | 128 | D455 RGB sensor gain |
| `camera` | `stack_frames` | 80 | Number of frames to average |
| `detection` | `green_threshold_percent` | 3.0 | Minimum % green pixels to trigger alert |
| `scheduling` | `min_kp_index` | 3 | Minimum Kp-index to activate camera |
| `scheduling` | `min_sun_depression_deg` | 12 | Sun must be this many degrees below horizon |
| `scheduling` | `check_interval_minutes` | 5 | Minutes between checks |
