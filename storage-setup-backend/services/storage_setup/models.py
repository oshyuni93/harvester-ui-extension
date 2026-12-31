from __future__ import annotations
from datetime import datetime
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator, field_validator

Name = Annotated[str, StringConstraints(min_length=1, max_length=253, pattern=r"^[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?$")]
UID = Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9._:-]+$")]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class NamedRef(StrictModel):
    name: Name


class ConnectionRef(NamedRef):
    uid: UID


class RunMetadata(StrictModel):
    generateName: Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=r"^[a-z0-9][-a-z0-9.]*-?$")]


class Effects(StrictModel):
    acknowledged: bool
    maxProvisionedBytes: int = Field(ge=0, le=10737418240)
    maxWriteBytes: int = Field(ge=0, le=1048576)


class RunSpec(StrictModel):
    connectionRef: ConnectionRef
    storageClassRef: NamedRef
    mode: Literal["PreflightReadOnly", "ProvisionAttach", "MultiNodeBlock"]
    nodeNames: list[Name] = Field(min_length=1, max_length=8)
    timeoutSeconds: int = Field(default=300, ge=30, le=1800)
    effects: Effects
    cleanupPolicy: Literal["DeleteTestResources"]
    ttlSecondsAfterFinished: int = Field(default=86400, ge=3600, le=604800)

    @model_validator(mode="after")
    def mode_guards(self):
        if len(set(self.nodeNames)) != len(self.nodeNames):
            raise ValueError("DistinctNodesRequired")
        e = self.effects
        if self.mode == "PreflightReadOnly":
            if e.acknowledged or e.maxProvisionedBytes or e.maxWriteBytes:
                raise ValueError("ReadOnlyMustHaveZeroEffects")
        else:
            if not e.acknowledged or e.maxProvisionedBytes < 1073741824 or e.maxWriteBytes < 4096:
                raise ValueError("BoundedEffectsAcknowledgementRequired")
            if self.mode == "ProvisionAttach" and len(self.nodeNames) != 1:
                raise ValueError("SingleNodeRequired")
            if self.mode == "MultiNodeBlock" and len(self.nodeNames) < 2:
                raise ValueError("MultipleNodesRequired")
        return self


class RunRequest(StrictModel):
    apiVersion: Literal["storage.example.com/v1alpha1"]
    kind: Literal["StorageValidationRun"]
    metadata: RunMetadata
    spec: RunSpec


class CancelRequest(StrictModel):
    resourceVersion: Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9._:-]+$")]


class FCPort(StrictModel):
    host: Annotated[str, StringConstraints(max_length=64, pattern=r"^host[0-9]+$")]
    portWWPN: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{16}$")]
    nodeWWNN: Annotated[str | None, Field(default=None)] = None
    portState: Literal["Online", "Offline", "Unknown"]
    speed: Annotated[str | None, Field(max_length=32)] = None

    @field_validator("nodeWWNN")
    @classmethod
    def wwnn(cls, value):
        import re
        if value is not None and not re.fullmatch(r"[0-9a-f]{16}", value):
            raise ValueError("InvalidWWNN")
        return value


class MultipathObservation(StrictModel):
    serviceState: Literal["Running", "Stopped", "Unknown", "Unsupported"]


class ISCSIObservation(StrictModel):
    initiatorState: Literal["Observed", "Unknown"] = "Unknown"
    initiatorName: Annotated[str | None, Field(min_length=1, max_length=223)] = None
    sessionsState: Literal["Unknown"] = "Unknown"

    @model_validator(mode="after")
    def valid_initiator(self):
        import re
        if self.initiatorState == "Observed":
            if not self.initiatorName or not re.fullmatch(r"(?:iqn\.|eui\.|naa\.)[A-Za-z0-9.:_-]+", self.initiatorName):
                raise ValueError("InvalidInitiator")
        elif self.initiatorName is not None:
            raise ValueError("UnknownCannotAssertInitiator")
        return self


class AgentReport(StrictModel):
    observedAt: Annotated[str, Field(max_length=64)]
    agentVersion: Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")]
    bootID: Annotated[str | None, StringConstraints(max_length=128, pattern=r"^[A-Za-z0-9-]+$")] = None
    collectionState: Literal["Complete", "Partial", "Unavailable"]
    fcPorts: list[FCPort] = Field(default_factory=list, max_length=32)
    multipath: MultipathObservation
    iscsi: ISCSIObservation = Field(default_factory=ISCSIObservation)

    @field_validator("observedAt")
    @classmethod
    def timestamp(cls, value):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("TimezoneRequired")
        return value

    @model_validator(mode="after")
    def unique_ports(self):
        if len({p.host for p in self.fcPorts}) != len(self.fcPorts):
            raise ValueError("DistinctPortsRequired")
        return self
