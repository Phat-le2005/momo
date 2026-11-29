"""Server-owned policy demonstrations containing no payment or other live data."""

from app.knowledge.policy_lookup import PolicyContext, PolicyLookup, PolicyLookupArgs, lookup_policy

SCENARIOS = ("momo-pending", "momo-capture", "return-v1", "return-v2", "lazada-conflict")


def policy_demo_fixture(scenario: str) -> tuple[PolicyContext, PolicyLookupArgs]:
    if scenario in {"momo-pending", "momo-capture"}:
        code = 7002 if scenario == "momo-pending" else 9000
        context = PolicyContext(
            operation="PAYMENT_VERIFY",
            payment_provider="LOCAL_MOCK",
            environment="LOCAL_MOCK",
            product="PAYMENT_GATEWAY",
            reference_profile="MOMO_SIMULATION",
            facts={"result_code": code, "auto_capture": False, "flow": "TWO_STEP"},
        )
        query = f"thanh toán {code}"
    elif scenario in {"return-v1", "return-v2"}:
        context = PolicyContext(
            operation="RETURN_REVIEW",
            commerce_platform="FINSHOP_DEMO",
            product="DEMO_STANDARD_GOODS",
            environment="LOCAL_MOCK",
            reference_profile="FINSHOP_DEMO_RETURN",
            facts={
                "order_created_at": "2026-11-19" if scenario == "return-v1" else "2026-11-20",
                "delivered_at": "2026-11-21",
                "request_received_at": "2026-11-29",
                "eligible_item": True,
            },
        )
        query = "đổi trả theo ngày đặt hàng"
    elif scenario == "lazada-conflict":
        context = PolicyContext(
            operation="REFUND_REVIEW",
            commerce_platform="LAZADA",
            product="LAZADA_CHECKOUT",
            payment_provider="LOCAL_MOCK",
            environment="LOCAL_MOCK",
            reference_profile="MOMO_SIMULATION",
        )
        query = "bao lâu tiền hoàn Lazada"
    else:
        raise ValueError("Unknown policy reference scenario")
    return context, PolicyLookupArgs(query=query)


def run_policy_demo(scenario: str) -> PolicyLookup:
    context, args = policy_demo_fixture(scenario)
    return lookup_policy(context, args)
