"""Finds faces and turns each into a vector, using two small OpenCV Zoo models."""

import hashlib
import logging
import os
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("doubles")

_ZOO = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
MODELS = {
    "face_detection_yunet_2023mar.onnx": (
        _ZOO + "face_detection_yunet/face_detection_yunet_2023mar.onnx",
        "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    ),
    "face_recognition_sface_2021dec.onnx": (
        _ZOO + "face_recognition_sface/face_recognition_sface_2021dec.onnx",
        "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
    ),
}
DETECT_MAX_SIDE = 1600
MIN_FACE_PX = 36
MIN_SCORE = 0.8


@dataclass
class Face:
    box: tuple  # x, y, w, h as fractions of the image
    quality: float
    embedding: np.ndarray


def _sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() if hasattr(
            hashlib, "file_digest") else hashlib.sha256(f.read()).hexdigest()


def ensure_models(folder: Path) -> list[Path]:
    """Download the models once and check them. Photos are never uploaded."""
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, (url, digest) in MODELS.items():
        path = folder / name
        if not (path.exists() and _sha256(path) == digest):
            log.info("Downloading %s (first run only)", name)
            part = path.with_suffix(".part")
            with urllib.request.urlopen(url, timeout=60) as r, open(part, "wb") as out:
                while chunk := r.read(1 << 20):
                    out.write(chunk)
            if _sha256(part) != digest:
                part.unlink()
                raise RuntimeError(f"{name} did not match its expected checksum")
            os.replace(part, path)
        paths.append(path)
    return paths


class FaceEngine:
    def __init__(self, model_dir: Path):
        detector, recognizer = ensure_models(model_dir)
        self._detector = cv2.FaceDetectorYN.create(
            str(detector), "", (320, 320), MIN_SCORE, 0.3, 500)
        self._recognizer = cv2.FaceRecognizerSF.create(str(recognizer), "")
        self._lock = threading.Lock()

    def find_faces(self, rgb: np.ndarray) -> list[Face]:
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        full_h, full_w = bgr.shape[:2]
        scale = min(1.0, DETECT_MAX_SIDE / max(full_h, full_w))
        small = bgr if scale == 1 else cv2.resize(
            bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        h, w = small.shape[:2]
        with self._lock:
            self._detector.setInputSize((w, h))
            _, rows = self._detector.detect(small)
            found = []
            for row in rows if rows is not None else []:
                # Go back to full resolution so small faces keep their detail.
                full = row.copy()
                full[:14:2] *= full_w / w
                full[1:14:2] *= full_h / h
                x, y, fw, fh = (float(v) for v in full[:4])
                if min(fw, fh) < MIN_FACE_PX:
                    continue
                crop = self._recognizer.alignCrop(bgr, full)
                vec = self._recognizer.feature(crop).flatten().astype(np.float32)
                vec /= np.linalg.norm(vec) + 1e-9
                x0, y0 = max(0.0, x), max(0.0, y)
                x1, y1 = min(full_w, x + fw), min(full_h, y + fh)
                box = (x0 / full_w, y0 / full_h, (x1 - x0) / full_w, (y1 - y0) / full_h)
                # Big, clear, front-facing faces make the best cover picture.
                eyes = abs(full[6] - full[4]) / fw
                quality = float(row[14]) * min(1.0, fw / 200) * min(1.0, eyes / 0.4)
                found.append(Face(box, quality, vec))
        return found
