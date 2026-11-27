import re
import unicodedata
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict

MONEY_RE = re.compile(r"^\d{1,16}(\.\d{1,2})?$")
RATE_RE = re.compile(r"^\d{1,3}(\.\d{1,4})?$")
CENT = Decimal("0.01")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _clean_text(v: object) -> object:
    if isinstance(v, str):
        v = unicodedata.normalize("NFC", v)
        # drop control characters except newline/tab
        v = "".join(ch for ch in v if ch in "\n\t" or unicodedata.category(ch) != "Cc")
    return v


CleanStr = Annotated[str, BeforeValidator(_clean_text)]


def _money(v: object) -> Decimal:
    if not isinstance(v, str) or not MONEY_RE.match(v.strip()):
        raise ValueError("金額必須是最多兩位小數的數字字串")
    d = Decimal(v.strip())
    if d <= 0:
        raise ValueError("金額必須大於 0")
    return d


def _rate(v: object) -> Decimal:
    if not isinstance(v, str) or not RATE_RE.match(v.strip()):
        raise ValueError("利率必須是最多四位小數的數字字串")
    d = Decimal(v.strip())
    if d < 0 or d > 100:
        raise ValueError("利率必須介於 0 到 100")
    return d


PositiveMoney = Annotated[Decimal, BeforeValidator(_money)]
RatePercent = Annotated[Decimal, BeforeValidator(_rate)]


def money_str(d: Decimal) -> str:
    return str(d.quantize(CENT))


def rate_str(d: Decimal) -> str:
    return format(d.quantize(Decimal("0.0001")).normalize(), "f")
