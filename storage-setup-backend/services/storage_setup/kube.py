"""In-cluster SDK only. No kubeconfig fallback, subprocess, exec, or Secret GET."""
from __future__ import annotations
from typing import Any
from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from . import GROUP, VERSION, REPORTS, CONNECTIONS, RUNS, GatewayError


class KubeGateway:
    def __init__(self, api_client=None):
        if api_client is None:
            config.load_incluster_config()  # Fail closed outside the cluster.
            api_client = client.ApiClient()
        self.api = api_client
        self.core = client.CoreV1Api(api_client)
        self.storage = client.StorageV1Api(api_client)
        self.custom = client.CustomObjectsApi(api_client)
        self.authentication = client.AuthenticationV1Api(api_client)
        self.authorization = client.AuthorizationV1Api(api_client)

    def call(self, fn, *args, missing_ok=False, **kwargs) -> Any:
        try:
            return self.api.sanitize_for_serialization(fn(*args, _request_timeout=(5, 15), **kwargs))
        except ApiException as exc:
            if missing_ok and exc.status == 404:
                return None
            raise GatewayError(exc.status or 503) from None
        except Exception:
            raise GatewayError(503) from None

    def token_review(self, token, audience):
        return self.call(self.authentication.create_token_review, {
            "apiVersion": "authentication.k8s.io/v1", "kind": "TokenReview",
            "spec": {"token": token, "audiences": [audience]}})

    def subject_access_review(self, principal, attributes):
        return self.call(self.authorization.create_subject_access_review, {
            "apiVersion": "authorization.k8s.io/v1", "kind": "SubjectAccessReview",
            "spec": {"user": principal.username, "uid": principal.uid, "groups": list(principal.groups),
                     "extra": principal.extra, "resourceAttributes": attributes}})

    def connection(self, namespace, name):
        return self.call(self.custom.get_namespaced_custom_object, GROUP, VERSION, namespace, CONNECTIONS, name, missing_ok=True)

    def list_connections(self, namespace) -> list[dict]:
        return self.call(self.custom.list_namespaced_custom_object, GROUP, VERSION, namespace, CONNECTIONS)["items"]

    def storage_class(self, name):
        return self.call(self.storage.read_storage_class, name, missing_ok=True)

    def node(self, name):
        return self.call(self.core.read_node, name, missing_ok=True)

    def nodes(self, selector) -> list[dict]:
        # Selector comes from the existing CR, never from raw HTTP query input.
        label_selector = ",".join(f"{k}={v}" for k, v in sorted(selector.items()))
        return self.call(self.core.list_node, label_selector=label_selector)["items"]

    def csi_node(self, name):
        return self.call(self.storage.read_csi_node, name, missing_ok=True)

    def pod(self, namespace, name):
        return self.call(self.core.read_namespaced_pod, name, namespace, missing_ok=True)

    def report(self, name):
        return self.call(self.custom.get_cluster_custom_object, GROUP, VERSION, REPORTS, name, missing_ok=True)

    def create_report(self, body):
        return self.call(self.custom.create_cluster_custom_object, GROUP, VERSION, REPORTS, body)

    def delete_report(self, report):
        meta = report["metadata"]
        return self.call(self.custom.delete_cluster_custom_object, GROUP, VERSION, REPORTS, meta["name"],
                         body={"apiVersion": "v1", "kind": "DeleteOptions",
                               "preconditions": {"uid": meta["uid"], "resourceVersion": meta["resourceVersion"]}})

    def save_report_status(self, report, status):
        body = {"apiVersion": f"{GROUP}/{VERSION}", "kind": "NodeStorageReport",
                "metadata": {k: report["metadata"][k] for k in ("name", "resourceVersion", "uid")},
                "spec": report["spec"], "status": status}
        return self.call(self.custom.replace_cluster_custom_object_status, GROUP, VERSION, REPORTS,
                         report["metadata"]["name"], body)

    def save_connection_status(self, connection, status):
        body = {"apiVersion": f"{GROUP}/{VERSION}", "kind": "StorageConnection",
                "metadata": {k: connection["metadata"][k] for k in ("name", "namespace", "resourceVersion", "uid")},
                "spec": connection["spec"], "status": status}
        return self.call(self.custom.replace_namespaced_custom_object_status, GROUP, VERSION,
                         connection["metadata"]["namespace"], CONNECTIONS, connection["metadata"]["name"], body)

    def get_run(self, namespace, name):
        return self.call(self.custom.get_namespaced_custom_object, GROUP, VERSION, namespace, RUNS, name, missing_ok=True)

    def list_runs(self, namespace) -> list[dict]:
        return self.call(self.custom.list_namespaced_custom_object, GROUP, VERSION, namespace, RUNS)["items"]

    def create_run(self, namespace, body):
        return self.call(self.custom.create_namespaced_custom_object, GROUP, VERSION, namespace, RUNS, body)

    def cancel_run(self, namespace, name, resource_version, annotations):
        # JSON Patch tests + annotation update are one atomic apiserver operation.
        patch = [{"op": "test", "path": "/metadata/resourceVersion", "value": resource_version},
                 {"op": "add", "path": "/metadata/annotations", "value": annotations}]
        # Generated CustomObjectsApi is merge-patch-only in the pinned SDK. Explicit
        # ApiClient JSON Patch avoids silently submitting a list as merge-patch.
        try:
            return self.call(self.api.call_api,
                             "/apis/{group}/{version}/namespaces/{namespace}/{plural}/{name}", "PATCH",
                             path_params={"group": GROUP, "version": VERSION, "namespace": namespace,
                                          "plural": RUNS, "name": name},
                             header_params={"Accept": "application/json", "Content-Type": "application/json-patch+json"},
                             body=patch, response_type="object", auth_settings=["BearerToken"],
                             _return_http_data_only=True)
        except GatewayError as exc:
            if exc.status in (409, 422):
                raise GatewayError(409) from None
            raise
