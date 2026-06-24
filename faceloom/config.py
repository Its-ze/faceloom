from pathlib import Path

APP_NAME = "FaceLoom"
APP_REPO = "Its-ze/faceloom"

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = ROOT / "VERSION"
APP_VERSION = VERSION_FILE.read_text(encoding="utf-8").strip()

STATE_DIR = ROOT / ".faceloom"
THUMB_DIR = STATE_DIR / "thumbs"
MODEL_DIR = ROOT / "models"

YUNET_MODEL = "face_detection_yunet_2023mar.onnx"
SFACE_MODEL = "face_recognition_sface_2021dec.onnx"

MODEL_URLS = {
    YUNET_MODEL: "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
    SFACE_MODEL: "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx",
}

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
