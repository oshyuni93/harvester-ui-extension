#!/usr/bin/env python3
"""In-cluster bootstrapper for Harvester External Storage Setup (Single-Image Mode).

Runs automatically inside the Harvester apiserver pod on startup (via apply-storage-setup.sh)
using only Python + kubernetes SDK + openssl (does not require kubectl).
1. Waits for Kubernetes API availability.
2. Applies Storage Setup CRDs (StorageConnection, NodeStorageReport, StorageValidationRun).
3. Discovers this Harvester apiserver pod's immutable image@sha256:<64hex> digest.
4. Generates internal self-signed TLS CA/cert for storage-report-receiver if absent.
5. Renders and applies harvester-storage-setup-stack.yaml idempotently.
"""
from __future__ import annotations

import base64
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
from typing import Any

import yaml
from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

CRD_FILE = pathlib.Path(os.getenv("STORAGE_SETUP_CRD_FILE", "/var/lib/harvester/manifests/harvester-storage-setup-crds.yaml"))
STACK_FILE = pathlib.Path(os.getenv("STORAGE_SETUP_STACK_FILE", "/var/lib/harvester/manifests/harvester-storage-setup-stack.yaml"))
DIGEST_RE = re.compile(r"^[^\s]+@sha256:[0-9a-f]{64}$")
TAG = "[Infinitystack-StorageSetup]"


def log(msg: str) -> None:
    print(f"{TAG} {msg}", flush=True)


def normalize_image_ref(raw: str) -> str:
    value = raw.strip()
    for prefix in ("docker-pullable://", "docker://", "containerd://"):
        if value.startswith(prefix):
            value = value[len(prefix):]
    return value


def wait_for_api(core: client.CoreV1Api, retries: int = 60, interval: int = 5) -> None:
    for attempt in range(retries):
        try:
            core.list_namespace(limit=1, _request_timeout=5)
            return
        except Exception:
            if attempt == retries - 1:
                raise
            time.sleep(interval)


def discover_self_image(core: client.CoreV1Api) -> str:
    override = normalize_image_ref(os.getenv("STORAGE_SETUP_IMAGE", ""))
    if override and DIGEST_RE.fullmatch(override):
        return override

    pod_name = os.getenv("POD_NAME") or os.getenv("HOSTNAME", "")
    ns_path = pathlib.Path("/var/run/secrets/kubernetes.io/serviceaccount/namespace")
    pod_ns = os.getenv("POD_NAMESPACE") or (ns_path.read_text().strip() if ns_path.exists() else "harvester-system")

    if pod_name:
        try:
            pod = core.read_namespaced_pod(name=pod_name, namespace=pod_ns, _request_timeout=10)
            statuses = (pod.status.container_statuses if pod.status else None) or []
            ordered = sorted(statuses, key=lambda s: 0 if s.name == "apiserver" else 1)
            for st in ordered:
                candidate = normalize_image_ref(st.image_id or "")
                if DIGEST_RE.fullmatch(candidate):
                    return candidate
                candidate = normalize_image_ref(st.image or "")
                if DIGEST_RE.fullmatch(candidate):
                    return candidate
        except Exception as exc:
            log(f"Could not read own pod {pod_ns}/{pod_name}: {type(exc).__name__}")

    # Fallback: scan pods labeled app.kubernetes.io/name=harvester in pod_ns
    try:
        pods = core.list_namespaced_pod(namespace=pod_ns, label_selector="app.kubernetes.io/name=harvester", _request_timeout=10)
        for pod in pods.items:
            statuses = (pod.status.container_statuses if pod.status else None) or []
            for st in statuses:
                if st.name == "apiserver":
                    candidate = normalize_image_ref(st.image_id or "")
                    if DIGEST_RE.fullmatch(candidate):
                        return candidate
    except Exception as exc:
        log(f"Could not list harvester pods in {pod_ns}: {type(exc).__name__}")

    return ""


def apply_object(api_client: client.ApiClient, obj: dict[str, Any]) -> None:
    api_version = obj["apiVersion"]
    kind = obj["kind"]
    meta = obj["metadata"]
    name = meta["name"]
    namespace = meta.get("namespace")

    ext_api = client.ApiextensionsV1Api(api_client)
    core_api = client.CoreV1Api(api_client)
    rbac_api = client.RbacAuthorizationV1Api(api_client)
    apps_api = client.AppsV1Api(api_client)

    def create_or_patch(create_fn, patch_fn, *args, **kwargs):
        try:
            create_fn(*args, body=obj, _request_timeout=15, **kwargs)
        except ApiException as exc:
            if exc.status != 409:
                raise
            patch_fn(name, *args, body=obj, _request_timeout=15, **kwargs)

    if api_version.startswith("apiextensions.k8s.io/") and kind == "CustomResourceDefinition":
        create_or_patch(ext_api.create_custom_resource_definition, ext_api.patch_custom_resource_definition)
    elif api_version == "v1" and kind == "Namespace":
        create_or_patch(core_api.create_namespace, core_api.patch_namespace)
    elif api_version == "v1" and kind == "ServiceAccount":
        create_or_patch(core_api.create_namespaced_service_account, core_api.patch_namespaced_service_account, namespace)
    elif api_version == "v1" and kind == "Service":
        create_or_patch(core_api.create_namespaced_service, core_api.patch_namespaced_service, namespace)
    elif api_version == "v1" and kind == "ResourceQuota":
        create_or_patch(core_api.create_namespaced_resource_quota, core_api.patch_namespaced_resource_quota, namespace)
    elif api_version == "v1" and kind == "ConfigMap":
        create_or_patch(core_api.create_namespaced_config_map, core_api.patch_namespaced_config_map, namespace)
    elif api_version == "v1" and kind == "Secret":
        create_or_patch(core_api.create_namespaced_secret, core_api.patch_namespaced_secret, namespace)
    elif api_version.startswith("rbac.authorization.k8s.io/") and kind == "ClusterRole":
        create_or_patch(rbac_api.create_cluster_role, rbac_api.patch_cluster_role)
    elif api_version.startswith("rbac.authorization.k8s.io/") and kind == "ClusterRoleBinding":
        create_or_patch(rbac_api.create_cluster_role_binding, rbac_api.patch_cluster_role_binding)
    elif api_version.startswith("rbac.authorization.k8s.io/") and kind == "Role":
        create_or_patch(rbac_api.create_namespaced_role, rbac_api.patch_namespaced_role, namespace)
    elif api_version.startswith("rbac.authorization.k8s.io/") and kind == "RoleBinding":
        create_or_patch(rbac_api.create_namespaced_role_binding, rbac_api.patch_namespaced_role_binding, namespace)
    elif api_version == "apps/v1" and kind == "Deployment":
        create_or_patch(apps_api.create_namespaced_deployment, apps_api.patch_namespaced_deployment, namespace)
    elif api_version == "apps/v1" and kind == "DaemonSet":
        create_or_patch(apps_api.create_namespaced_daemon_set, apps_api.patch_namespaced_daemon_set, namespace)
    else:
        raise ValueError(f"Unsupported manifest object: {api_version} {kind}/{name}")


def ensure_internal_tls(api_client: client.ApiClient, core: client.CoreV1Api) -> None:
    has_secret = False
    has_ca = False
    try:
        core.read_namespaced_secret("storage-report-tls", "storage-system", _request_timeout=10)
        has_secret = True
    except ApiException as exc:
        if exc.status != 404:
            raise
    try:
        core.read_namespaced_config_map("storage-report-ca", "storage-system", _request_timeout=10)
        has_ca = True
    except ApiException as exc:
        if exc.status != 404:
            raise

    if has_secret and has_ca:
        return

    log("Generating internal TLS CA and certificate for storage-report-receiver...")
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = pathlib.Path(tmpdir)
        ext_cnf = tmp / "ext.cnf"
        ext_cnf.write_text(
            "[req]\n"
            "distinguished_name = dn\n"
            "req_extensions = v3_req\n"
            "prompt = no\n\n"
            "[dn]\n"
            "CN = storage-report-receiver.storage-system.svc\n\n"
            "[v3_req]\n"
            "basicConstraints = CA:FALSE\n"
            "keyUsage = digitalSignature, keyEncipherment\n"
            "extendedKeyUsage = serverAuth\n"
            "subjectAltName = DNS:storage-report-receiver,"
            "DNS:storage-report-receiver.storage-system,"
            "DNS:storage-report-receiver.storage-system.svc,"
            "DNS:storage-report-receiver.storage-system.svc.cluster.local\n"
        )
        subprocess.run(["openssl", "genrsa", "-out", str(tmp / "ca.key"), "2048"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run([
            "openssl", "req", "-x509", "-new", "-nodes",
            "-key", str(tmp / "ca.key"), "-sha256", "-days", "3650",
            "-subj", "/CN=storage-setup-internal-ca", "-out", str(tmp / "ca.crt"),
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["openssl", "genrsa", "-out", str(tmp / "tls.key"), "2048"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run([
            "openssl", "req", "-new", "-key", str(tmp / "tls.key"),
            "-out", str(tmp / "server.csr"), "-config", str(ext_cnf),
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run([
            "openssl", "x509", "-req", "-in", str(tmp / "server.csr"),
            "-CA", str(tmp / "ca.crt"), "-CAkey", str(tmp / "ca.key"),
            "-CAcreateserial", "-out", str(tmp / "tls.crt"), "-days", "3650", "-sha256",
            "-extensions", "v3_req", "-extfile", str(ext_cnf),
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        ca_crt = (tmp / "ca.crt").read_text()
        tls_crt = base64.b64encode((tmp / "tls.crt").read_bytes()).decode("ascii")
        tls_key = base64.b64encode((tmp / "tls.key").read_bytes()).decode("ascii")

        apply_object(api_client, {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {"name": "storage-report-ca", "namespace": "storage-system"},
            "data": {"ca.crt": ca_crt},
        })
        apply_object(api_client, {
            "apiVersion": "v1",
            "kind": "Secret",
            "type": "kubernetes.io/tls",
            "metadata": {"name": "storage-report-tls", "namespace": "storage-system"},
            "data": {"tls.crt": tls_crt, "tls.key": tls_key},
        })


def main() -> int:
    try:
        config.load_incluster_config()
    except Exception:
        kubeconfig = os.getenv("KUBECONFIG")
        config.load_kube_config(config_file=kubeconfig)

    api_client = client.ApiClient()
    core = client.CoreV1Api(api_client)

    log("Waiting for Kubernetes API availability...")
    wait_for_api(core)

    if not CRD_FILE.exists():
        log(f"CRD file not found: {CRD_FILE}")
        return 1

    log(f"Applying CRDs from {CRD_FILE}...")
    for doc in yaml.safe_load_all(CRD_FILE.read_text()):
        if doc:
            apply_object(api_client, doc)

    image_ref = discover_self_image(core)
    if not image_ref or not DIGEST_RE.fullmatch(image_ref):
        log("CRDs applied. Could not resolve immutable @sha256 image digest for self; skipping workload deploy.")
        return 0

    log(f"Resolved immutable image digest: {image_ref}")

    for ns in ("storage-system", "storage-validation"):
        apply_object(api_client, {
            "apiVersion": "v1",
            "kind": "Namespace",
            "metadata": {
                "name": ns,
                "labels": {"app.kubernetes.io/part-of": "harvester-storage-setup"},
            },
        })

    ensure_internal_tls(api_client, core)

    if STACK_FILE.exists():
        rendered = STACK_FILE.read_text().replace("__STORAGE_SETUP_IMAGE__", image_ref)
        log("Applying Storage Setup backend stack...")
        for doc in yaml.safe_load_all(rendered):
            if doc:
                apply_object(api_client, doc)
        log("Storage Setup backend stack applied successfully.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
