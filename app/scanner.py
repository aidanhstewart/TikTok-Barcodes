from __future__ import annotations

import threading
import time
from queue import Empty, Queue
from typing import Optional

try:
    import cv2
    from PIL import Image
    from pyzbar import pyzbar
    _IMPORT_ERROR: Optional[Exception] = None
except Exception as exc:
    cv2 = None
    Image = None
    pyzbar = None
    _IMPORT_ERROR = exc


def normalize_code(raw: str) -> str:
    """Trim whitespace/newlines a scanner may append to a code."""
    return (raw or "").strip()


class WebcamScanner:
    """Threaded webcam barcode reader with a debounce on repeated reads."""

    def __init__(self, camera_index: int = 0, debounce_seconds: float = 2.0) -> None:
        self.camera_index = camera_index
        self.debounce_seconds = debounce_seconds

        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._frame_lock = threading.Lock()
        self._latest_frame = None
        self._codes: "Queue[str]" = Queue()
        self._last_seen: dict = {}
        self._error: Optional[str] = None

    @staticmethod
    def is_available() -> bool:
        """Whether the webcam dependencies imported successfully."""
        return _IMPORT_ERROR is None

    @staticmethod
    def import_error() -> Optional[str]:
        return None if _IMPORT_ERROR is None else str(_IMPORT_ERROR)

    @property
    def error(self) -> Optional[str]:
        return self._error

    def start(self) -> None:
        if not self.is_available():
            raise RuntimeError(
                f"Webcam scanning is unavailable: {self.import_error()}"
            )
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._error = None
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)
        self._thread = None
        with self._frame_lock:
            self._latest_frame = None

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def get_frame(self):
        """Return the most recent preview frame as a PIL Image (or None)."""
        with self._frame_lock:
            return self._latest_frame

    def poll_code(self) -> Optional[str]:
        """Return the next newly-decoded code, or None if none are queued."""
        try:
            return self._codes.get_nowait()
        except Empty:
            return None

    def _run(self) -> None:
        cap = cv2.VideoCapture(self.camera_index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap = cv2.VideoCapture(self.camera_index)
        if not cap.isOpened():
            self._error = (
                "Could not open the webcam. Make sure a camera is connected "
                "and not in use by another app."
            )
            return

        try:
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok:
                    time.sleep(0.05)
                    continue

                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                self._decode(frame)

                with self._frame_lock:
                    self._latest_frame = Image.fromarray(rgb)

                time.sleep(0.02)
        finally:
            cap.release()

    def _decode(self, frame) -> None:
        now = time.time()
        for result in pyzbar.decode(frame):
            try:
                data = result.data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            code = normalize_code(data)
            if not code:
                continue
            last = self._last_seen.get(code, 0.0)
            if now - last < self.debounce_seconds:
                continue
            self._last_seen[code] = now
            self._codes.put(code)