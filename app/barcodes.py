from __future__ import annotations

import os
import random
from typing import Iterable, List, Optional, Sequence, Set, Tuple

import barcode
from barcode.writer import ImageWriter
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from . import config


class BarcodeError(Exception):
    """Raised for user-facing barcode generation problems."""


def generate_unique_codes(count: int, length: int,
                          existing: Optional[Set[str]] = None) -> List[str]:
    """Return ``count`` unique random numeric codes of the given length.

    Codes avoid a leading zero (so they survive being treated as numbers) and
    never collide with each other or anything in ``existing``.
    """
    if count <= 0:
        return []
    if length < 4:
        raise BarcodeError("Barcode length must be at least 4 digits.")

    used: Set[str] = set(existing or set())
    low = 10 ** (length - 1)
    high = (10 ** length) - 1
    capacity = high - low + 1
    if count > capacity:
        raise BarcodeError(
            f"Cannot create {count} unique {length}-digit codes; "
            f"increase the barcode length."
        )

    codes: List[str] = []
    while len(codes) < count:
        candidate = str(random.randint(low, high))
        if candidate in used:
            continue
        used.add(candidate)
        codes.append(candidate)
    return codes


def render_barcode_png(code: str, output_dir: str) -> str:
    """Render a single Code128 barcode PNG and return its file path."""
    os.makedirs(output_dir, exist_ok=True)
    writer = ImageWriter()
    obj = barcode.get("code128", code, writer=writer)
    base_path = os.path.join(output_dir, f"barcode_{code}")
    return obj.save(base_path, options={"module_height": 12.0, "font_size": 8,
                                        "text_distance": 3.0})


def build_label_pdf(items: Sequence[Tuple[str, str]], png_paths: Sequence[str],
                    output_dir: str, filename: str = "labels.pdf") -> str:
    """Build a printable PDF with a barcode + product name per label."""
    os.makedirs(output_dir, exist_ok=True)
    pdf_path = os.path.join(output_dir, filename)

    page_w, page_h = A4
    cols = 2
    margin = 15 * mm
    gutter = 8 * mm
    cell_w = (page_w - 2 * margin - (cols - 1) * gutter) / cols
    cell_h = 38 * mm
    img_h = 24 * mm

    c = canvas.Canvas(pdf_path, pagesize=A4)
    x_positions = [margin + i * (cell_w + gutter) for i in range(cols)]

    col = 0
    y = page_h - margin - cell_h
    for (code, name), png in zip(items, png_paths):
        x = x_positions[col]
        try:
            c.drawImage(png, x, y + (cell_h - img_h),
                        width=cell_w, height=img_h, preserveAspectRatio=True,
                        anchor="n")
        except Exception:
            pass

        label = name.strip() or "(no name)"
        c.setFont("Helvetica", 9)
        c.drawCentredString(x + cell_w / 2, y + 4 * mm, _truncate(label, 40))

        col += 1
        if col >= cols:
            col = 0
            y -= cell_h + gutter
            if y < margin:
                c.showPage()
                y = page_h - margin - cell_h

    c.save()
    return pdf_path


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


def generate_for_products(products: Iterable[str], sheet_client,
                          length: Optional[int] = None,
                          output_dir: Optional[str] = None) -> dict:
    """End-to-end generation for a list of product names.

    Creates a unique barcode per product, writes ``(barcode, name)`` rows to the
    ``Barcodes`` tab, renders label PNGs and a combined PDF.

    Returns a summary dict with ``codes``, ``png_paths`` and ``pdf_path``.
    """
    names = [n.strip() for n in products if n and n.strip()]
    if not names:
        raise BarcodeError("Enter at least one product name.")

    length = length or config.DEFAULTS["barcode_length"]
    output_dir = output_dir or config.ensure_output_dir()

    existing = sheet_client.existing_barcodes()
    codes = generate_unique_codes(len(names), length, existing)
    items = list(zip(codes, names))
    
    sheet_client.append_barcode_rows(items)

    png_paths = [render_barcode_png(code, output_dir) for code in codes]
    pdf_path = build_label_pdf(items, png_paths, output_dir)

    return {
        "codes": codes,
        "items": items,
        "png_paths": png_paths,
        "pdf_path": pdf_path,
    }