"""Read-existing readiness only. No credentials read, backend probe, rescan or provision."""
from __future__ import annotations
import time
from datetime import datetime, timezone
from . import ServiceError


def timestamp(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result if result.tzinfo else None
    except (ValueError, TypeError, AttributeError):
        return None


def aggregate(gateway, connection, clock=None):
    current = (clock or (lambda: datetime.now(timezone.utc)))()
    observed_at = current.isoformat().replace("+00:00", "Z")
    generation = connection["metadata"].get("generation", 1)
    spec = connection["spec"]
    previous = {c["type"]: c for c in connection.get("status", {}).get("conditions", [])}
    conditions, checks, classes, selected = [], [], [], []

    def condition(kind, state, reason, message):
        old = previous.get(kind, {})
        transition = old.get("lastTransitionTime", observed_at) if old.get("status") == state else observed_at
        conditions.append({"type": kind, "status": state, "reason": reason, "message": message,
                           "observedGeneration": generation, "lastTransitionTime": transition})

    provisioner = spec.get("driverRef", {}).get("provisioner")
    references_ok = bool(spec.get("storageClassRefs")) and bool(provisioner)
    for reference in spec.get("storageClassRefs", [])[:8]:
        sc = gateway.storage_class(reference["name"])
        if not sc or sc.get("provisioner") != provisioner:
            references_ok = False
            continue
        meta = sc["metadata"]
        annotations = meta.get("annotations", {})
        # StorageClass does not actually guarantee PVC volumeMode/accessModes.
        # Only explicit CDI declarations are represented as Declared, never Tested.
        clone = annotations.get("cdi.harvesterhci.io/storageProfileCloneStrategy", "Unknown")
        classes.append({"name": meta["name"], "uid": meta["uid"],
                        "resourceVersion": meta.get("resourceVersion", ""), "provisioner": sc["provisioner"],
                        "volumeMode": "Unknown", "accessModes": [],
                        "cloneStrategy": clone if clone in ("copy", "snapshot", "csi-clone") else "Unknown"})
    condition("ReferencesResolved", "True" if references_ok else "False", "ExistingReferencesObserved" if references_ok else "StorageClassReferenceMismatch",
              "Existing StorageClass and provisioner references only; Secret content is not queried.")
    condition("BackendAPIReachable", "Unknown", "BackendReadAdapterNotConfigured",
              "No backend read adapter is provided; SAN connectivity is not asserted.")

    all_nodes = sorted(gateway.nodes(spec.get("nodeSelector", {})), key=lambda n: n["metadata"]["name"])
    within_limit = len(all_nodes) <= 64
    nodes = all_nodes[:64]
    fresh_all = bool(nodes) and within_limit
    ready_all = bool(nodes) and within_limit
    csi_all = bool(nodes) and within_limit
    transport_all = bool(nodes) and within_limit
    multipath_all = bool(nodes) and within_limit
    transport_unknown = False
    multipath_unknown = False
    transport = spec.get("transport")
    age_limit = spec.get("expectations", {}).get("maxReportAgeSeconds", 120)
    fc_min = spec.get("expectations", {}).get("minOnlineHBAPorts", 1)
    for node in nodes:
        name, uid = node["metadata"]["name"], node["metadata"]["uid"]
        report = gateway.report(name)
        identity_ok = bool(report and report.get("spec", {}).get("nodeRef") == {"name": name, "uid": uid}
                           and not report["metadata"].get("deletionTimestamp"))
        rs = report.get("status", {}) if identity_ok else {}
        received = timestamp(rs.get("receivedAt"))
        age = (current - received).total_seconds() if received else None
        fresh = bool(age is not None and 0 <= age <= age_limit and rs.get("collectionState") != "Unavailable")
        entry = {"name": name, "uid": uid, "fresh": fresh}
        if identity_ok:
            entry["reportRef"] = report["metadata"]["name"]
            if received:
                entry["reportObservedAt"] = rs["receivedAt"]
        selected.append(entry)
        fresh_all &= fresh
        node_ready = (not node["metadata"].get("deletionTimestamp") and
                      any(c.get("type") == "Ready" and c.get("status") == "True" for c in node.get("status", {}).get("conditions", [])))
        ready_all &= bool(node_ready)
        csi = gateway.csi_node(name)
        # CSINode may retain an old owner reference for a recreated node.
        owners = csi.get("metadata", {}).get("ownerReferences", []) if csi else []
        owner_ok = not owners or any(o.get("kind") == "Node" and o.get("uid") == uid for o in owners)
        csi_registered = bool(csi and owner_ok and any(d.get("name") == provisioner for d in csi.get("spec", {}).get("drivers", [])))
        csi_all &= csi_registered
        checks.append({"id": "CSI_REGISTRATION", "nodeName": name,
                       "result": "Passed" if csi_registered else "Failed", "reason": "CSINodeRegistered" if csi_registered else "CSINodeNotRegistered",
                       "evidenceLevel": "Observed", "observedAt": observed_at})
        if transport == "FC":
            ok = fresh and sum(p.get("portState") == "Online" for p in rs.get("fcPorts", [])) >= fc_min
            result = "Passed" if ok else ("Failed" if fresh else "Unknown")
            reason = "OnlineFCPortsObserved" if ok else ("InsufficientOnlineFCPorts" if fresh else "FreshReportRequired")
        elif transport == "iSCSI":
            # NOT an FC Online-port gate. Observed initiator is not a login/session test.
            iscsi = rs.get("iscsi", {})
            ok = fresh and iscsi.get("initiatorState") == "Observed" and bool(iscsi.get("initiatorName"))
            result = "Passed" if ok else "Unknown"
            reason = "ISCSIInitiatorObservedNotLoginTested" if ok else "ISCSIInitiatorUnknown"
        else:
            ok, result, reason = False, "Unknown", "TransportNotSupported"
        transport_all &= ok
        transport_unknown |= result == "Unknown"
        checks.append({"id": "TRANSPORT_OBSERVATION", "nodeName": name, "result": result, "reason": reason,
                       "evidenceLevel": "Observed", "observedAt": observed_at})
        mp = rs.get("multipath", {}).get("serviceState", "Unknown") if fresh else "Unknown"
        multipath_all &= mp == "Running"
        multipath_unknown |= mp in ("Unknown", "Unsupported")
        checks.append({"id": "MULTIPATH_PROCESS", "nodeName": name,
                       "result": "Passed" if mp == "Running" else ("Failed" if mp == "Stopped" else "Unknown"),
                       "reason": "ProcessObservedNotPathsVerified" if mp == "Running" else "ProcessNotObservedOrUnknown",
                       "evidenceLevel": "Observed", "observedAt": observed_at})
    condition("NodeSelectionValid", "True" if nodes and within_limit else "False", "SelectedNodesObserved" if nodes and within_limit else "NoNodesOrSelectionLimitExceeded",
              "Selection is derived from existing Nodes and includes their current UID.")
    condition("ReportsFresh", "True" if fresh_all else "False", "ServerReceivedReportsFresh" if fresh_all else "MissingStaleOrUIDMismatch",
              "Freshness uses server receipt timestamps, never agent-supplied node identity or time.")
    condition("NodesReady", "True" if ready_all else "False", "KubernetesNodeReady" if ready_all else "NodeNotReady",
              "Kubernetes Ready condition only.")
    condition("CSIRegistered", "True" if csi_all else "False", "CSINodeRegistered" if csi_all else "CSINodeNotRegistered",
              "Existing CSINode driver registration; plugin health and volume attach are not tested.")
    condition("TransportObserved", "True" if transport_all else ("Unknown" if transport_unknown else "False"),
              "ReadOnlyTransportPrerequisites" if transport_all else "TransportUnobservedOrInsufficient",
              "FC online HBA ports or iSCSI initiator observation only; sessions and SAN paths are not tested.")
    condition("MultipathProcessObserved", "True" if multipath_all else ("Unknown" if multipath_unknown else "False"),
              "ProcessObservedNotPathsVerified" if multipath_all else "ProcessNotObservedOrUnknown",
              "A running multipathd process does not prove per-volume path count or health.")
    condition("VolumePathsVerified", "Unknown", "NoVolumeOrPathProbe", "No volume path or write probe is performed.")
    read_only_ready = bool(references_ok and fresh_all and ready_all and csi_all and transport_all and multipath_all and not spec.get("paused"))
    condition("Ready", "True" if read_only_ready else "False", "ReadOnlyPrerequisitesObserved" if read_only_ready else "ReadOnlyPrerequisitesIncomplete",
              "Ready means read-only preparation only, not backend reachability, RWX attach/write, or VM live migration.")
    return {"observedGeneration": generation, "lastEvaluatedAt": observed_at, "conditions": conditions,
            "resolvedStorageClasses": classes, "selectedNodes": selected, "checks": checks}


def reconcile_connection(gateway, namespace, name, clock=None):
    connection = gateway.connection(namespace, name)
    if not connection:
        raise ServiceError(404, "ConnectionNotFound")
    return gateway.save_connection_status(connection, aggregate(gateway, connection, clock))


def main():
    from .kube import KubeGateway
    from .config import Policy
    from . import GatewayError
    policy = Policy.from_env()
    if not policy.namespaces:
        raise SystemExit("ALLOWED_NAMESPACES is required")
    gateway = KubeGateway()
    while True:
        for namespace in sorted(policy.namespaces):
            try:
                for connection in gateway.list_connections(namespace):
                    reconcile_connection(gateway, namespace, connection["metadata"]["name"])
            except GatewayError as exc:
                print(f"aggregate_upstream_status={exc.status}; retry next loop", flush=True)
            except Exception:
                print("aggregate_unavailable; retry next loop", flush=True)
        time.sleep(15)


if __name__ == "__main__":
    main()
