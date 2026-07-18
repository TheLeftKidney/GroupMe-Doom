"""
GroupMe DOOM — control a real DOOM instance over GroupMe, with real screenshots
=================================================================================

Runs on your own PC alongside a DOOM source port (Chocolate Doom, GZDoom,
etc.) that you already have running with your own legally-obtained WAD
(shareware doom1.wad or Freedoom both work great, and are free).

What it does, every poll cycle:
  1. Reads new GroupMe messages (using your personal account, like the
     Snake bot) and looks for a movement/action command.
  2. If found, sends the matching keypress(es) to the DOOM window.
  3. Takes a screenshot of just the DOOM window, resizes it down, and
     uploads it as a real image (not ASCII art).
  4. Posts that image back to the group (or topic).

Setup, calibration flags, and full instructions are in README.md.
"""

import argparse
import io
import json
import os
import time
import uuid
from pathlib import Path

import requests
from PIL import Image
import mss
import pygetwindow as gw
import pydirectinput

API_BASE = "https://api.groupme.com/v3"
IMAGE_UPLOAD_URL = "https://image.groupme.com/pictures"

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
ACCESS_TOKEN = os.environ.get("GROUPME_ACCESS_TOKEN", "")
GROUP_ID = os.environ.get("GROUPME_GROUP_ID", "")
TOPIC_ID = os.environ.get("GROUPME_TOPIC_ID", "")
CONVERSATION_ID = TOPIC_ID if TOPIC_ID else GROUP_ID

WINDOW_TITLE = os.environ.get("DOOM_WINDOW_TITLE", "DOOM")
POLL_SECONDS = float(os.environ.get("SNAKE_POLL_SECONDS", os.environ.get("DOOM_POLL_SECONDS", 3)))
KEY_TAP_SECONDS = float(os.environ.get("DOOM_KEY_TAP_SECONDS", 0.12))
IMAGE_MAX_WIDTH = int(os.environ.get("DOOM_IMAGE_MAX_WIDTH", 640))
IMAGE_JPEG_QUALITY = int(os.environ.get("DOOM_IMAGE_QUALITY", 85))
DEBUG = os.environ.get("DOOM_DEBUG") == "1"
STATE_FILE = Path(__file__).parent / "doom_state.json"

# Command aliases -> DOOM key(s). Values are lists of keys tapped together
# (held down, then released) using pydirectinput key names.
COMMANDS = {
    # movement
    "forward": ["w"], "w": ["w"], "up": ["w"],
    "back": ["s"], "s": ["s"], "backward": ["s"], "down": ["s"],
    "left": ["a"], "a": ["a"], "strafeleft": ["a"],
    "right": ["d"], "d": ["d"], "straferight": ["d"],
    # turning
    "turnleft": ["left"], "tl": ["left"], "q": ["left"],
    "turnright": ["right"], "tr": ["right"], "e": ["right"],
    # actions
    "shoot": ["ctrl"], "fire": ["ctrl"], "f": ["ctrl"],
    "use": ["space"], "open": ["space"], "space": ["space"],
}
START_WORDS = {"doom", "start"}
LOOK_WORDS = {"look", "frame", "peek"}  # take a frame without moving


# ---------------------------------------------------------------------------
# GroupMe API helpers (same pattern as the Snake bot)
# ---------------------------------------------------------------------------
def api_get(path, **params):
    params["token"] = ACCESS_TOKEN
    resp = requests.get(API_BASE + path, params=params, timeout=15)
    resp.raise_for_status()
    return resp.json()["response"]


def api_post(path, body, **params):
    params["token"] = ACCESS_TOKEN
    resp = requests.post(API_BASE + path, params=params, json=body, timeout=15)
    resp.raise_for_status()
    return resp.json()["response"]


def get_my_user_id():
    return api_get("/users/me")["id"]


def fetch_latest_messages(limit=20):
    data = api_get(f"/groups/{CONVERSATION_ID}/messages", limit=limit)
    return data["messages"]


def post_message(text):
    body = {"message": {"source_guid": str(uuid.uuid4()), "text": text}}
    response = api_post(f"/groups/{CONVERSATION_ID}/messages", body)
    return response.get("message", {}).get("id")


def upload_image(img):
    """Upload a PIL Image to GroupMe's image service, return its hosted URL."""
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=IMAGE_JPEG_QUALITY)
    resp = requests.post(
        IMAGE_UPLOAD_URL,
        headers={"X-Access-Token": ACCESS_TOKEN, "Content-Type": "image/jpeg"},
        data=buf.getvalue(),
        timeout=20,
    )
    resp.raise_for_status()
    payload = resp.json().get("payload", {})
    return payload.get("url") or payload.get("picture_url")


def post_image_message(img, caption=""):
    url = upload_image(img)
    if not url:
        print("[warning] image upload failed, no URL returned; skipping post")
        return None
    body = {
        "message": {
            "source_guid": str(uuid.uuid4()),
            "text": caption,
            "attachments": [{"type": "image", "url": url}],
        }
    }
    response = api_post(f"/groups/{CONVERSATION_ID}/messages", body)
    return response.get("message", {}).get("id")


def list_groups():
    for g in api_get("/groups", per_page=100):
        print(f'{g["id"]}\t{g["name"]}')


# ---------------------------------------------------------------------------
# Window discovery
# ---------------------------------------------------------------------------
def list_windows():
    titles = sorted({w.title for w in gw.getAllWindows() if w.title.strip()})
    for t in titles:
        print(t)


def find_doom_window():
    matches = [w for w in gw.getWindowsWithTitle(WINDOW_TITLE) if w.visible]
    if not matches:
        raise SystemExit(
            f"No visible window found matching title '{WINDOW_TITLE}'. "
            "Run with --list-windows to see exact window titles, then set DOOM_WINDOW_TITLE."
        )
    return matches[0]


# ---------------------------------------------------------------------------
# Screenshot capture
# ---------------------------------------------------------------------------
def capture_window_image(win):
    with mss.mss() as sct:
        monitor = {"left": win.left, "top": win.top, "width": win.width, "height": win.height}
        raw = sct.grab(monitor)
        return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")


def resize_for_upload(img):
    if img.width <= IMAGE_MAX_WIDTH:
        return img
    ratio = IMAGE_MAX_WIDTH / img.width
    new_size = (IMAGE_MAX_WIDTH, max(1, int(img.height * ratio)))
    return img.resize(new_size, Image.LANCZOS)


def capture_frame(win):
    img = capture_window_image(win)
    return resize_for_upload(img)


# ---------------------------------------------------------------------------
# Input control
# ---------------------------------------------------------------------------
def send_keys(win, keys):
    try:
        win.activate()
    except Exception:
        pass  # some window managers refuse focus steals; user may need to click the window once
    time.sleep(0.05)
    for key in keys:
        pydirectinput.keyDown(key)
    time.sleep(KEY_TAP_SECONDS)
    for key in keys:
        pydirectinput.keyUp(key)


# ---------------------------------------------------------------------------
# State (just tracks last processed message id)
# ---------------------------------------------------------------------------
def load_state():
    if STATE_FILE.exists():
        with open(STATE_FILE, "r") as f:
            return json.load(f)
    return {"last_seen_id": "0"}


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f)


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
def run():
    if not ACCESS_TOKEN or not GROUP_ID:
        raise SystemExit("Set GROUPME_ACCESS_TOKEN and GROUPME_GROUP_ID first.")

    win = find_doom_window()
    my_user_id = get_my_user_id()
    target = f"topic {TOPIC_ID} (in group {GROUP_ID})" if TOPIC_ID else f"group {GROUP_ID}"
    print(f"Found DOOM window: '{win.title}'. Logged in as {my_user_id}. Polling {target} every {POLL_SECONDS}s.")
    print("Send 'doom' in the group to post the first frame. Then use forward/back/left/right/turnleft/turnright/shoot/use.")

    state = load_state()
    if state.get("last_seen_id", "0") == "0":
        latest = fetch_latest_messages(limit=1)
        if latest:
            state["last_seen_id"] = latest[0]["id"]
        save_state(state)

    posted_ids = set()
    started = False

    while True:
        try:
            messages = fetch_latest_messages(limit=20)
            if DEBUG:
                newest = messages[0]["text"] if messages else "(none)"
                print(f"[debug] fetched {len(messages)} messages; newest: {newest!r}")

            last_seen = int(state.get("last_seen_id", "0"))
            new_messages = [m for m in messages if int(m["id"]) > last_seen]
            new_messages.reverse()

            for msg in new_messages:
                text = (msg.get("text") or "").strip().lower()
                state["last_seen_id"] = msg["id"]
                save_state(state)

                if msg["id"] in posted_ids or not text:
                    continue

                if text in START_WORDS:
                    started = True
                    frame = capture_frame(win)
                    new_id = post_image_message(frame)
                    if new_id:
                        posted_ids.add(new_id)
                    continue

                if not started:
                    continue

                if text in LOOK_WORDS:
                    frame = capture_frame(win)
                    new_id = post_image_message(frame)
                    if new_id:
                        posted_ids.add(new_id)
                    continue

                if text in COMMANDS:
                    send_keys(win, COMMANDS[text])
                    time.sleep(0.15)  # let the frame render
                    frame = capture_frame(win)
                    new_id = post_image_message(frame, caption=text)
                    if new_id:
                        posted_ids.add(new_id)

        except requests.RequestException as exc:
            detail = ""
            if getattr(exc, "response", None) is not None:
                detail = f" | status {exc.response.status_code}: {exc.response.text[:300]}"
            print(f"[warning] GroupMe API error, will retry: {exc}{detail}")

        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list-groups", action="store_true", help="List your GroupMe groups and IDs.")
    parser.add_argument("--list-windows", action="store_true", help="List visible window titles, to find DOOM_WINDOW_TITLE.")
    parser.add_argument("--test-capture", action="store_true", help="Save one screenshot to doom_test_capture.png (no GroupMe needed) to calibrate DOOM_WINDOW_TITLE.")
    args = parser.parse_args()

    if args.list_groups:
        if not ACCESS_TOKEN:
            raise SystemExit("Set GROUPME_ACCESS_TOKEN first.")
        list_groups()
    elif args.list_windows:
        list_windows()
    elif args.test_capture:
        w = find_doom_window()
        frame = capture_frame(w)
        out_path = Path(__file__).parent / "doom_test_capture.png"
        frame.save(out_path)
        print(f"Saved a test screenshot to {out_path} — open it to check the window is being captured correctly.")
    else:
        run()
