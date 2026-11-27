"""Request/response schemas reserved for the deferred "AI quick add" feature (Phase 6).

Not exposed by any endpoint in this release. The output schema reuses the existing note rules
(weighted text limits, category and period enums) so an AI result can never bypass them; dates the
model cannot determine stay empty and the user must confirm before anything is saved.
"""

from datetime import date
from typing import Annotated

from pydantic import Field, model_validator

from app.schemas.common import CleanStr, StrictModel
from app.schemas.note import Category, PeriodType
from app.schemas.text import ContentLimit, TitleLimit, max_weighted

AI_INPUT_TEXT_MAX = 400  # weighted units of user text sent for parsing


class NoteParseRequest(StrictModel):
    text: Annotated[CleanStr, max_weighted(AI_INPUT_TEXT_MAX, "輸入文字")] = Field(min_length=1)
    idempotency_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class NoteParseResult(StrictModel):
    title: Annotated[CleanStr, TitleLimit] = Field(min_length=1)
    content: Annotated[CleanStr, ContentLimit] = ""
    category: Category = "general"
    event_date: date | None = None
    period_enabled: bool = False
    period_type: PeriodType | None = None
    # never decided by AI: shared/private, owner, family. The preview is always private.

    @model_validator(mode="after")
    def _period_rules(self) -> "NoteParseResult":
        if self.period_enabled and (self.period_type is None or self.event_date is None):
            raise ValueError("週期提醒需要日期與週期類型")
        if not self.period_enabled and self.period_type is not None:
            raise ValueError("未啟用週期時不可設定週期類型")
        return self
