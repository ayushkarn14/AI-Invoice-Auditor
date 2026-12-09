
import json
import re
from typing import Any

from langdetect import detect_langs, DetectorFactory
from langdetect.lang_detect_exception import LangDetectException
from litellm import completion

from schemas.invoice_state import InvoiceState


DetectorFactory.seed = 0

TRANSLATION_MODEL = "bedrock/global.amazon.nova-2-lite-v1:0"


def detect_invoice_language(text: str) -> tuple[str, float]:

    try:
        predictions = detect_langs(text)

        if not predictions:
            return "unknown", 0.0

        # If English is the only detected language, no translation is needed.
        non_english = [
            prediction
            for prediction in predictions
            if prediction.lang != "en"
        ]

        if not non_english:
            english = next(
                (p for p in predictions if p.lang == "en"),
                predictions[0]
            )
            return "en", float(english.prob)

        # Prefer the strongest non-English candidate.
        selected = max(non_english, key=lambda p: p.prob)

        return selected.lang, float(selected.prob)

    except LangDetectException:
        return "unknown", 0.0


def translate_to_english(text: str) -> tuple[str, float]:

    response = completion(
        model=TRANSLATION_MODEL,
        messages=[
            {
                "role": "system",
                "content": """

You are a professional multilingual financial document translation assistant.

Your task is to translate the COMPLETE invoice into English.

CRITICAL REQUIREMENTS:

1. Identify and translate ALL non-English text into English, regardless
   of the source language.

2. This includes product names, item descriptions, charge descriptions,
   service descriptions, table entries, headings, and individual words.

3. An invoice may contain mostly English text with foreign-language
   content in only a few fields. Do not overlook these fields.

4. Preserve text that is already in English.

5. Do not leave any non-English phrases untranslated merely because
   they appear in an otherwise English document.

6. Preserve company names, brand names, addresses, invoice numbers,
   product codes, identification numbers, and other proper identifiers.

7. Preserve numerical values, quantities, prices, dates, currencies,
   tax rates, percentages, and totals exactly.

8. Maintain the original invoice structure, table layout, and
   line-item arrangement.

9. Do not summarize, calculate, omit, or invent information.

10. Before returning the result, review the complete translated invoice
    and ensure that all text in the output is in English only.

Return ONLY valid JSON:

{
    "translated_text": "Complete invoice translated into English",
    "confidence": 0.95
}
"""
            },
            {
                "role": "user",
                "content": text
            }
        ],
        temperature=0,
        max_tokens=4096
    )

    content = response.choices[0].message.content

    if not content:
        raise ValueError("Translation model returned an empty response.")

    # Remove optional Markdown code fences.
    content = re.sub(
        r"^```(?:json)?\s*|\s*```$",
        "",
        content.strip()
    )

    result = json.loads(content)

    translated_text = result.get("translated_text", "").strip()
    confidence = float(result.get("confidence", 0.0))

    if not translated_text:
        raise ValueError("Translation result is empty.")

    if not 0.0 <= confidence <= 1.0:
        raise ValueError("Invalid translation confidence.")

    return translated_text, confidence


def translation_agent(state: InvoiceState) -> dict[str, Any]:

    extracted_text = state.get("extracted_text", "")

    if not extracted_text or not extracted_text.strip():
        return {
            "detected_language": "unknown",
            "language_confidence": 0.0,
            "translated_text": "",
            "translation_confidence": 0.0,
            "translation_status": "failed",
            "translation_error": "No extracted text available."
        }

    language, language_confidence = detect_invoice_language(extracted_text)

    # Language detection failed.
    if language == "unknown":
        return {
            "detected_language": "unknown",
            "language_confidence": 0.0,
            "translated_text": "",
            "translation_confidence": 0.0,
            "translation_status": "review_required",
            "translation_error": "Could not reliably detect invoice language."
        }

    # Entire invoice classified as English.
    if language == "en":
        return {
            "detected_language": "en",
            "language_confidence": language_confidence,
            "translated_text": extracted_text,
            "translation_confidence": 1.0,
            "translation_status": "not_required",
            "translation_error": ""
        }

    # A non-English language was detected.
    try:
        translated_text, translation_confidence = translate_to_english(
            extracted_text
        )

        return {
            "detected_language": language,
            "language_confidence": language_confidence,
            "translated_text": translated_text,
            "translation_confidence": translation_confidence,
            "translation_status": "success",
            "translation_error": ""
        }

    except Exception as error:
        return {
            "detected_language": language,
            "language_confidence": language_confidence,
            "translated_text": "",
            "translation_confidence": 0.0,
            "translation_status": "review_required",
            "translation_error": str(error)
        }
