"""Capture evidence from an existing Espressif CameraWebServer on local Wi-Fi.

This client does not configure or flash the camera. The aircraft camera must
already expose HTTP /capture and the MJPEG /stream on the next port.
"""

import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from urllib.request import urlopen

from PIL import Image


def camera_urls(base_url):
    parsed = urlsplit(base_url.strip())
    if parsed.scheme != "http" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Enter the camera's http://IP or http://IP:PORT address")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("Enter the camera base address, without a path")
    port = parsed.port or 80
    if not 1 <= port < 65535:
        raise ValueError("Invalid camera port")
    host = parsed.hostname
    if ":" in host:
        host = f"[{host}]"
    return (urlunsplit(("http", f"{host}:{port}", "/capture", "", "")),
            urlunsplit(("http", f"{host}:{port+1}", "/stream", "", "")))


def capture_photos(base_url, directory, count=3):
    """Store and validate a few JPEG stills. Reject unexpectedly large bodies."""
    if not 1 <= count <= 5:
        raise ValueError("Photo count must be between 1 and 5")
    capture_url, _ = camera_urls(base_url)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    saved = []
    try:
        for _ in range(count):
            with urlopen(capture_url, timeout=4) as response:
                if response.headers.get_content_type() != "image/jpeg":
                    raise ValueError("Camera did not return JPEG images")
                data = response.read(20_000_001)
            if not data.startswith(b"\xff\xd8") or len(data) > 20_000_000:
                raise ValueError("Invalid or oversized camera JPEG")
            path = directory / (uuid.uuid4().hex + ".jpg")
            path.write_bytes(data)
            try:
                with Image.open(path) as image:
                    image.verify()
            except Exception as exc:
                path.unlink(missing_ok=True)
                raise ValueError("Camera returned a damaged JPEG") from exc
            saved.append(path)
    except Exception:
        for path in saved:path.unlink(missing_ok=True)
        raise
    return saved


def record_video(base_url, directory, duration=5):
    """Record five seconds of the camera's MJPEG stream as an MP4 on the laptop."""
    if duration != 5:
        raise ValueError("This inspection records five seconds")
    import cv2

    _, stream_url = camera_urls(base_url)
    cap = cv2.VideoCapture(stream_url)
    if not cap.isOpened():
        cap.release()
        raise OSError("Camera MJPEG stream unavailable; check the camera URL and Wi-Fi")
    frames = []
    start = time.monotonic()
    next_frame = start
    try:
        while time.monotonic() - start < duration:
            ok, frame = cap.read()
            if not ok:
                break
            now = time.monotonic()
            if now >= next_frame:
                frames.append(frame)
                next_frame = now + 0.125
    finally:
        cap.release()
    elapsed = time.monotonic() - start
    if len(frames) < 3 or elapsed < 4.5:
        raise OSError("Camera stream ended before a usable five-second clip")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (uuid.uuid4().hex + ".mp4")
    height, width = frames[0].shape[:2]
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"),
                             max(0.5, len(frames) / duration), (width, height))
    if not writer.isOpened():
        writer.release()
        raise OSError("MP4 encoder unavailable in this OpenCV installation")
    try:
        for frame in frames:
            if frame.shape[:2] == (height, width):
                writer.write(frame)
    finally:
        writer.release()
    if not path.is_file() or path.stat().st_size == 0:
        path.unlink(missing_ok=True)
        raise OSError("Camera clip could not be saved")
    return path
