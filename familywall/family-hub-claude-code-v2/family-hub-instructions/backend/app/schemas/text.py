"""Weighted text length (Enhancement SPEC v0.5 §3). Mirrored by frontend src/utils/textLimit.ts.

ASCII code point = 1 unit, any other Unicode code point = 2 units. Spaces and line breaks count.
Applied after CleanStr (NFC + control-character removal) and whitespace stripping.
"""

from pydantic import AfterValidator

NOTE_TITLE_MAX = 40
NOTE_CONTENT_MAX = 200


def weighted_len(text: str) -> int:
    return sum(1 if ord(ch) < 0x80 else 2 for ch in text)


def max_weighted(limit: int, label: str) -> AfterValidator:
    def check(v: str) -> str:
        n = weighted_len(v)
        if n > limit:
            raise ValueError(f"{label}超過上限（{n}/{limit}，英數字計 1、其他字元計 2）")
        return v

    return AfterValidator(check)


# Annotated metadata: use as Annotated[CleanStr, TitleLimit]
TitleLimit = max_weighted(NOTE_TITLE_MAX, "標題")
ContentLimit = max_weighted(NOTE_CONTENT_MAX, "內容")
