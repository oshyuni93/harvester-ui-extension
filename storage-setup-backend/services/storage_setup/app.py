from __future__ import annotations
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
import json
import re
import uuid
from fastapi import FastAPI, Request, Header
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException
from . import GROUP, VERSION, RUNS, CONNECTIONS, PREFIX, ServiceError, GatewayError
from .auth import KubernetesBearerAuthenticator, authorize
from .config import Policy
from .models import RunRequest, CancelRequest, AgentReport
from .aggregator import aggregate
from .ingestion import receive_report


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


def accepted(run, namespace):
    meta = run["metadata"]
    return {"name": meta["name"], "namespace": namespace, "uid": meta["uid"],
            "resourceVersion": meta["resourceVersion"],
            "statusURL": f"{PREFIX}/namespaces/{namespace}/validationruns/{meta['name']}"}


def sanitized_conditions(items):
    result = []
    for c in items[:32]:
        if c.get("status") not in ("True", "False", "Unknown"):
            continue
        result.append({k: c[k] for k in ("type", "status", "reason", "observedGeneration", "lastTransitionTime") if k in c} |
                      {"message": "Read-only readiness or controller-reported condition; see authorized operator diagnostics."})
    return result


def sanitized_run(run):
    # GET requires the caller's named-resource SAR. Still omit controller identities,
    # backend volumeHandles, raw annotations and arbitrary diagnostic messages.
    meta = {k: run["metadata"][k] for k in ("name", "namespace", "uid", "resourceVersion") if k in run["metadata"]}
    spec = RunRequest.model_validate({"apiVersion": f"{GROUP}/{VERSION}", "kind": "StorageValidationRun",
                                    "metadata": {"generateName": "unused-"}, "spec": run["spec"]}).spec.model_dump()
    raw = run.get("status", {})
    status = {k: raw[k] for k in ("observedGeneration", "phase", "testOutcome", "startedAt", "finishedAt", "terminalReason", "cleanupDeadlineAt") if k in raw}
    if "conditions" in raw:
        status["conditions"] = sanitized_conditions(raw["conditions"])
    if "checks" in raw:
        status["checks"] = [{k: c[k] for k in ("id", "nodeName", "result", "reason", "evidenceLevel", "observedAt") if k in c} for c in raw["checks"][:256]]
    if "cleanup" in raw:
        status["cleanup"] = {k: raw["cleanup"][k] for k in ("state", "backendDeletion", "reason", "lastAttemptAt") if k in raw["cleanup"]}
    if "cancellation" in raw:
        status["cancellation"] = {k: raw["cancellation"][k] for k in ("requested", "requestedAt", "observedAt") if k in raw["cancellation"]}
    return {"metadata": meta, "spec": spec, "status": status}


def create_app(gateway=None, policy=None, authenticator=None):
    policy = policy or Policy.from_env()
    auth = authenticator or KubernetesBearerAuthenticator()

    @asynccontextmanager
    async def lifespan(app):
        if app.state.gateway is None:
            from .kube import KubeGateway
            app.state.gateway = KubeGateway()  # In-cluster only; no fake/local production fallback.
        yield
        if gateway is None and app.state.gateway is not None:
            app.state.gateway.api.close()

    app = FastAPI(title="Storage Setup authenticated BFF", version="0.2.0", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.gateway = gateway
    app.state.policy = policy

    def error(request, status, code):
        return JSONResponse({"code": code, "message": "Request could not be completed safely.",
                             "requestId": request.state.request_id}, status_code=status,
                            headers={"X-Request-ID": request.state.request_id, "Cache-Control": "no-store"})

    @app.middleware("http")
    async def guard_body(request, call_next):
        request.state.request_id = uuid.uuid4().hex  # Never reflect arbitrary upstream X-Request-ID.
        length = request.headers.get("content-length")
        if length:
            if not length.isdecimal():
                return error(request, 400, "MalformedRequest")
            if int(length) > policy.max_body_bytes:
                return error(request, 413, "PayloadTooLarge")
        if request.headers.get("content-encoding", "identity") != "identity":
            return error(request, 415, "UnsupportedContentEncoding")
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > policy.max_body_bytes:
                return error(request, 413, "PayloadTooLarge")
        request._body = bytes(body)  # Starlette cached-request receive replays only the bounded body.
        try:
            response = await call_next(request)
        except Exception:
            return error(request, 503, "DependencyUnavailable")
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ServiceError)
    async def service_error(request, exc):
        return error(request, exc.status, exc.code)

    @app.exception_handler(GatewayError)
    async def gateway_error(request, exc):
        status, code = {409: (409, "ResourceConflict"), 422: (422, "AdmissionRejected"), 429: (429, "QuotaLimited")}.get(exc.status, (503, "DependencyUnavailable"))
        return error(request, status, code)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        # Never return FastAPI's validation 'input', request body, upstream body or token.
        return error(request, 422, "InvalidPayload")

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        code = {404: "RouteNotFound", 405: "MethodNotAllowed"}.get(exc.status_code, "InvalidRequest")
        return error(request, exc.status_code, code)

    def subject(request, namespace):
        if namespace not in policy.namespaces:
            raise ServiceError(403, "NamespaceNotAllowed")
        return auth.authenticate(request, app.state.gateway, policy.user_audience)

    def named(name):
        if len(name) > 253 or not re.fullmatch(r"[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?", name):
            raise ServiceError(400, "InvalidResourceName")

    def connection_policy(connection):
        if any(r["name"] not in policy.storage_classes for r in connection["spec"].get("storageClassRefs", [])):
            raise ServiceError(403, "StorageClassNotAllowed")

    @app.get(PREFIX + "/namespaces/{namespace}/connections/{name}/summary")
    def summary(namespace: str, name: str, request: Request):
        who = subject(request, namespace)
        named(name)
        k = app.state.gateway
        authorize(k, who, "get", CONNECTIONS, namespace, name)
        connection = k.connection(namespace, name)
        if not connection:
            raise ServiceError(404, "ConnectionNotFound")
        connection_policy(connection)
        status = aggregate(k, connection)  # GET observes only; never writes a CR status.
        meta = connection["metadata"]
        nodes = [{"name": node["name"], "fresh": node["fresh"],
                  "reportState": "Fresh" if node["fresh"] else ("Stale" if node.get("reportObservedAt") else "Unknown"),
                  "checks": [c for c in status["checks"] if c.get("nodeName") == node["name"]]}
                 for node in status["selectedNodes"]]
        return {"connection": {"apiVersion": f"{GROUP}/{VERSION}", "kind": "StorageConnection",
                               "namespace": namespace, "name": name, "uid": meta["uid"]},
                "observedGeneration": status["observedGeneration"], "conditions": sanitized_conditions(status["conditions"]),
                "nodes": nodes, "checks": status["checks"]}

    @app.post(PREFIX + "/namespaces/{namespace}/validationruns", status_code=202)
    def create_run(namespace: str, payload: RunRequest, request: Request, idempotency_key: str = Header(alias="Idempotency-Key")):
        who = subject(request, namespace)
        if not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", idempotency_key):
            raise ServiceError(400, "InvalidIdempotencyKey")
        k = app.state.gateway
        authorize(k, who, "create", RUNS, namespace)
        normalized = payload.model_dump()
        # The name depends on principal + namespace + key, NOT body. Body drift => 409.
        key_scope = {"principal": who.identity, "namespace": namespace, "key": idempotency_key}
        name = "svr-" + digest(key_scope)[:48]
        identity_hash, payload_hash = digest(who.identity), digest(normalized)
        annotations = {GROUP + "/idempotency-subject": identity_hash,
                       GROUP + "/idempotency-key-hash": digest(key_scope),
                       GROUP + "/idempotency-payload-hash": payload_hash}

        def replay(existing):
            authorize(k, who, "get", RUNS, namespace, name)
            stored = existing["metadata"].get("annotations", {})
            if any(stored.get(key) != value for key, value in annotations.items()) or digest(existing.get("spec")) != digest(normalized["spec"]):
                raise ServiceError(409, "IdempotencyConflict")
            if existing["metadata"].get("deletionTimestamp"):
                raise ServiceError(409, "RunDeleting")
            return accepted(existing, namespace)

        existing = k.get_run(namespace, name)
        if existing:
            return replay(existing)
        spec = normalized["spec"]
        mode = spec["mode"]
        if mode not in policy.implemented_modes:
            raise ServiceError(422, "ModeNotEnabledByControllerPolicy")
        if mode != "PreflightReadOnly" and (not policy.enable_side_effects or not policy.effects_admission_enforced):
            raise ServiceError(403, "SideEffectsDisabled")
        class_name = spec["storageClassRef"]["name"]
        if class_name not in policy.storage_classes:
            raise ServiceError(403, "StorageClassNotAllowed")
        conn_name = spec["connectionRef"]["name"]
        authorize(k, who, "get", CONNECTIONS, namespace, conn_name)
        authorize(k, who, "get", "storageclasses", name=class_name, group="storage.k8s.io")
        connection = k.connection(namespace, conn_name)
        if not connection:
            raise ServiceError(404, "ConnectionNotFound")
        if connection["metadata"]["uid"] != spec["connectionRef"]["uid"]:
            raise ServiceError(409, "ConnectionUIDMismatch")
        if connection["spec"].get("paused"):
            raise ServiceError(422, "ConnectionPaused")
        connection_policy(connection)
        if class_name not in {r["name"] for r in connection["spec"]["storageClassRefs"]}:
            raise ServiceError(422, "ClassOutsideConnection")
        sc = k.storage_class(class_name)
        if not sc or sc.get("provisioner") != connection["spec"]["driverRef"]["provisioner"]:
            raise ServiceError(422, "StorageClassProvisionerMismatch")
        if mode != "PreflightReadOnly":
            if (sc.get("reclaimPolicy", "Delete") != "Delete" or
                    sc["metadata"].get("annotations", {}).get(GROUP + "/validation-enabled") != "true"):
                raise ServiceError(422, "DedicatedDeleteTestClassRequired")
        for node_name in spec["nodeNames"]:
            authorize(k, who, "get", "nodes", name=node_name, group="")
            node = k.node(node_name)
            if (not node or node["metadata"].get("deletionTimestamp") or
                    not all(node["metadata"].get("labels", {}).get(key) == value for key, value in connection["spec"]["nodeSelector"].items())):
                raise ServiceError(422, "NodeOutsideConnection")
        # Advisory early quota. Race-proof concurrency must also be enforced by admission
        # and the controller; no local memory lock is claimed to serialize replicas.
        active = [r for r in k.list_runs(namespace) if r.get("status", {}).get("phase") not in ("Succeeded", "Failed", "Cancelled")
                  or r.get("status", {}).get("cleanup", {}).get("state") != "Complete"]
        if len(active) >= policy.max_active_runs:
            raise ServiceError(429, "RunQuotaLimited")
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        annotations |= {GROUP + "/requested-by": who.username, GROUP + "/requested-at": now}
        body = {"apiVersion": f"{GROUP}/{VERSION}", "kind": "StorageValidationRun",
                "metadata": {"name": name, "namespace": namespace, "annotations": annotations}, "spec": spec}
        try:
            created = k.create_run(namespace, body)
        except GatewayError as exc:
            if exc.status != 409:
                raise
            winner = k.get_run(namespace, name)
            if not winner:
                raise ServiceError(409, "IdempotencyRaceRetry")
            # Compare only persistent idempotency fields, not per-request timestamps.
            annotations = {key: annotations[key] for key in annotations if "/idempotency-" in key}
            return replay(winner)
        return accepted(created, namespace)

    @app.get(PREFIX + "/namespaces/{namespace}/validationruns/{name}")
    def get_run(namespace: str, name: str, request: Request):
        who = subject(request, namespace)
        named(name)
        k = app.state.gateway
        authorize(k, who, "get", RUNS, namespace, name)
        run = k.get_run(namespace, name)
        if not run:
            raise ServiceError(404, "RunNotFound")
        if run.get("spec", {}).get("storageClassRef", {}).get("name") not in policy.storage_classes:
            raise ServiceError(403, "StorageClassNotAllowed")
        return sanitized_run(run)

    @app.post(PREFIX + "/namespaces/{namespace}/validationruns/{name}/cancel", status_code=202)
    def cancel_run(namespace: str, name: str, payload: CancelRequest, request: Request):
        who = subject(request, namespace)
        named(name)
        k = app.state.gateway
        authorize(k, who, "get", RUNS, namespace, name)
        authorize(k, who, "patch", RUNS, namespace, name)
        run = k.get_run(namespace, name)
        if not run:
            raise ServiceError(404, "RunNotFound")
        if run["spec"]["storageClassRef"]["name"] not in policy.storage_classes:
            raise ServiceError(403, "StorageClassNotAllowed")
        if run["metadata"]["resourceVersion"] != payload.resourceVersion:
            raise ServiceError(409, "ResourceVersionConflict")
        annotations = dict(run["metadata"].get("annotations", {}))
        annotations.update({GROUP + "/cancel-requested": "true", GROUP + "/cancel-requested-by": who.username,
                            GROUP + "/cancel-requested-at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")})
        return accepted(k.cancel_run(namespace, name, payload.resourceVersion, annotations), namespace)

    @app.post(PREFIX + "/agent-reports", status_code=202)
    def agent_report(payload: AgentReport, request: Request):
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer":
            raise ServiceError(401, "AuthenticationRequired")
        return receive_report(app.state.gateway, token, policy, payload)

    return app


app = create_app()
