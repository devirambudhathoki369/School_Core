"""File names. Apart from common.py so that the web server can use it without the PDF libraries."""

import re


def clean_stem(text, fallback="document"):
    """A file name that is safe on every system. Nepali letters stay."""
    text = re.sub(r"[\x00-\x1f\x7f<>:\"/\\|?*]+", " ", str(text or ""))
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text[:80] or fallback
