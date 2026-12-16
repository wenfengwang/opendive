"""OmniParser v2 on a frame: RapidOCR for text and `icon_detect_v3` (YOLOv9-E, TorchScript, MIT) for controls.

Weights: `microsoft/OmniParser-v2.0`, folder `icon_detect_v3`. OCR is RapidOCR (Apache-2.0) with its bundled PP-OCR ONNX models.
A detected control that holds one line of text becomes one element with that text (and the control's box when the
text is a glyph of one or two characters, else the text's box); a detected box that spans several text lines is a
container and is dropped; a detected box without text is an icon.
"""

import time
from pathlib import Path

import numpy as np
from PIL import Image

from .base import Box, Element, reading_order

IMGSZ = 1280
STRIDES = (8, 16, 32)


def _inside(inner: Box, outer: Box) -> float:
    w = min(inner[2], outer[2]) - max(inner[0], outer[0])
    h = min(inner[3], outer[3]) - max(inner[1], outer[1])
    area = max(1, (inner[2] - inner[0]) * (inner[3] - inner[1]))
    return max(0, w) * max(0, h) / area


class OmniParserExtractor:
    def __init__(self, weights: str, *, device: str = "cuda", conf: float = 0.05, iou: float = 0.45, min_icon: int = 10, max_icon_frac: float = 0.08):
        import torch
        from rapidocr import RapidOCR

        self._torch = torch
        self.device = device
        self.detector = torch.jit.load(str(Path(weights) / "icon_detect_v3" / "model.pt"), map_location=device).eval()
        self.ocr = RapidOCR()
        self.conf, self.iou, self.min_icon, self.max_icon_frac = conf, iou, min_icon, max_icon_frac
        self.last: dict[str, float] = {}
        self.extract(Image.new("RGB", (IMGSZ, IMGSZ * 9 // 16), "white"))

    def extract(self, image: Image.Image) -> list[Element]:
        t0 = time.perf_counter()
        texts = self._ocr(image)
        t1 = time.perf_counter()
        controls = self._detect(image)
        t2 = time.perf_counter()
        elements = reading_order(self._merge(texts, controls, image.size))
        self.last = {"ocr_ms": (t1 - t0) * 1000, "detect_ms": (t2 - t1) * 1000, "total_ms": (time.perf_counter() - t0) * 1000, "n": len(elements)}
        return elements

    def _ocr(self, image: Image.Image) -> list[tuple[str, Box]]:
        result = self.ocr(np.asarray(image.convert("RGB"))[:, :, ::-1])
        if result.boxes is None:
            return []
        out = []
        for points, text in zip(result.boxes, result.txts):
            if not text.strip():
                continue
            xs, ys = points[:, 0], points[:, 1]
            out.append((text.strip(), (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))))
        return out

    def _detect(self, image: Image.Image) -> list[Box]:
        torch = self._torch
        from torchvision.ops import nms

        width, height = image.size
        scale = min(IMGSZ / width, IMGSZ / height)
        resized = image.convert("RGB").resize((round(width * scale), round(height * scale)), Image.BILINEAR)
        canvas = Image.new("RGB", (IMGSZ, IMGSZ), (114, 114, 114))
        canvas.paste(resized, (0, 0))
        x = torch.from_numpy(np.array(canvas)).permute(2, 0, 1).float()[None].to(self.device) / 255.0
        with torch.no_grad():
            outputs = self.detector(x)
        boxes, scores = [], []
        for i, stride in enumerate(STRIDES):
            cls = outputs[2 * i].sigmoid()[0, 0]
            left, top, right, bottom = outputs[2 * i + 1][0]
            grid = cls.shape[-1]
            gy, gx = torch.meshgrid(torch.arange(grid, dtype=torch.float32, device=x.device), torch.arange(grid, dtype=torch.float32, device=x.device), indexing="ij")
            cx, cy = gx + 0.5, gy + 0.5
            boxes.append(torch.stack([(cx - left) * stride, (cy - top) * stride, (cx + right) * stride, (cy + bottom) * stride], dim=-1).reshape(-1, 4))
            scores.append(cls.reshape(-1))
        boxes, scores = torch.cat(boxes), torch.cat(scores)
        keep = scores > self.conf
        boxes, scores = boxes[keep], scores[keep]
        keep = nms(boxes, scores, self.iou)
        boxes = boxes[keep] / scale
        boxes[:, 0::2] = boxes[:, 0::2].clamp(0, width)
        boxes[:, 1::2] = boxes[:, 1::2].clamp(0, height)
        return [(int(b[0]), int(b[1]), int(b[2]), int(b[3])) for b in boxes.cpu().tolist()]

    def _merge(self, texts: list[tuple[str, Box]], controls: list[Box], size: tuple[int, int]) -> list[tuple[str, str, Box]]:
        limit = size[0] * size[1] * self.max_icon_frac
        used: set[int] = set()
        merged: list[tuple[str, str, Box]] = []
        for box in sorted(controls, key=lambda b: (b[2] - b[0]) * (b[3] - b[1])):
            w, h = box[2] - box[0], box[3] - box[1]
            if min(w, h) < self.min_icon or w * h > limit:
                continue
            inside = [i for i, (_, t) in enumerate(texts) if i not in used and _inside(t, box) > 0.7]
            if len(inside) > 1:
                continue
            if inside:
                used.update(inside)
                text, text_box = texts[inside[0]]
                merged.append(("text", text, box if len(text) <= 2 else text_box))
            elif not any(_inside(box, t) > 0.5 for _, t in texts):
                merged.append(("icon", "", box))
        merged += [("text", t, box) for i, (t, box) in enumerate(texts) if i not in used]
        return merged
