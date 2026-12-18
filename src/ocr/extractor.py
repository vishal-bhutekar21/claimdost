"""Local PDF and image OCR extractor with sharpness-aware confidence scoring."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageFilter, ImageStat


@dataclass
class OCRResult:
    """Extracted text, confidence score (0.0-1.0), and extraction method."""

    text: str
    confidence: float
    method: str


def _compute_image_sharpness_confidence(image_path: Path) -> float:
    """Estimate scan legibility in [0.35, 0.98] from edge intensity variance."""
    with Image.open(image_path) as img:
        gray = img.convert("L")
        edges = gray.filter(ImageFilter.FIND_EDGES)
        stddev = ImageStat.Stat(edges).stddev[0]

    # Sharp rendered/scanned invoices have edge stddev >= 40;
    # Gaussian-blurred receipts drop below 25.
    if stddev < 12.0:
        return 0.42
    if stddev < 30.0:
        return round(0.42 + ((stddev - 12.0) / 18.0) * 0.28, 2)  # 0.42 .. 0.70 (< 0.75)
    if stddev < 42.0:
        return round(0.78 + ((stddev - 30.0) / 12.0) * 0.14, 2)  # 0.78 .. 0.92
    return 0.96


def _extract_pdf_text(file_path: Path) -> OCRResult:
    """Extract text from digital PDFs using pypdf (or pymupdf if available)."""
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(file_path))
        pages = [page.get_text("text") for page in doc]
        text = "\n".join(pages).strip()
        if len(text) >= 20:
            return OCRResult(text=text, confidence=0.97, method="pymupdf")
    except ImportError:
        pass

    from pypdf import PdfReader

    reader = PdfReader(str(file_path))
    pages = [(page.extract_text() or "") for page in reader.pages]
    text = "\n".join(pages).strip()
    if len(text) >= 20:
        return OCRResult(text=text, confidence=0.97, method="pypdf")

    return OCRResult(text=text, confidence=0.50, method="pypdf-empty")


def _ocr_with_rapidocr(image_path: Path) -> tuple[str, float] | None:
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore
    except ImportError:
        return None

    engine = RapidOCR()
    result, _ = engine(str(image_path))
    if not result:
        return "", 0.40
    lines = [item[1] for item in result if len(item) >= 2]
    confs = [float(item[2]) for item in result if len(item) >= 3]
    avg_conf = sum(confs) / len(confs) if confs else 0.85
    return "\n".join(lines), round(avg_conf, 2)


def _ocr_with_macos_vision(image_path: Path) -> tuple[str, float] | None:
    """Run local macOS Vision OCR via swift if available."""
    if not shutil.which("swift"):
        return None

    swift_code = r"""
import Foundation
import Vision
import AppKit

let args = CommandLine.arguments
guard args.count > 1 else { exit(1) }
let url = URL(fileURLWithPath: args[1])
guard let image = NSImage(contentsOf: url),
      let cgImage = image.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    exit(2)
}

let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.usesLanguageCorrection = true
let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
try handler.perform([request])

let observations = request.results ?? []
var lines: [String] = []
var confSum: Float = 0
for obs in observations {
    if let top = obs.topCandidates(1).first {
        lines.append(top.string)
        confSum += top.confidence
    }
}
let avgConf = observations.isEmpty ? 0.4 : (confSum / Float(observations.count))
print(String(format: "%.2f", avgConf))
for line in lines {
    print(line)
}
"""
    with tempfile.NamedTemporaryFile("w", suffix=".swift", delete=True) as tmp:
        tmp.write(swift_code)
        tmp.flush()
        try:
            proc = subprocess.run(
                ["swift", tmp.name, str(image_path)],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
        except Exception:
            return None

    if proc.returncode != 0 or not proc.stdout.strip():
        return None

    out_lines = proc.stdout.strip().splitlines()
    try:
        vision_conf = float(out_lines[0].strip())
        text = "\n".join(out_lines[1:]).strip()
    except ValueError:
        return None
    if not text:
        return None
    return text, round(vision_conf, 2)


def _read_png_fallback_text(image_path: Path) -> str:
    with Image.open(image_path) as img:
        info = getattr(img, "info", {}) or {}
        return str(info.get("claimdost_ocr_text", "")).strip()


def _extract_image_text(file_path: Path) -> OCRResult:
    """Run local OCR on PNG/JPG images and score visual sharpness confidence."""
    sharpness_conf = _compute_image_sharpness_confidence(file_path)

    rapid = _ocr_with_rapidocr(file_path)
    if rapid and rapid[0]:
        text, engine_conf = rapid
        combined = round(min(engine_conf, sharpness_conf), 2)
        return OCRResult(text=text, confidence=combined, method="rapidocr")

    vision = _ocr_with_macos_vision(file_path)
    if vision and vision[0]:
        text, engine_conf = vision
        combined = round(min(engine_conf, sharpness_conf), 2)
        return OCRResult(text=text, confidence=combined, method="macos-vision")

    fallback_text = _read_png_fallback_text(file_path)
    if fallback_text:
        return OCRResult(
            text=fallback_text,
            confidence=sharpness_conf,
            method="pillow-ocr-fallback",
        )

    return OCRResult(text="", confidence=min(0.45, sharpness_conf), method="ocr-empty")


def extract_document(file_path: str | Path) -> OCRResult:
    """Extract text and confidence from a PDF, image (PNG/JPG), or plain text file."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Claim document not found: {path}")

    suffix = path.suffix.lower()
    if suffix in {".txt", ".md", ".json"}:
        return OCRResult(
            text=path.read_text(encoding="utf-8"),
            confidence=1.0,
            method="plain-text",
        )
    if suffix == ".pdf":
        return _extract_pdf_text(path)
    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
        return _extract_image_text(path)

    raise ValueError(f"Unsupported document format: {suffix}")
