"""Zero-dependency PDF-to-JPEG page renderer for feeding real PDF bills into SIE Dual-OCR.

Uses system `pdftoppm` (poppler) or Ghostscript (`gs`) when available, rendering up to
`max_pages` pages into crisp 180-DPI JPEGs under `.cache/sie/uploads/pdf_pages/`.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

RENDER_TIMEOUT_S = 20  # untrusted PDFs (bombs, huge page sizes) must never hang a request thread


def render_pdf_pages(pdf_path: Path, out_dir: Path, *, max_pages: int = 3, dpi: int = 180) -> list[Path]:
    """Render up to `max_pages` pages of `pdf_path` to JPEG images."""
    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = out_dir / pdf_path.stem

    existing = sorted(out_dir.glob(f"{pdf_path.stem}-*.jpg"))
    if existing:
        return existing[:max_pages]

    pdftoppm = shutil.which("pdftoppm")
    if pdftoppm:
        subprocess.run(
            [pdftoppm, "-jpeg", "-r", str(dpi), "-f", "1", "-l", str(max_pages), str(pdf_path), str(prefix)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=RENDER_TIMEOUT_S,
        )
        return sorted(out_dir.glob(f"{pdf_path.stem}-*.jpg"))[:max_pages]

    gs = shutil.which("gs")
    if gs:
        pattern = str(out_dir / f"{pdf_path.stem}-%d.jpg")
        subprocess.run(
            [
                gs,
                "-dSAFER",
                "-dBATCH",
                "-dNOPAUSE",
                "-sDEVICE=jpeg",
                f"-r{dpi}",
                "-dFirstPage=1",
                f"-dLastPage={max_pages}",
                f"-sOutputFile={pattern}",
                str(pdf_path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=RENDER_TIMEOUT_S,
        )
        return sorted(out_dir.glob(f"{pdf_path.stem}-*.jpg"))[:max_pages]

    raise RuntimeError("No PDF renderer (pdftoppm or gs) found on PATH")
