from __future__ import annotations
import re
from datetime import datetime, timezone
from . import GROUP, VERSION, ServiceError, GatewayError
from .auth import review_token


def singleton(extra, key):
    value = extra.get("authentication.kubernetes.io/" + key)
    if not isinstance(value, list) or len(value) != 1 or not isinstance(value[0], str) or not value[0]:
        raise ServiceError(401, "PodBoundTokenRequired")
    return value[0]


def agent_identity(gateway, token, policy):
    principal = review_token(gateway, token, policy.agent_audience)
    expected = f"system:serviceaccount:{policy.agent_namespace}:{policy.agent_service_account}"
    if principal.username != expected:
        raise ServiceError(403, "AgentNotApproved")
    pod_name = singleton(principal.extra, "pod-name")
    pod_uid = singleton(principal.extra, "pod-uid")
    node_name = singleton(principal.extra, "node-name")
    node_uid = singleton(principal.extra, "node-uid")
    pod = gateway.pod(policy.agent_namespace, pod_name)
    if not pod:
        raise ServiceError(403, "AgentNotApproved")
    meta, spec = pod["metadata"], pod.get("spec", {})
    image = policy.approved_agent_image
    if (not re.fullmatch(r"[^\s]+@sha256:[0-9a-f]{64}", image)
            or meta.get("uid") != pod_uid or meta.get("namespace") != policy.agent_namespace
            or meta.get("deletionTimestamp") or spec.get("serviceAccountName") != policy.agent_service_account
            or meta.get("labels", {}).get(policy.agent_label_key) != policy.agent_label_value
            or spec.get("nodeName") != node_name
            or pod.get("status", {}).get("phase") != "Running"
            or len(spec.get("containers", [])) != 1
            or spec["containers"][0].get("image") != image):
        raise ServiceError(403, "AgentNotApproved")
    node = gateway.node(node_name)
    if not node or node["metadata"].get("uid") != node_uid or node["metadata"].get("deletionTimestamp"):
        raise ServiceError(403, "NodeIdentityMismatch")
    # Node-bound extras are fail-closed on apiservers that do not supply them.
    return node_name, node_uid


def receive_report(gateway, token, policy, payload, clock=None):
    name, uid = agent_identity(gateway, token, policy)
    ref = {"name": name, "uid": uid}
    report = gateway.report(name)
    if report and report.get("spec", {}).get("nodeRef") != ref:
        # Immutable nodeRef: never overwrite or accept old node evidence for a replacement.
        # Delete is UID+RV guarded. A competing ingestion may return 409; client retries.
        gateway.delete_report(report)
        report = None
    if report is None:
        body = {"apiVersion": f"{GROUP}/{VERSION}", "kind": "NodeStorageReport",
                "metadata": {"name": name}, "spec": {"nodeRef": ref}}
        try:
            report = gateway.create_report(body)
        except GatewayError as exc:
            if exc.status != 409:
                raise
            report = gateway.report(name)
    if (not report or report["spec"].get("nodeRef") != ref or report["metadata"].get("deletionTimestamp")):
        raise ServiceError(409, "ReportIdentityConflict")
    # Recheck identity before status CAS in case the Node was replaced during create.
    latest_node = gateway.node(name)
    if not latest_node or latest_node["metadata"].get("uid") != uid:
        raise ServiceError(409, "NodeIdentityConflict")
    received = (clock or (lambda: datetime.now(timezone.utc)))()
    status = payload.model_dump(exclude_none=True)
    status["receivedAt"] = received.isoformat().replace("+00:00", "Z")
    status["observedGeneration"] = report["metadata"].get("generation", 1)
    status["multipath"]["devices"] = []  # Process observation is not device/path health.
    # CRD and controller use the same iscsi initiatorState/name/sessionsState.
    # Contract tests reject undeclared fields to detect concurrent schema drift.
    saved = gateway.save_report_status(report, status)
    return {"accepted": True, "receivedAt": saved["status"]["receivedAt"]}
