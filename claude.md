# Project Specification: AuroraGuard D455
**Target:** NVIDIA Jetson (Ubuntu/JetPack) 
**Hardware:** Intel RealSense D455 (via pyrealsense2)
**Goal:** Automated aurora detection via digital long-exposure and Telegram alerting.

## 1. Hardware Initialization (D455)
The script must initialize the D455 with the following strict parameters to ensure night-vision capability:
- **Depth Sensor:** DISABLE the IR Emitter (`rs.option.emitter_enabled = 0`).
- **RGB Sensor:** - Disable Auto-Exposure (`rs.option.enable_auto_exposure = 0`).
    - Set Exposure to max (approx 33000 for 30fps mode, or higher if firmware allows).
    - Set Gain to max (approx 128).
    - Disable Auto White Balance and set to 4500K.

## 2. Digital Long Exposure Logic
Since the D455 has a short maximum hardware exposure, implement a "Stacking Engine":
- Capture a loop of 60 to 100 frames.
- Accumulate frames using `np.float32` to prevent bit-depth clipping.
- Perform a simple average: `final_image = accumulated_sum / frame_count`.
- Apply a brightness boost using `cv2.convertScaleAbs(alpha=2.5, beta=10)`.

## 3. Aurora Detection Logic
- Convert the boosted image to HSV color space.
- Define a mask for "Aurora Green":
    - Lower: [35, 40, 50]
    - Upper: [85, 255, 255]
- Calculate the percentage of "Green" pixels.
- **Trigger Threshold:** If >3% of the image is green, proceed to Notification.

## 4. Telegram Integration
- Implement a `send_aurora_alert(image_path)` function.
- Use the `requests` library to hit the Telegram Bot API `sendPhoto` endpoint.
- Include a timestamp and the "Green Intensity" percentage in the caption.

## 5. Robustness & Loop
- The script should run in a `while True` loop.
- Include a 5-minute `time.sleep()` between checks to prevent overheating the Jetson.
- Wrap the RealSense pipeline in a `try-except` block to handle USB disconnects/timeouts.




This is the specific function Claude should integrate. It sends the actual image captured by your D455 directly to your phone.
"import requests
import os

def send_telegram_notification(image_file, green_percent):
    """Sends the stacked aurora image to Telegram."""
    bot_token = "YOUR_BOT_TOKEN"
    chat_id = "YOUR_CHAT_ID"
    
    caption = f"🌌 Aurora Alert in Pietarsaari!\nIntensity: {green_percent:.2f}% green coverage detected."
    
    url = f"https://api.telegram.org/bot{bot_token}/sendPhoto"
    
    try:
        with open(image_file, 'rb') as photo:
            files = {'photo': photo}
            data = {'chat_id': chat_id, 'caption': caption}
            response = requests.post(url, files=files, data=data)
            
        if response.status_code == 200:
            print("Successfully sent alert to Telegram!")
        else:
            print(f"Failed to send: {response.text}")
            
    except Exception as e:
        print(f"Error connecting to Telegram: {e}")

        "