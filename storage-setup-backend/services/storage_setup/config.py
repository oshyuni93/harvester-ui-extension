from __future__ import annotations
from dataclasses import dataclass, field
import os


@dataclass(frozen=True)
class Policy:
    namespaces: frozenset[str] = field(default_factory=frozenset)
    storage_classes: frozenset[str] = field(default_factory=frozenset)
    user_audience: str = "storage-setup-bff"
    agent_audience: str = "storage-setup-node-report"
    agent_namespace: str = "storage-system"
    agent_service_account: str = "storage-node-agent"
    agent_label_key: str = "storage.example.com/approved-agent"
    agent_label_value: str = "true"
    approved_agent_image: str = ""  # Empty always denies ingestion; require @sha256 digest.
    enable_side_effects: bool = False
    effects_admission_enforced: bool = False
    implemented_modes: frozenset[str] = field(default_factory=lambda: frozenset({"PreflightReadOnly"}))
    max_active_runs: int = 4
    max_body_bytes: int = 16384

    @classmethod
    def from_env(cls):
        values = lambda name: frozenset(filter(None, (s.strip() for s in os.getenv(name, "").split(","))))
        return cls(namespaces=values("ALLOWED_NAMESPACES"),
                   storage_classes=values("ALLOWED_STORAGE_CLASSES"),
                   user_audience=os.getenv("USER_TOKEN_AUDIENCE", "storage-setup-bff"),
                   agent_audience=os.getenv("AGENT_TOKEN_AUDIENCE", "storage-setup-node-report"),
                   agent_namespace=os.getenv("AGENT_NAMESPACE", "storage-system"),
                   agent_service_account=os.getenv("AGENT_SERVICE_ACCOUNT", "storage-node-agent"),
                   approved_agent_image=os.getenv("APPROVED_AGENT_IMAGE", ""),
                   enable_side_effects=os.getenv("ENABLE_SIDE_EFFECTS") == "true",
                   effects_admission_enforced=os.getenv("EFFECTS_ADMISSION_ENFORCED") == "true",
                   implemented_modes=values("IMPLEMENTED_RUN_MODES") or frozenset({"PreflightReadOnly"}))
