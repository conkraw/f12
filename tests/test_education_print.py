"""Real synthetic PDF composition preserves clinical pages and cache reuse."""
from copy import deepcopy
from datetime import datetime, timedelta
from io import BytesIO
import unittest

from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from education_print import (MAX_EDUCATION_PDF_BYTES, education_handoffs_pdf,
                             normalize_education_pdf)
from exports import handoffs_pdf
from lab_windows import EASTERN
from models import new_sheet
from pdf_cache import SessionPdfCache, cached_handoffs_pdf


NOW = datetime(2026, 12, 11, 9, tzinfo=EASTERN)
EDUCATION = "SYNTHETIC EDUCATION PAGE"


def pdf_document(pages=1, size=(612, 792)):
    output = BytesIO()
    document = canvas.Canvas(output, pagesize=size, pageCompression=1)
    document.setAuthor("Synthetic source metadata")
    for index in range(pages):
        document.drawString(36, size[1] - 50, EDUCATION + " " + str(index + 1))
        document.line(36, 36, 100, 100)
        document.showPage()
    document.save()
    return output.getvalue()


def patients():
    result = [new_sheet("R9001"), new_sheet("R9002")]
    for index, sheet in enumerate(result, 1):
        sheet["fields"]["Neurologic"] = "SYNTHETIC PATIENT BODY " + str(index)
    return result


def pages(data):
    return list(PdfReader(BytesIO(data)).pages)


class EducationPdfTests(unittest.TestCase):
    def test_normalization_preserves_vector_content_and_portrait_geometry(self):
        source = pdf_document()
        normalized = normalize_education_pdf(source)
        before, after = pages(source)[0], pages(normalized)[0]
        self.assertEqual(tuple(before.mediabox), tuple(after.mediabox))
        self.assertEqual(tuple(before.cropbox), tuple(after.cropbox))
        self.assertEqual(before.get_contents().get_data(), after.get_contents().get_data())
        self.assertIn(EDUCATION, after.extract_text())
        self.assertEqual(PdfReader(BytesIO(normalized)).metadata.author, "")

    def test_rejects_invalid_encrypted_oversize_zero_and_multiple_pages(self):
        empty = BytesIO()
        writer = PdfWriter()
        writer.write(empty)
        writer.close()
        encrypted = BytesIO()
        writer = PdfWriter()
        writer.add_page(pages(pdf_document())[0])
        writer.encrypt("synthetic-password")
        writer.write(encrypted)
        writer.close()
        for data in (b"not a PDF", b"%PDF-" + b"x" * MAX_EDUCATION_PDF_BYTES,
                     empty.getvalue(), pdf_document(2), encrypted.getvalue()):
            with self.subTest(size=len(data)):
                with self.assertRaises(ValueError):
                    normalize_education_pdf(data)

    def test_one_education_page_follows_face_page_before_selected_patients(self):
        sheets = patients()
        before = deepcopy(sheets)
        packet = education_handoffs_pdf(sheets, pdf_document(), printed_at=NOW)
        result = pages(packet)
        self.assertEqual(len(result), 4)
        self.assertIn("PICU Face Page", result[0].extract_text())
        self.assertIn(EDUCATION, result[1].extract_text())
        self.assertIn("SYNTHETIC PATIENT BODY 1", result[2].extract_text())
        self.assertIn("SYNTHETIC PATIENT BODY 2", result[3].extract_text())
        self.assertEqual(sum(EDUCATION in page.extract_text() for page in result), 1)
        self.assertEqual((float(result[1].mediabox.width), float(result[1].mediabox.height)), (612, 792))
        self.assertEqual((float(result[2].mediabox.width), float(result[2].mediabox.height)), (792, 612))
        self.assertEqual(sheets, before)
        selected = pages(education_handoffs_pdf([sheets[1]], pdf_document(), printed_at=NOW))
        self.assertEqual(len(selected), 3)
        self.assertNotIn("R9001", "\n".join(page.extract_text() for page in selected))

    def test_cached_bodies_are_reused_and_metadata_and_face_page_are_fresh(self):
        sheets = patients()
        cache = SessionPdfCache()
        first = education_handoffs_pdf(sheets, pdf_document(), pdf_cache=cache, printed_at=NOW)
        self.assertEqual(cache.stats["builds"], 2)
        later = NOW + timedelta(minutes=5)
        second = education_handoffs_pdf(sheets, pdf_document(), pdf_cache=cache, printed_at=later)
        self.assertEqual(cache.stats["builds"], 2)
        self.assertEqual(cache.stats["hits"], 2)
        self.assertNotEqual(pages(first)[0].extract_text(), pages(second)[0].extract_text())
        direct = education_handoffs_pdf(sheets, pdf_document(), printed_at=later)
        for cached_page, direct_page in zip(pages(second), pages(direct)):
            self.assertCountEqual(cached_page.extract_text().splitlines(), direct_page.extract_text().splitlines())
        self.assertEqual(cache.stats["entries"], 2)

    def test_no_selected_page_keeps_the_existing_clinical_packet_content(self):
        sheets = patients()
        actual = education_handoffs_pdf(sheets, printed_at=NOW)
        expected = handoffs_pdf(sheets, NOW)
        self.assertEqual([p.extract_text() for p in pages(actual)], [p.extract_text() for p in pages(expected)])
        cache = SessionPdfCache()
        actual = education_handoffs_pdf(sheets, pdf_cache=cache, printed_at=NOW)
        expected = cached_handoffs_pdf(sheets, cache, NOW, include_safety_cover=True)
        self.assertEqual([p.extract_text() for p in pages(actual)], [p.extract_text() for p in pages(expected)])
        self.assertEqual(len(pages(actual)), 3)

    def test_invalid_pager_fails_before_patient_cache_rendering(self):
        cache = SessionPdfCache()
        with self.assertRaises(ValueError):
            education_handoffs_pdf(patients(), pdf_document(2), pdf_cache=cache, printed_at=NOW)
        self.assertEqual(cache.stats["builds"], 0)


if __name__ == "__main__":
    unittest.main()
