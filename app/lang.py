"""Multilingual detection and translation for Hindi, Kannada, Tamil, and Telugu."""
from __future__ import annotations

import re
from typing import Callable

from langdetect import DetectorFactory, detect

DetectorFactory.seed = 0

SUPPORTED_LANGUAGES = {
    "en": "English",
    "hi": "Hindi",
    "kn": "Kannada",
    "ta": "Tamil",
    "te": "Telugu",
}

_SCRIPT_RANGES = [
    ("hi", re.compile(r"[\u0900-\u097F]")),  # Devanagari
    ("kn", re.compile(r"[\u0C80-\u0CFF]")),  # Kannada
    ("ta", re.compile(r"[\u0B80-\u0BFF]")),  # Tamil
    ("te", re.compile(r"[\u0C00-\u0C7F]")),  # Telugu
]

TRANSLATE_TO_EN_SYSTEM = """Translate the user's groundwater question into clear English.
Rules:
- Keep all Indian state, district, block names, and all numbers/units exact and unchanged.
- Output ONLY the English translation."""

TRANSLATE_FROM_EN_SYSTEM = """Translate the following English groundwater answer into the requested target language.
Rules:
- Keep ALL numbers, percentages, decimals, units (ham/year), and proper place names/citations unchanged.
- Do NOT add or remove any numbers or facts.
- Output ONLY the translated answer."""


def detect_language(text: str) -> str:
    """Detect language code (en, hi, kn, ta, te); defaults to 'en' on short/ASCII text."""
    s = (text or "").strip()
    if not s:
        return "en"
    for code, pat in _SCRIPT_RANGES:
        if pat.search(s):
            return code
    try:
        code = detect(s)
        return code if code in SUPPORTED_LANGUAGES else "en"
    except Exception:
        return "en"


def extract_digits(text: str) -> list[str]:
    """Extract normalized numeric tokens from text for post-translation verification."""
    return [m.replace(",", "") for m in re.findall(r"\d[\d,]*(?:\.\d+)?", text or "")]


def digits_preserved(english_text: str, translated_text: str) -> bool:
    """Return True if the multiset/set of numbers in `english_text` is preserved in `translated_text`."""
    en_nums = sorted(extract_digits(english_text))
    tr_nums = sorted(extract_digits(translated_text))
    return en_nums == tr_nums


def translate_to_english(
    text: str,
    src_lang: str,
    llm_fn: Callable[[str, str], str],
) -> str:
    """Translate `text` from `src_lang` to English using `llm_fn`."""
    if src_lang == "en" or not text.strip():
        return text
    lang_name = SUPPORTED_LANGUAGES.get(src_lang, src_lang)
    prompt = f"Source language: {lang_name}\nText: {text}\nEnglish translation:"
    try:
        out = llm_fn(TRANSLATE_TO_EN_SYSTEM, prompt).strip()
        return out or text
    except Exception:
        return text


def translate_from_english(
    text: str,
    target_lang: str,
    llm_fn: Callable[[str, str], str],
) -> tuple[str, bool, list[str]]:
    """Translate verified English `text` to `target_lang`, verifying digits are unchanged.

    Returns (final_text, digits_ok, flags).
    """
    if target_lang == "en" or not text.strip():
        return text, True, []
    lang_name = SUPPORTED_LANGUAGES.get(target_lang, target_lang)
    prompt = f"Target language: {lang_name}\nEnglish text:\n{text}\n\nTranslated text:"
    try:
        translated = llm_fn(TRANSLATE_FROM_EN_SYSTEM, prompt).strip()
        if not translated:
            return text, False, ["translation empty; kept English answer"]
        if not digits_preserved(text, translated):
            return text, False, [f"translation altered numbers for {lang_name}; kept verified English answer"]
        return translated, True, []
    except Exception as e:
        return text, False, [f"translation error ({type(e).__name__}); kept English answer"]
