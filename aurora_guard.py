#!/usr/bin/env python3
"""
AuroraGuard D455 — Automated Northern Lights Monitor
=====================================================
Captures long-exposure images via Intel RealSense D455 on an NVIDIA Jetson,
detects aurora borealis by green-pixel analysis, and sends Telegram alerts.

Smart scheduling:
  - Skips daytime (sun must be below configurable depression angle)
  - Checks real-time Kp-index from NOAA before powering the camera
"""

import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
import requests

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("AuroraGuard")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
CONFIG_PATH = Path(__file__).parent / "config.json"


def load_config() -> dict:
    """Load configuration from config.json next to this script."""
    with open(CONFIG_PATH, "r") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# Darkness check  (astral)
# ---------------------------------------------------------------------------
def is_dark_enough(cfg: dict) -> bool:
    """Return True when the sun is far enough below the horizon.

    Uses the *astral* library to compute current solar elevation at the
    configured location.  When the sun depression exceeds the configured
    threshold (default 12°, i.e. nautical twilight) we consider it dark
    enough for aurora observation.
    """
    try:
        from astral import LocationInfo
        from astral.sun import elevation

        loc_cfg = cfg["location"]
        sched = cfg["scheduling"]
        min_depression = sched.get("min_sun_depression_deg", 12)

        location = LocationInfo(
            name=loc_cfg["name"],
            region="Finland",
            timezone="Europe/Helsinki",
            latitude=loc_cfg["latitude"],
            longitude=loc_cfg["longitude"],
        )

        now = datetime.now(timezone.utc)
        sun_elevation = elevation(location.observer, now)

        # Sun elevation is negative when below horizon.
        # Depression = -elevation.  We want depression >= threshold.
        is_dark = sun_elevation <= -min_depression
        log.info(
            "Sun elevation: %.1f° | Required depression: ≥%.0f° | Dark enough: %s",
            sun_elevation,
            min_depression,
            is_dark,
        )
        return is_dark

    except Exception as e:
        log.warning("Could not compute sun position (%s). Assuming dark.", e)
        return True  # fail-open: run the camera if we can't determine


# ---------------------------------------------------------------------------
# Kp-index check  (NOAA SWPC)
# ---------------------------------------------------------------------------
NOAA_KP_URL = "https://services.swpc.noaa.gov/products/noaa-planetary-k-index-forecast.json"


def get_current_kp() -> float | None:
    """Fetch the latest Kp-index forecast from NOAA SWPC.

    Returns the current/most-recent Kp value, or None on failure.
    """
    try:
        resp = requests.get(NOAA_KP_URL, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        # The JSON is a list of lists: [["time_tag", "Kp", "observed/estimated"], ...]
        # First row is the header.  We find the most recent *observed* entry
        # or, failing that, the last entry.
        now = datetime.now(timezone.utc)
        best_kp = None
        best_time = None

        for row in data[1:]:  # skip header
            try:
                row_time = datetime.strptime(row[0], "%Y-%m-%d %H:%M:%S.%f").replace(
                    tzinfo=timezone.utc
                )
            except ValueError:
                try:
                    row_time = datetime.strptime(row[0], "%Y-%m-%d %H:%M:%S").replace(
                        tzinfo=timezone.utc
                    )
                except ValueError:
                    continue

            if row_time <= now:
                if best_time is None or row_time > best_time:
                    best_time = row_time
                    best_kp = float(row[1])

        if best_kp is not None:
            log.info("Current Kp-index: %.2f (from %s)", best_kp, best_time)
        return best_kp

    except Exception as e:
        log.warning("Failed to fetch Kp-index: %s. Skipping Kp check.", e)
        return None


def aurora_conditions_met(cfg: dict) -> bool:
    """Return True when both darkness and geomagnetic conditions favour aurora.

    This is the gate that prevents the script from wasting electricity during
    daytime or geomagnetically quiet periods.
    """
    # 1. Darkness
    if not is_dark_enough(cfg):
        log.info("Daytime — skipping camera capture to save power.")
        return False

    # 2. Kp-index
    min_kp = cfg["scheduling"].get("min_kp_index", 3)
    kp = get_current_kp()
    if kp is not None and kp < min_kp:
        log.info("Kp %.2f below threshold %.1f — skipping capture.", kp, min_kp)
        return False

    # If Kp fetch failed (kp is None) we proceed anyway (fail-open).
    return True


# ---------------------------------------------------------------------------
# RealSense D455 — Camera helpers
# ---------------------------------------------------------------------------
def init_pipeline(cfg: dict):
    """Initialise the RealSense D455 pipeline with night-vision settings.

    Returns (pipeline, config) tuple ready for streaming.
    """
    import pyrealsense2 as rs

    cam = cfg["camera"]

    pipeline = rs.pipeline()
    rs_config = rs.config()

    # Enable only RGB stream (we don't need depth)
    rs_config.enable_stream(rs.stream.color, 1280, 720, rs.format.bgr8, 30)

    profile = pipeline.start(rs_config)
    device = profile.get_device()

    # --- Depth sensor: disable IR emitter ----------------------------------
    depth_sensor = device.first_depth_sensor()
    if depth_sensor.supports(rs.option.emitter_enabled):
        depth_sensor.set_option(rs.option.emitter_enabled, 0)
        log.info("IR emitter disabled.")

    # --- RGB sensor: manual exposure / gain / WB ---------------------------
    color_sensor = device.first_color_sensor()

    if color_sensor.supports(rs.option.enable_auto_exposure):
        color_sensor.set_option(rs.option.enable_auto_exposure, 0)
        log.info("Auto-exposure disabled.")

    if color_sensor.supports(rs.option.exposure):
        exposure = cam.get("exposure", 33000)
        color_sensor.set_option(rs.option.exposure, exposure)
        log.info("Exposure set to %d.", exposure)

    if color_sensor.supports(rs.option.gain):
        gain = cam.get("gain", 128)
        color_sensor.set_option(rs.option.gain, gain)
        log.info("Gain set to %d.", gain)

    if color_sensor.supports(rs.option.enable_auto_white_balance):
        color_sensor.set_option(rs.option.enable_auto_white_balance, 0)
        log.info("Auto white-balance disabled.")

    if color_sensor.supports(rs.option.white_balance):
        wb = cam.get("white_balance", 4500)
        color_sensor.set_option(rs.option.white_balance, wb)
        log.info("White balance set to %dK.", wb)

    # Let auto-adjustments settle
    for _ in range(30):
        pipeline.wait_for_frames()

    return pipeline


def capture_stacked_image(pipeline, cfg: dict) -> np.ndarray:
    """Capture multiple frames and average them (digital long exposure).

    Returns the brightness-boosted BGR image as uint8.
    """
    import pyrealsense2 as rs

    cam = cfg["camera"]
    n_frames = cam.get("stack_frames", 80)
    alpha = cam.get("brightness_alpha", 2.5)
    beta = cam.get("brightness_beta", 10)

    accumulator = None
    captured = 0

    for i in range(n_frames):
        frames = pipeline.wait_for_frames()
        color_frame = frames.get_color_frame()
        if not color_frame:
            continue

        frame_np = np.asanyarray(color_frame.get_data()).astype(np.float32)

        if accumulator is None:
            accumulator = np.zeros_like(frame_np)

        accumulator += frame_np
        captured += 1

    if captured == 0:
        raise RuntimeError("No colour frames captured during stacking.")

    averaged = accumulator / captured
    boosted = cv2.convertScaleAbs(averaged, alpha=alpha, beta=beta)

    log.info("Stacked %d/%d frames, applied brightness boost (α=%.1f β=%.0f).",
             captured, n_frames, alpha, beta)
    return boosted


# ---------------------------------------------------------------------------
# Aurora detection
# ---------------------------------------------------------------------------
def detect_aurora(image: np.ndarray, cfg: dict) -> tuple[bool, float]:
    """Analyse a BGR image for aurora-green pixels.

    Returns (detected: bool, green_percent: float).
    """
    det = cfg["detection"]
    lower = np.array(det["hsv_lower"], dtype=np.uint8)
    upper = np.array(det["hsv_upper"], dtype=np.uint8)
    threshold = det.get("green_threshold_percent", 3.0)

    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, lower, upper)

    green_pixels = cv2.countNonZero(mask)
    total_pixels = mask.shape[0] * mask.shape[1]
    green_percent = (green_pixels / total_pixels) * 100.0

    detected = green_percent > threshold
    log.info(
        "Aurora detection: %.2f%% green pixels (threshold: %.1f%%) → %s",
        green_percent,
        threshold,
        "DETECTED" if detected else "not detected",
    )
    return detected, green_percent


# ---------------------------------------------------------------------------
# Telegram notification
# ---------------------------------------------------------------------------
def send_telegram_notification(image_file: str, green_percent: float, cfg: dict):
    """Send the stacked aurora image to Telegram."""
    tg = cfg["telegram"]
    bot_token = tg["bot_token"]
    chat_id = tg["chat_id"]

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    caption = (
        f"🌌 Aurora Alert in {cfg['location']['name']}!\n"
        f"Intensity: {green_percent:.2f}% green coverage detected.\n"
        f"Time: {timestamp}"
    )

    url = f"https://api.telegram.org/bot{bot_token}/sendPhoto"

    try:
        with open(image_file, "rb") as photo:
            files = {"photo": photo}
            data = {"chat_id": chat_id, "caption": caption}
            response = requests.post(url, files=files, data=data, timeout=30)

        if response.status_code == 200:
            log.info("Telegram alert sent successfully.")
        else:
            log.error("Telegram send failed: %s", response.text)

    except Exception as e:
        log.error("Error sending Telegram notification: %s", e)


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
def run_capture_cycle(cfg: dict):
    """Run one camera capture → detect → notify cycle.

    The RealSense pipeline is started and stopped each cycle so the camera
    is only powered when conditions are favourable.
    """
    import pyrealsense2 as rs  # noqa: F811

    output_dir = Path(cfg.get("output_dir", "/tmp/aurora_captures"))
    output_dir.mkdir(parents=True, exist_ok=True)

    pipeline = None
    try:
        pipeline = init_pipeline(cfg)
        image = capture_stacked_image(pipeline, cfg)

        # Save capture regardless of detection result (useful for debugging)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        image_path = str(output_dir / f"aurora_{timestamp}.jpg")
        cv2.imwrite(image_path, image)
        log.info("Saved capture to %s", image_path)

        detected, green_pct = detect_aurora(image, cfg)

        if detected:
            log.info("🌌 AURORA DETECTED — sending alert!")
            send_telegram_notification(image_path, green_pct, cfg)
        else:
            # Clean up image if no aurora (save disk space on Jetson)
            try:
                os.remove(image_path)
            except OSError:
                pass

    except Exception as e:
        log.error("Capture cycle failed: %s", e)

    finally:
        if pipeline is not None:
            try:
                pipeline.stop()
                log.info("RealSense pipeline stopped.")
            except Exception:
                pass


def main():
    log.info("=" * 60)
    log.info("AuroraGuard D455 — Starting up")
    log.info("=" * 60)

    cfg = load_config()

    # Validate Telegram config early
    tg = cfg.get("telegram", {})
    if tg.get("bot_token", "YOUR_BOT_TOKEN") == "YOUR_BOT_TOKEN":
        log.warning(
            "Telegram bot_token is not configured! "
            "Edit config.json with your real credentials."
        )

    loc = cfg["location"]
    log.info("Location: %s (%.4f°N, %.4f°E)",
             loc["name"], loc["latitude"], loc["longitude"])

    interval = cfg["scheduling"].get("check_interval_minutes", 5) * 60

    while True:
        try:
            cfg = load_config()  # re-read so we can change settings live

            if aurora_conditions_met(cfg):
                run_capture_cycle(cfg)
            else:
                log.info("Conditions not met — sleeping.")

        except KeyboardInterrupt:
            log.info("Interrupted by user. Shutting down.")
            sys.exit(0)

        except Exception as e:
            log.error("Unexpected error in main loop: %s", e)

        log.info("Next check in %d minutes.", interval // 60)
        time.sleep(interval)


if __name__ == "__main__":
    main()
