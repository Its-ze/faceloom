from __future__ import annotations

import hashlib
import json
import math
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageOps

from .config import IMAGE_EXTENSIONS, SFACE_MODEL, STATE_DIR, THUMB_DIR, YUNET_MODEL
from .models import ensure_models


Progress = Callable[[dict[str, object]], None]


@dataclass
class FaceItem:
    id: str
    image_id: str
    path: str
    box: list[float]
    detection: float
    embedding: np.ndarray
    quality: float
    blur: float
    brightness: float
    contrast: float
    face_fraction: float
    cluster_id: str | None = None
    similarity: float = 1.0


@dataclass
class Cluster:
    id: str
    faces: list[FaceItem] = field(default_factory=list)
    centroid: np.ndarray | None = None

    def add(self, face: FaceItem, similarity: float) -> None:
        face.cluster_id = self.id
        face.similarity = similarity
        self.faces.append(face)
        if self.centroid is None:
            self.centroid = face.embedding.copy()
        else:
            self.centroid = normalize((self.centroid * (len(self.faces) - 1)) + face.embedding)


def normalize(vec: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vec))
    if norm <= 0:
        return vec
    return vec / norm


def file_id(path: Path) -> str:
    try:
        stamp = f"{path.resolve()}|{path.stat().st_mtime_ns}|{path.stat().st_size}"
    except OSError:
        stamp = str(path)
    return hashlib.sha1(stamp.encode("utf-8", errors="ignore")).hexdigest()[:16]


def iter_images(roots: Iterable[str], recursive: bool = True) -> list[Path]:
    ignored_parts = {".git", ".venv", ".faceloom", "__pycache__", "node_modules", "dist", "models", "_codex_review"}
    images: list[Path] = []
    for raw in roots:
        root = Path(raw).expanduser()
        if not root.exists():
            continue
        if root.is_file() and root.suffix.lower() in IMAGE_EXTENSIONS:
            images.append(root)
            continue
        walker = root.rglob("*") if recursive else root.glob("*")
        for path in walker:
            if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS:
                if any(part in ignored_parts or part.startswith(".") for part in path.parts):
                    continue
                images.append(path)
    return sorted(set(images), key=lambda p: str(p).lower())


class FaceEngine:
    def __init__(self) -> None:
        self.detector = None
        self.recognizer = None
        self.state_path = STATE_DIR / "last_scan.json"
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        THUMB_DIR.mkdir(parents=True, exist_ok=True)

    def load_models(self, progress: Callable[[str], None] | None = None) -> None:
        ensure_models(progress)
        self.detector = cv2.FaceDetectorYN_create(str(STATE_DIR.parents[0] / "models" / YUNET_MODEL), "", (320, 320), 0.68, 0.3, 5000)
        self.recognizer = cv2.FaceRecognizerSF_create(str(STATE_DIR.parents[0] / "models" / SFACE_MODEL), "")

    def scan(
        self,
        roots: list[str],
        recursive: bool = True,
        threshold: float = 0.46,
        max_images: int = 0,
        min_detection: float = 0.70,
        progress: Progress | None = None,
    ) -> dict[str, object]:
        if self.detector is None or self.recognizer is None:
            self.load_models(lambda msg: progress and progress({"phase": "models", "message": msg}))

        paths = iter_images(roots, recursive)
        if max_images and max_images > 0:
            paths = paths[:max_images]
        total = len(paths)
        started = time.time()
        faces: list[FaceItem] = []
        images: dict[str, dict[str, object]] = {}

        for index, path in enumerate(paths, 1):
            if progress and (index == 1 or index % 25 == 0 or index == total):
                progress({"phase": "scan", "processed": index, "total": total, "path": str(path)})
            try:
                image_faces, image_record = self._scan_image(path, min_detection)
            except Exception as exc:
                images[file_id(path)] = {
                    "id": file_id(path),
                    "path": str(path),
                    "name": path.name,
                    "error": str(exc),
                    "faceCount": 0,
                }
                continue
            images[image_record["id"]] = image_record
            faces.extend(image_faces)

        clusters = self._cluster_faces(faces, threshold)
        payload = self._build_payload(roots, threshold, started, images, faces, clusters)
        self.state_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return payload

    def current_scan(self) -> dict[str, object] | None:
        if not self.state_path.exists():
            return None
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def export_clusters(self, cluster_ids: list[str], destination: str, limit_per_cluster: int = 30) -> dict[str, object]:
        scan = self.current_scan()
        if not scan:
            raise RuntimeError("No scan is available to export.")
        dest = Path(destination).expanduser()
        dest.mkdir(parents=True, exist_ok=True)
        wanted = set(cluster_ids)
        exported: list[dict[str, str]] = []
        clusters = scan.get("clusters", [])
        for cluster in clusters:
            cluster_id = str(cluster["id"])
            if wanted and cluster_id not in wanted:
                continue
            cluster_dir = dest / f"{cluster_id}-{slug(str(cluster.get('label', cluster_id)))}"
            cluster_dir.mkdir(parents=True, exist_ok=True)
            faces = sorted(cluster.get("faces", []), key=lambda f: float(f.get("quality", 0)), reverse=True)
            seen_paths: set[str] = set()
            copied = 0
            for face in faces:
                source = str(face["path"])
                if source in seen_paths:
                    continue
                seen_paths.add(source)
                src = Path(source)
                if not src.exists():
                    continue
                copied += 1
                target = cluster_dir / f"{copied:03d}_q{float(face.get('quality', 0)):04.1f}_{src.name}"
                shutil.copy2(src, target)
                exported.append({"cluster": cluster_id, "source": str(src), "target": str(target)})
                if copied >= limit_per_cluster:
                    break
        return {"destination": str(dest), "exported": exported, "count": len(exported)}

    def _scan_image(self, path: Path, min_detection: float) -> tuple[list[FaceItem], dict[str, object]]:
        bgr = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if bgr is None:
            raise RuntimeError("OpenCV could not read this image.")
        original_h, original_w = bgr.shape[:2]
        scale = 1.0
        max_dim = 1600
        if max(original_w, original_h) > max_dim:
            scale = max_dim / max(original_w, original_h)
            bgr = cv2.resize(bgr, (int(original_w * scale), int(original_h * scale)), interpolation=cv2.INTER_AREA)

        h, w = bgr.shape[:2]
        self.detector.setInputSize((w, h))
        _, detected = self.detector.detect(bgr)
        faces: list[FaceItem] = []
        image_id = file_id(path)
        boxes_for_thumb: list[list[float]] = []
        if detected is not None:
            for ordinal, raw_face in enumerate(detected):
                score = float(raw_face[-1])
                if score < min_detection:
                    continue
                embedding = self._embedding(bgr, raw_face)
                metrics = self._quality_metrics(bgr, raw_face)
                box = [float(v / scale) for v in raw_face[:4]]
                boxes_for_thumb.append(box)
                faces.append(
                    FaceItem(
                        id=f"{image_id}-{ordinal}",
                        image_id=image_id,
                        path=str(path),
                        box=box,
                        detection=score,
                        embedding=embedding,
                        **metrics,
                    )
                )
        thumb = self._thumbnail(path, image_id, boxes_for_thumb)
        image_record = {
            "id": image_id,
            "path": str(path),
            "name": path.name,
            "parent": str(path.parent),
            "width": original_w,
            "height": original_h,
            "mtime": path.stat().st_mtime,
            "bytes": path.stat().st_size,
            "faceCount": len(faces),
            "thumb": thumb,
        }
        return faces, image_record

    def _embedding(self, bgr: np.ndarray, face: np.ndarray) -> np.ndarray:
        aligned = self.recognizer.alignCrop(bgr, face)
        feature = self.recognizer.feature(aligned).flatten().astype("float32")
        return normalize(feature)

    def _quality_metrics(self, bgr: np.ndarray, face: np.ndarray) -> dict[str, float]:
        h, w = bgr.shape[:2]
        x, y, fw, fh = [int(v) for v in face[:4]]
        x = max(0, min(w - 1, x))
        y = max(0, min(h - 1, y))
        fw = max(1, min(w - x, fw))
        fh = max(1, min(h - y, fh))
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        roi = gray[y : y + fh, x : x + fw]
        if roi.size == 0:
            roi = gray
        blur = float(cv2.Laplacian(roi, cv2.CV_64F).var())
        brightness = float(roi.mean())
        contrast = float(roi.std())
        face_fraction = float((fw * fh) / max(1, w * h))
        exposure = 1.0 - min(abs(brightness - 135.0) / 135.0, 1.0)
        sharp = min(blur / 900.0, 1.2)
        contrast_score = min(contrast / 70.0, 1.0)
        face_score = min(math.sqrt(face_fraction) / 0.23, 1.25)
        quality = (22 * sharp) + (16 * exposure) + (11 * contrast_score) + (24 * face_score)
        return {
            "quality": round(float(quality), 3),
            "blur": round(blur, 3),
            "brightness": round(brightness, 3),
            "contrast": round(contrast, 3),
            "face_fraction": round(face_fraction, 6),
        }

    def _cluster_faces(self, faces: list[FaceItem], threshold: float) -> list[Cluster]:
        clusters: list[Cluster] = []
        ordered = sorted(faces, key=lambda f: f.quality, reverse=True)
        for face in ordered:
            best_cluster: Cluster | None = None
            best_similarity = -1.0
            for cluster in clusters:
                if cluster.centroid is None:
                    continue
                similarity = float(np.dot(face.embedding, cluster.centroid))
                if similarity > best_similarity:
                    best_similarity = similarity
                    best_cluster = cluster
            if best_cluster and best_similarity >= threshold:
                best_cluster.add(face, best_similarity)
            else:
                new_cluster = Cluster(id=f"person-{len(clusters) + 1:03d}")
                new_cluster.add(face, 1.0)
                clusters.append(new_cluster)
        return sorted(clusters, key=lambda c: (len(c.faces), max(f.quality for f in c.faces)), reverse=True)

    def _build_payload(
        self,
        roots: list[str],
        threshold: float,
        started: float,
        images: dict[str, dict[str, object]],
        faces: list[FaceItem],
        clusters: list[Cluster],
    ) -> dict[str, object]:
        cluster_payload: list[dict[str, object]] = []
        face_by_image: dict[str, list[FaceItem]] = {}
        for face in faces:
            face_by_image.setdefault(face.image_id, []).append(face)
        for image_id, image in images.items():
            image_faces = face_by_image.get(image_id, [])
            if image_faces:
                image["bestQuality"] = max(face.quality for face in image_faces)
                image["clusters"] = sorted({face.cluster_id for face in image_faces if face.cluster_id})
            else:
                image["bestQuality"] = 0
                image["clusters"] = []

        for cluster in clusters:
            ranked_faces = sorted(cluster.faces, key=lambda f: f.quality, reverse=True)
            representative = ranked_faces[0] if ranked_faces else None
            unique_images = sorted({face.image_id for face in ranked_faces})
            cluster_payload.append(
                {
                    "id": cluster.id,
                    "label": cluster.id.replace("person-", "Person "),
                    "faceCount": len(ranked_faces),
                    "imageCount": len(unique_images),
                    "averageQuality": round(float(np.mean([face.quality for face in ranked_faces])) if ranked_faces else 0, 2),
                    "averageSimilarity": round(float(np.mean([face.similarity for face in ranked_faces])) if ranked_faces else 0, 3),
                    "representativeThumb": images[representative.image_id]["thumb"] if representative else "",
                    "faces": [self._face_payload(face, images) for face in ranked_faces],
                }
            )

        return {
            "generatedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "elapsedSeconds": round(time.time() - started, 2),
            "roots": roots,
            "threshold": threshold,
            "imageCount": len(images),
            "faceCount": len(faces),
            "clusterCount": len(cluster_payload),
            "clusters": cluster_payload,
            "images": list(images.values()),
        }

    def _face_payload(self, face: FaceItem, images: dict[str, dict[str, object]]) -> dict[str, object]:
        image = images[face.image_id]
        return {
            "id": face.id,
            "imageId": face.image_id,
            "path": face.path,
            "name": Path(face.path).name,
            "thumb": image["thumb"],
            "box": face.box,
            "detection": round(face.detection, 3),
            "similarity": round(face.similarity, 3),
            "quality": round(face.quality, 2),
            "blur": round(face.blur, 2),
            "brightness": round(face.brightness, 2),
            "contrast": round(face.contrast, 2),
            "faceFraction": face.face_fraction,
            "mtime": image["mtime"],
        }

    def _thumbnail(self, path: Path, image_id: str, boxes: list[list[float]]) -> str:
        target = THUMB_DIR / f"{image_id}.jpg"
        if target.exists():
            return f"/thumbs/{target.name}"
        image = Image.open(path)
        image = ImageOps.exif_transpose(image).convert("RGB")
        original_w, original_h = image.size
        image.thumbnail((520, 520), Image.Resampling.LANCZOS)
        sx = image.width / max(1, original_w)
        sy = image.height / max(1, original_h)
        draw = ImageDraw.Draw(image)
        for box in boxes:
            x, y, w, h = box
            draw.rectangle((x * sx, y * sy, (x + w) * sx, (y + h) * sy), outline=(255, 90, 44), width=3)
        image = ImageEnhance.Sharpness(image).enhance(1.08)
        image.save(target, quality=88, optimize=True)
        return f"/thumbs/{target.name}"


def slug(value: str) -> str:
    safe = "".join(ch.lower() if ch.isalnum() else "-" for ch in value).strip("-")
    while "--" in safe:
        safe = safe.replace("--", "-")
    return safe or "cluster"
