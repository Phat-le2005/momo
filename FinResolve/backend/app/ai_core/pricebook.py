"""Dated Gemini Developer API Standard text reference prices."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from app.ai_core.gemini_types import Usage

SOURCE = "https://aistudio.google.com/docs/pricing#gemini-3.6-flash"
# UTC is the application reference boundary. Provider/account promo eligibility can vary.
PROMOTION_END = datetime(2027, 1, 1, tzinfo=UTC)
FLASH_25_RETIREMENT = datetime(2026, 12, 1, tzinfo=UTC)
REFERENCE_START = datetime(2026, 11, 30, tzinfo=UTC)


@dataclass(frozen=True)
class TextRates:
    input: Decimal
    cached_input: Decimal | None
    output: Decimal
    version: str

    def reference_cost(self, usage: Usage) -> Decimal | None:
        if usage.completeness != "COMPLETE" or (usage.cached and self.cached_input is None):
            return None
        return (
            ((usage.input or 0) - (usage.cached or 0)) * self.input
            + (usage.cached or 0) * (self.cached_input or Decimal(0))
            + ((usage.output or 0) + (usage.thinking or 0)) * self.output
        ) / 1_000_000


def standard_text_rates(model: str, at: datetime) -> TextRates | None:
    if at >= datetime(2026, 12, 2, tzinfo=UTC):
        if model == "gemini-3.1-flash-lite":
            return TextRates(
                Decimal("0.25"),
                Decimal("0.025"),
                Decimal("1.50"),
                "gemini-3.1-flash-lite-standard-2026-12-02",
            )
        if model == "gemini-3.5-flash-lite":
            return TextRates(
                Decimal("0.30"),
                Decimal("0.03"),
                Decimal("2.50"),
                "gemini-3.5-flash-lite-standard-2026-12-02",
            )
    if model == "gemini-2.5-flash" and REFERENCE_START <= at < FLASH_25_RETIREMENT:
        return TextRates(
            Decimal("0.30"),
            Decimal("0.03"),
            Decimal("2.50"),
            "gemini-2.5-flash-standard-2026-11-30",
        )
    if model != "gemini-3.6-flash" or at < REFERENCE_START:
        return None
    if at < PROMOTION_END:
        return TextRates(
            Decimal("0.75"),
            Decimal("0.075"),
            Decimal("3.75"),
            "gemini-3.6-flash-standard-2026-11-30",
        )
    return TextRates(
        Decimal("1.50"), Decimal("0.15"), Decimal("7.50"), "gemini-3.6-flash-standard-2027-01-01"
    )
