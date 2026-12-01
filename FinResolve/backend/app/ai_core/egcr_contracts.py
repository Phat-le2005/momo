"""Closed wire vocabulary for the first EGCR reasoning protocol."""

from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

FactAlias = Annotated[str, StringConstraints(pattern=r"^f[1-8]$")]
Target = Literal["order", "payment"]
HypothesisCode = Literal["CALLBACK_RECORDED", "CALLBACK_NOT_RECORDED", "PROCESSING_UNKNOWN"]
FindingCode = Literal[
    "CALLBACK_RECEIVED", "CALLBACK_ABSENT_IN_COVERED_HISTORY", "AMOUNT_OR_CURRENCY_CONFLICT"
]
RequestCode = Literal[
    "INSPECT_DELIVERY_HISTORY",
    "INTERPRET_DELIVERY",
    "CHECK_FINANCIAL_CONFLICT",
    "INSPECT_REFUND_EXPOSURE",
]
DiagnosticRead = Literal["INSPECT_DELIVERY_HISTORY", "INSPECT_REFUND_EXPOSURE"]


@dataclass(frozen=True)
class ResidualQuestion:
    """Registered choice of one useful diagnostic, when no domain rule ranks the options."""

    key: str
    choices: tuple[DiagnosticRead, ...] = ("INSPECT_DELIVERY_HISTORY", "INSPECT_REFUND_EXPOSURE")
    version: int = 1

    def __post_init__(self) -> None:
        import re

        if (
            re.fullmatch(r"[a-z][a-z0-9_]{0,31}", self.key) is None
            or self.version < 1
            or set(self.choices) != {"INSPECT_DELIVERY_HISTORY", "INSPECT_REFUND_EXPOSURE"}
            or len(self.choices) != 2
        ):
            raise ValueError("INVALID_RESIDUAL_DIAGNOSTIC")


class HypothesisProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    code: HypothesisCode
    target: Literal["payment"]
    refs: list[FactAlias] = Field(min_length=1, max_length=4)


class FindingProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    code: FindingCode
    refs: list[FactAlias] = Field(min_length=1, max_length=4)


class DiagnosticRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    capability: RequestCode
    target: Target
    refs: list[FactAlias] = Field(min_length=1, max_length=4)


class ReasoningDelta(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1]
    hypotheses: list[HypothesisProposal] = Field(default_factory=list, max_length=3)
    findings: list[FindingProposal] = Field(default_factory=list, max_length=2)
    requests: list[DiagnosticRequest] = Field(default_factory=list, max_length=2)
    stop_reason: Literal["NEEDS_EVIDENCE", "ASSESSED", "INCONCLUSIVE"]
