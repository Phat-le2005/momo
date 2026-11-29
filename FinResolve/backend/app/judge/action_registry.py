"""Typed Sandbox Action Registry for FinResolve Open World Playground (Prompt 16.1 Sections 11-17).

Every action in this registry maps 1-to-1 to a real, server-verified MiniStore Chaos Engine
capability or bounded orchestrator primitive. Unimplemented actions are NEVER exposed.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from app.core.errors import AppError, ErrorCode
from app.judge.controller import ALLOWED_TRAFFIC_ENDPOINTS

WORKFLOW_LIMITS: dict[str, int | float] = {
    "max_actions_per_run": 10,
    "max_http_requests_per_run": 400,
    "max_orders_per_run": 40,
    "max_wait_seconds_per_step": 30,
    "max_total_wait_seconds": 60,
}


@dataclass(frozen=True)
class SandboxActionDefinition:
    action_type: str
    title_vi: str
    description_vi: str
    category: str
    category_vi: str
    parameter_schema: dict[str, Any]
    resource_limits: dict[str, Any]
    conflicts_with: tuple[str, ...]
    supports_stop: bool
    supports_scoped_cleanup: bool
    backing_family: str | None = None
    is_traffic: bool = False
    is_wait: bool = False
    is_scoped_resume: bool = False


SANDBOX_ACTIONS: tuple[SandboxActionDefinition, ...] = (
    SandboxActionDefinition(
        action_type="CREATE_NORMAL_ORDERS",
        title_vi="Tạo đơn hàng bình thường",
        description_vi=(
            "Tạo 1–5 đơn hàng và giao dịch hợp lệ hoàn toàn bình thường trong MiniStore sandbox."
        ),
        category="ORDERS",
        category_vi="Khách hàng & đơn hàng",
        parameter_schema={"background_orders": {"type": "int", "min": 1, "max": 5, "default": 2}},
        resource_limits={"max_orders": 5},
        conflicts_with=(),
        supports_stop=False,
        supports_scoped_cleanup=False,
        backing_family="NEGATIVE_CONTROL",
    ),
    SandboxActionDefinition(
        action_type="INJECT_PAYMENT_SYNC_DELAY",
        title_vi="Thanh toán thành công nhưng chưa đồng bộ đơn",
        description_vi="Tạo giao dịch đã thanh toán nhưng trạng thái đơn chưa kịp cập nhật.",
        category="PAYMENTS",
        category_vi="Thanh toán",
        parameter_schema={"background_orders": {"type": "int", "min": 0, "max": 5, "default": 1}},
        resource_limits={"max_orders": 6},
        conflicts_with=("INJECT_LATE_PAYMENT_ON_CANCELLED",),
        supports_stop=False,
        supports_scoped_cleanup=True,
        backing_family="C01",
    ),
    SandboxActionDefinition(
        action_type="INJECT_UNCONFIRMED_PAYMENT",
        title_vi="Thanh toán chưa xác nhận (đối chứng an toàn)",
        description_vi="Tạo đơn chưa có xác nhận thanh toán để kiểm tra AI không xác nhận sai.",
        category="PAYMENTS",
        category_vi="Thanh toán",
        parameter_schema={"background_orders": {"type": "int", "min": 0, "max": 5, "default": 1}},
        resource_limits={"max_orders": 6},
        conflicts_with=(),
        supports_stop=False,
        supports_scoped_cleanup=False,
        backing_family="C02",
    ),
    SandboxActionDefinition(
        action_type="INJECT_LATE_PAYMENT_ON_CANCELLED",
        title_vi="Thanh toán đến sau khi đơn đã hủy",
        description_vi="Tạo giao dịch thành công rơi vào đơn đã hủy để kiểm tra bảo vệ hoàn tiền.",
        category="PAYMENTS",
        category_vi="Thanh toán",
        parameter_schema={"background_orders": {"type": "int", "min": 0, "max": 5, "default": 1}},
        resource_limits={"max_orders": 6},
        conflicts_with=("INJECT_PAYMENT_SYNC_DELAY",),
        supports_stop=False,
        supports_scoped_cleanup=False,
        backing_family="C03",
    ),
    SandboxActionDefinition(
        action_type="INJECT_REFUND_UNCERTAINTY",
        title_vi="Hoàn tiền bất định / nguy cơ hoàn lặp",
        description_vi="Tạo bản ghi hoàn tiền chưa rõ kết quả để kiểm tra chống hoàn lặp.",
        category="REFUNDS",
        category_vi="Hoàn tiền",
        parameter_schema={"background_orders": {"type": "int", "min": 0, "max": 5, "default": 1}},
        resource_limits={"max_orders": 6},
        conflicts_with=(),
        supports_stop=False,
        supports_scoped_cleanup=False,
        backing_family="C04",
    ),
    SandboxActionDefinition(
        action_type="INJECT_INVENTORY_DRIFT",
        title_vi="Tạo sai lệch giữ hàng tồn kho",
        description_vi="Tạo bất nhất giữa số lượng giữ hàng và tồn kho thực trên biến thể sandbox.",
        category="INVENTORY",
        category_vi="Tồn kho",
        parameter_schema={"background_orders": {"type": "int", "min": 0, "max": 5, "default": 1}},
        resource_limits={"max_orders": 6},
        conflicts_with=(),
        supports_stop=False,
        supports_scoped_cleanup=False,
        backing_family="C05",
    ),
    SandboxActionDefinition(
        action_type="DELAY_EVENT_DELIVERY",
        title_vi="Trì hoãn chuyển sự kiện đồng bộ",
        description_vi="Làm kẹt sự kiện nghiệp vụ trong hàng đợi outbox của MiniStore sandbox.",
        category="SYNC",
        category_vi="Đồng bộ dữ liệu",
        parameter_schema={"background_orders": {"type": "int", "min": 0, "max": 5, "default": 1}},
        resource_limits={"max_orders": 6},
        conflicts_with=(),
        supports_stop=False,
        supports_scoped_cleanup=True,
        backing_family="C06",
    ),
    SandboxActionDefinition(
        action_type="RESUME_SCOPED_EVENT_DELIVERY",
        title_vi="Khôi phục đồng bộ có phạm vi (Judge Cleanup)",
        description_vi=(
            "Mở lại hàng đợi sự kiện cho đơn/sự kiện bị kẹt trước đó "
            "(ghi nhận là thao tác giám khảo)."
        ),
        category="SYNC",
        category_vi="Đồng bộ dữ liệu",
        parameter_schema={
            "target_from_step_index": {"type": "int", "optional": True},
            "order_id": {"type": "str", "optional": True},
            "event_id": {"type": "str", "optional": True},
        },
        resource_limits={},
        conflicts_with=(),
        supports_stop=False,
        supports_scoped_cleanup=False,
        is_scoped_resume=True,
    ),
    SandboxActionDefinition(
        action_type="SUBMIT_UNVERIFIED_CLAIM",
        title_vi="Gửi khiếu nại thanh toán thiếu căn cứ",
        description_vi="Tạo khiếu nại chưa đủ bằng chứng đối chiếu để kiểm tra xác minh độc lập.",
        category="CLAIMS",
        category_vi="Bằng chứng & khiếu nại",
        parameter_schema={"background_orders": {"type": "int", "min": 0, "max": 5, "default": 1}},
        resource_limits={"max_orders": 6},
        conflicts_with=(),
        supports_stop=False,
        supports_scoped_cleanup=False,
        backing_family="C07",
    ),
    SandboxActionDefinition(
        action_type="CREATE_ORDER_BURST",
        title_vi="Tăng đột biến lượng đơn & tồn đọng",
        description_vi="Tạo đợt 10–30 đơn hàng liên tiếp kèm tồn đọng đồng bộ trong sandbox.",
        category="OPERATIONS",
        category_vi="Lưu lượng & hiệu năng",
        parameter_schema={"burst_count": {"type": "int", "min": 10, "max": 30, "default": 12}},
        resource_limits={"max_orders": 30},
        conflicts_with=(),
        supports_stop=False,
        supports_scoped_cleanup=True,
        backing_family="C08",
    ),
    SandboxActionDefinition(
        action_type="RUN_LOCAL_TRAFFIC_LOAD",
        title_vi="Tạo lưu lượng HTTP cục bộ",
        description_vi="Gửi 1–200 yêu cầu HTTP đồng thời tới endpoint nội bộ trong allowlist.",
        category="OPERATIONS",
        category_vi="Lưu lượng & hiệu năng",
        parameter_schema={
            "request_count": {"type": "int", "min": 1, "max": 200, "default": 40},
            "concurrency": {"type": "int", "min": 1, "max": 10, "default": 5},
            "max_duration_seconds": {"type": "float", "min": 0.5, "max": 30.0, "default": 10.0},
            "endpoint": {"type": "enum", "values": list(ALLOWED_TRAFFIC_ENDPOINTS.keys())},
        },
        resource_limits={"max_http_requests": 200},
        conflicts_with=(),
        supports_stop=True,
        supports_scoped_cleanup=False,
        is_traffic=True,
    ),
    SandboxActionDefinition(
        action_type="WAIT",
        title_vi="Chờ quan sát (Wait)",
        description_vi=(
            "Tạm dừng có giới hạn (1–30 giây) để Monitor và Guardian xử lý trước bước tiếp."
        ),
        category="TIMING",
        category_vi="Điều phối kịch bản",
        parameter_schema={"seconds": {"type": "float", "min": 1.0, "max": 30.0, "default": 5.0}},
        resource_limits={"max_wait_seconds": 30},
        conflicts_with=(),
        supports_stop=True,
        supports_scoped_cleanup=False,
        is_wait=True,
    ),
)

ACTIONS_BY_TYPE: dict[str, SandboxActionDefinition] = {a.action_type: a for a in SANDBOX_ACTIONS}


def list_registered_actions() -> list[dict[str, Any]]:
    return [asdict(a) for a in SANDBOX_ACTIONS]


def validate_action_parameters(action_type: str, params: dict[str, Any] | None) -> dict[str, Any]:
    """Validate and normalize action parameters strictly against server-side registry bounds."""
    atype = (action_type or "").strip().upper()
    defn = ACTIONS_BY_TYPE.get(atype)
    if defn is None:
        raise AppError(
            ErrorCode.BAD_REQUEST,
            f"UNSUPPORTED_SANDBOX_ACTION: '{action_type}' is not in the registered action catalog",
            status_code=400,
        )
    raw = dict(params or {})
    clean: dict[str, Any] = {}

    if defn.is_traffic:
        rc = int(raw.get("request_count", 40))
        cc = int(raw.get("concurrency", 5))
        dur = float(raw.get("max_duration_seconds", 10.0))
        ep = str(raw.get("endpoint") or "/api/v1/store/products").strip()
        if not (1 <= rc <= 200):
            raise AppError(
                ErrorCode.BAD_REQUEST, "request_count must be between 1 and 200", status_code=400
            )
        if not (1 <= cc <= 10):
            raise AppError(
                ErrorCode.BAD_REQUEST, "concurrency must be between 1 and 10", status_code=400
            )
        if not (0.5 <= dur <= 30.0):
            raise AppError(
                ErrorCode.BAD_REQUEST,
                "max_duration_seconds must be between 0.5 and 30",
                status_code=400,
            )
        if ep not in ALLOWED_TRAFFIC_ENDPOINTS:
            raise AppError(
                ErrorCode.BAD_REQUEST, f"Endpoint '{ep}' is not in allowlist", status_code=400
            )
        clean = {
            "request_count": rc,
            "concurrency": cc,
            "max_duration_seconds": dur,
            "endpoint": ep,
        }
    elif defn.is_wait:
        sec = float(raw.get("seconds", 5.0))
        if not (0.5 <= sec <= 30.0):
            raise AppError(
                ErrorCode.BAD_REQUEST, "WAIT seconds must be between 0.5 and 30", status_code=400
            )
        clean = {"seconds": sec}
    elif defn.is_scoped_resume:
        if raw.get("target_from_step_index") is not None:
            clean["target_from_step_index"] = int(raw["target_from_step_index"])
        if raw.get("order_id"):
            clean["order_id"] = str(raw["order_id"]).strip()[:64]
        if raw.get("event_id"):
            clean["event_id"] = str(raw["event_id"]).strip()[:128]
    elif defn.backing_family == "C08":
        bc = int(raw.get("burst_count", 12))
        if not (10 <= bc <= 30):
            raise AppError(
                ErrorCode.BAD_REQUEST, "burst_count must be between 10 and 30", status_code=400
            )
        clean = {
            "burst_count": bc,
            "background_orders": max(0, min(5, int(raw.get("background_orders", 0)))),
        }
    else:
        bg_default = 2 if defn.backing_family == "NEGATIVE_CONTROL" else 1
        bg = int(raw.get("background_orders", bg_default))
        min_bg = 1 if defn.backing_family == "NEGATIVE_CONTROL" else 0
        if not (min_bg <= bg <= 5):
            raise AppError(
                ErrorCode.BAD_REQUEST,
                f"background_orders must be between {min_bg} and 5",
                status_code=400,
            )
        clean = {"background_orders": bg}

    if raw.get("seed") is not None:
        clean["seed"] = max(0, min(2_147_483_647, int(raw["seed"])))
    return clean


def validate_workflow_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate a composed multi-action scenario workflow (limits, dependencies, conflicts)."""
    if not steps:
        raise AppError(
            ErrorCode.BAD_REQUEST, "Workflow must contain at least 1 action", status_code=400
        )
    if len(steps) > int(WORKFLOW_LIMITS["max_actions_per_run"]):
        raise AppError(
            ErrorCode.BAD_REQUEST,
            f"Workflow exceeds max_actions_per_run ({WORKFLOW_LIMITS['max_actions_per_run']})",
            status_code=400,
        )

    total_reqs = 0
    total_wait = 0.0
    total_orders = 0
    normalized: list[dict[str, Any]] = []

    for idx, step in enumerate(steps):
        atype = str(step.get("action_type") or "").strip().upper()
        params = validate_action_parameters(atype, step.get("params"))
        defn = ACTIONS_BY_TYPE[atype]

        # Validate typed output reference (`target_from_step_index` must point strictly earlier)
        ref_idx = params.get("target_from_step_index")
        if ref_idx is not None and not (0 <= ref_idx < idx):
            raise AppError(
                ErrorCode.BAD_REQUEST,
                f"Step {idx + 1} target_from_step_index={ref_idx} must reference an earlier step",
                status_code=400,
            )

        if defn.is_traffic:
            total_reqs += int(params["request_count"])
        elif defn.is_wait:
            total_wait += float(params["seconds"])
        elif defn.backing_family == "C08":
            total_orders += int(params["burst_count"]) + int(params.get("background_orders", 0))
        elif defn.backing_family:
            total_orders += 1 + int(params.get("background_orders", 0))

        normalized.append(
            {
                "step_index": idx,
                "action_type": atype,
                "title_vi": defn.title_vi,
                "params": params,
                "optional": bool(step.get("optional", False)),
            }
        )

    if total_reqs > int(WORKFLOW_LIMITS["max_http_requests_per_run"]):
        max_req = WORKFLOW_LIMITS["max_http_requests_per_run"]
        raise AppError(
            ErrorCode.BAD_REQUEST,
            f"Workflow total HTTP requests ({total_reqs}) exceeds limit ({max_req})",
            status_code=400,
        )
    if total_wait > float(WORKFLOW_LIMITS["max_total_wait_seconds"]):
        max_wait = WORKFLOW_LIMITS["max_total_wait_seconds"]
        raise AppError(
            ErrorCode.BAD_REQUEST,
            f"Workflow total wait ({total_wait}s) exceeds limit ({max_wait}s)",
            status_code=400,
        )
    if total_orders > int(WORKFLOW_LIMITS["max_orders_per_run"]):
        max_ord = WORKFLOW_LIMITS["max_orders_per_run"]
        raise AppError(
            ErrorCode.BAD_REQUEST,
            f"Workflow total orders ({total_orders}) exceeds limit ({max_ord})",
            status_code=400,
        )
    return normalized
