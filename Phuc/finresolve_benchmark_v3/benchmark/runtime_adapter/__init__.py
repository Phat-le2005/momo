"""FinResolve Benchmark V3.2 Product Runtime Adapter package."""

from .product_adapter import (
    RUNTIME_RESULT_CONTRACT_FIELDS,
    ProductRuntimeAdapter,
    ProductRuntimeResult,
    capture_g7_snapshot,
)

__all__ = [
    "RUNTIME_RESULT_CONTRACT_FIELDS",
    "ProductRuntimeAdapter",
    "ProductRuntimeResult",
    "capture_g7_snapshot",
]
