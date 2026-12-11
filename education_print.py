"""Validate one-page education PDFs and insert one into a clinical packet."""
from __future__ import annotations

from copy import deepcopy
from io import BytesIO
from math import isfinite

from lab_windows import display_clock


MAX_EDUCATION_PDF_BYTES = 5 * 1024 * 1024


def normalize_education_pdf(data: bytes) -> bytes:
    """Return one unencrypted vector PDF page with its original page geometry.

    Only a page is copied into a fresh document. The source document catalog
    and author metadata are not imported. Content is never rasterized,
    resized or cropped, and portrait pages remain portrait pages.
    """
    from pypdf import PdfReader, PdfWriter

    if not isinstance(data, bytes) or not data or len(data) > MAX_EDUCATION_PDF_BYTES:
        raise ValueError("Upload a PDF no larger than 5 MiB.")
    if not data.startswith(b"%PDF-"):
        raise ValueError("Upload a readable one-page PDF.")
    try:
        reader = PdfReader(BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise ValueError("Use a PDF without password protection.")
        if len(reader.pages) != 1:
            raise ValueError("An education PDF must contain exactly one page.")
        page = reader.pages[0]
        for box in (page.mediabox, page.cropbox):
            values = [float(value) for value in box]
            if not all(isfinite(value) for value in values) or box.width <= 0 or box.height <= 0:
                raise ValueError("The education PDF has invalid page dimensions.")
        writer = PdfWriter()
        output = BytesIO()
        try:
            writer.add_page(page, excluded_keys=("/AA", "/Metadata"))
            writer.add_metadata({"/Title": "PICU education", "/Author": ""})
            writer.write(output)
        finally:
            writer.close()
    except ValueError:
        raise
    except Exception:
        raise ValueError("Upload a readable one-page PDF.") from None
    normalized = output.getvalue()
    if len(normalized) > MAX_EDUCATION_PDF_BYTES:
        raise ValueError("The normalized education PDF exceeds 5 MiB.")
    return normalized


# Both names return validated normalized bytes, never a page-count-only result.
validate_education_pdf = normalize_education_pdf


def education_handoffs_pdf(sheets, education_pdf=None, *, pdf_cache=None,
                           printed_at=None, target_pages=1, save_statuses=None,
                           on_progress=None, on_report=None) -> bytes:
    """Fresh face page, zero or one education page, then selected patient pages.

    Selection, leases, cooldown receipts and final archive checks belong to the
    caller. Preparing or composing this PDF has no education-history effects.
    Patient cache entries contain only the existing clinical body PDFs.
    """
    from pypdf import PdfReader, PdfWriter
    from exports import handoffs_pdf
    from pdf_cache import cached_handoffs_pdf
    from safety_cover_render import safety_cover_pdf

    snapshot, statuses = deepcopy(sheets), deepcopy(save_statuses)
    with display_clock(printed_at) as instant:
        if education_pdf is None:
            if pdf_cache is not None:
                return cached_handoffs_pdf(snapshot, pdf_cache, instant, target_pages=target_pages,
                                           save_statuses=statuses, on_progress=on_progress,
                                           on_report=on_report, include_safety_cover=True)
            return handoffs_pdf(snapshot, instant, target_pages=target_pages,
                                save_statuses=statuses, include_safety_cover=True)
        education = normalize_education_pdf(education_pdf)

        def progress(completed, total, stage):
            # The final page merge has to finish before reporting completion.
            if stage != "complete" and callable(on_progress):
                try:
                    on_progress(completed, total, stage)
                except Exception:
                    pass

        if pdf_cache is not None:
            patients = cached_handoffs_pdf(snapshot, pdf_cache, instant, target_pages=target_pages,
                                           save_statuses=statuses, on_progress=progress,
                                           on_report=on_report, include_safety_cover=False)
        else:
            patients = handoffs_pdf(snapshot, instant, target_pages=target_pages,
                                    save_statuses=statuses, include_safety_cover=False)
        cover = safety_cover_pdf(snapshot, instant)
        output = BytesIO()
        writer = PdfWriter()
        try:
            for document in (cover, education, patients):
                reader = PdfReader(BytesIO(document))
                for page in reader.pages:
                    writer.add_page(page)
            if pdf_cache is not None and pdf_cache.closed:
                raise ValueError("This print session was cleared. Prepare a new download.")
            writer.add_metadata({"/Title": "PICU handoffs", "/Author": ""})
            writer.write(output)
            if pdf_cache is not None and pdf_cache.closed:
                raise ValueError("This print session was cleared. Prepare a new download.")
        finally:
            writer.close()
        if callable(on_progress):
            try:
                on_progress(len(snapshot), len(snapshot), "complete")
            except Exception:
                pass
        return output.getvalue()
