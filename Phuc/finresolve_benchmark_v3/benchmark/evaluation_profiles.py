"""Explicit treatments for the PostgreSQL product campaign."""

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class EvaluationProfile:
    adaptive: bool
    gateway: bool
    routing: bool = False
    parallel: bool = False
    egcr: bool = False
    vara: bool = False
    shared_reads: bool = False
    semantic_context: bool = False
    memory: bool = False
    legacy_taskforce: bool = False

    def settings_overrides(self) -> dict[str, bool | int]:
        return {
            "adaptive_coordinator_enabled": self.adaptive,
            "agent_specialist_b1_enabled": self.adaptive,
            "gemini_gateway_enabled": self.gateway,
            "gemini_dynamic_routing_enabled": self.routing,
            "agent_parallel_tools_enabled": self.parallel,
            "adaptive_parallel_read_slots": 2 if self.parallel else 1,
            "agent_egcr_enabled": self.egcr,
            "agent_reasoning_admission_enabled": self.vara,
            "agent_shared_reads_enabled": self.shared_reads,
            "agent_semantic_context_enabled": self.semantic_context,
            "memory_shared_enabled": self.memory,
            "memory_persistent_enabled": self.memory,
        }


_routing_control = EvaluationProfile(
    adaptive=True,
    gateway=True,
    shared_reads=True,
)
_full = replace(_routing_control, routing=True, parallel=True, egcr=True, vara=True)
PROFILES = {
    "V0": EvaluationProfile(adaptive=False, gateway=False),
    "V1": EvaluationProfile(adaptive=False, gateway=True),
    "V2_LEGACY_PROBE": EvaluationProfile(
        adaptive=False, gateway=True, legacy_taskforce=True
    ),
    "V3_STATIC": _routing_control,
    "V3": replace(_routing_control, routing=True),
    "V4": replace(_routing_control, routing=True, parallel=True),
    "V5": replace(_full, vara=False),
    "V6": _full,
    "V6_NO_SHARED_READS": replace(_full, shared_reads=False),
    "V6_CONTEXT": replace(_full, semantic_context=True),
    "V6_MEMORY": replace(_full, memory=True),
}
UNSUPPORTED_PROFILES = {
    "V2": "No fixed sequential multi-role runtime with equivalent Oracle receipt coverage. "
    "V3_STATIC uses the real adaptive coordinator with one read slot.",
    "V6_NO_FAST_PATH": "No independent switch for all deterministic evidence and pre-planning "
    "paths. Disabling VARA is a different treatment.",
}
