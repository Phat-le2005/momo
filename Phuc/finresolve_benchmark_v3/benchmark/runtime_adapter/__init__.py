"""FinResolve Benchmark V3.4.0 Product Runtime Adapter & Budget Guard."""

from .budget_guard import BudgetLimitExceededError, LiveBudgetGuard
from .product_adapter import (
    RUNTIME_RESULT_CONTRACT_FIELDS,
    ProductRuntimeAdapter,
    ProductRuntimeResult,
    capture_g7_snapshot,
)

__all__ = [
    "RUNTIME_RESULT_CONTRACT_FIELDS",
    "BudgetLimitExceededError",
    "LiveBudgetGuard",
    "ProductRuntimeAdapter",
    "ProductRuntimeResult",
    "capture_g7_snapshot",
]
