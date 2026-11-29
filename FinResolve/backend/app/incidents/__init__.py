"""Business Incident Intelligence Layer (Prompt 15.4).

Pure, deterministic read-model projection over FinResolve's authoritative monitoring,
case, evidence, approval, and recovery tables. Never creates a parallel state machine
and never fabricates unverified root causes, fraud claims, or financial losses.
"""

from app.incidents.grouping import group_business_incidents
from app.incidents.intelligence import (
    build_business_incident,
    build_executive_summary_vi,
    label_execution_certainty_vi,
    label_lifecycle_state_vi,
    label_policy_decision_vi,
    label_recovery_command_vi,
    label_recovery_state_vi,
    label_severity_vi,
    resolve_truthful_execution_state,
)
from app.incidents.taxonomy import IncidentClassification, classify_anomaly
from app.incidents.triage import TriageDecision, triage_anomaly

__all__ = [
    "IncidentClassification",
    "TriageDecision",
    "build_business_incident",
    "build_executive_summary_vi",
    "classify_anomaly",
    "group_business_incidents",
    "label_execution_certainty_vi",
    "label_lifecycle_state_vi",
    "label_policy_decision_vi",
    "label_recovery_command_vi",
    "label_recovery_state_vi",
    "label_severity_vi",
    "resolve_truthful_execution_state",
    "triage_anomaly",
]
