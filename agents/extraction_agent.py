from pathlib import Path

import pdfplumber
import pytesseract

from PIL import Image
from docx import Document
from pdf2image import convert_from_path

from schemas.invoice_state import InvoiceState


# Minimum extracted text length before considering OCR
MIN_TEXT_LENGTH = 20


def extract_pdf(file_path: str) -> tuple[str, str]:
    """
    Extract text from PDF.
    Uses OCR for pages where native text extraction is insufficient.

    Returns:
        extracted_text, extraction_method
    """

    extracted_pages = []
    methods = set()

    with pdfplumber.open(file_path) as pdf:

        for page_number, page in enumerate(pdf.pages, start=1):

            # Attempt normal PDF text extraction
            page_text = page.extract_text() or ""

            if len(page_text.strip()) >= MIN_TEXT_LENGTH:
                extracted_pages.append(page_text)
                methods.add("native")
            
            else:
                # Use OCR for scanned or image-based pages
                images = convert_from_path(
                    file_path,
                    dpi=300,
                    first_page=page_number,
                    last_page=page_number
                )

                if images:
                    ocr_text = pytesseract.image_to_string(images[0])

                    extracted_pages.append(ocr_text)
                    methods.add("ocr")

    if not methods:
        return "", "none"

    extraction_method = (
        "mixed" if len(methods) > 1 else next(iter(methods))
    )

    return "\n\n".join(extracted_pages), extraction_method


def extract_docx(file_path: str) -> str:
    """
    Extract text from DOCX paragraphs and tables.
    """

    document = Document(file_path)
    extracted_content = []

    # Extract paragraphs
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()

        if text:
            extracted_content.append(text)

    # Extract tables
    for table in document.tables:
        for row in table.rows:
            row_text = [
                cell.text.strip()
                for cell in row.cells
            ]

            extracted_content.append(" | ".join(row_text))

    return "\n".join(extracted_content)


def extract_image(file_path: str) -> str:
    """
    Extract text from image using Tesseract OCR.
    """

    image = Image.open(file_path)

    return pytesseract.image_to_string(image)


def extractor_agent(state: InvoiceState) -> dict:
    """
    Extractor Agent:
    1. Reads the existing invoice file.
    2. Identifies its format.
    3. Selects the appropriate extraction method.
    4. Uses OCR when required.
    5. Returns extracted text and extraction metadata.
    """

    file_path = state["file_path"]
    file_type = state["file_type"]

    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(
            f"Invoice file not found: {file_path}"
        )

    # Select extraction method based on file type
    try:
        if file_type == "pdf":
            extracted_text, extraction_method = extract_pdf(file_path)
        elif file_type == "docx":
            extracted_text = extract_docx(file_path)
            extraction_method = "native"
        elif file_type == "image":
            extracted_text = extract_image(file_path)
            extraction_method = "ocr"
        else:
            raise ValueError(f"Unsupported file type: {file_type}")
    except Exception as error:
        return {
            "extracted_text": "",
            "extraction_method": "failed",
            "extraction_status": "failed",
            "extraction_error": str(error),
        }

    # Check whether any text was extracted
    if not extracted_text.strip():
        return {
            "extracted_text": "",
            "extraction_method": extraction_method,
            "extraction_status": "failed"
        }

    return {
        "extracted_text": extracted_text,
        "extraction_method": extraction_method,
        "extraction_status": "success"
    }
