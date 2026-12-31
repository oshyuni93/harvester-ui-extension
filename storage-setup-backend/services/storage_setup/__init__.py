"""Authenticated, opt-in Kubernetes storage setup services; no SAN adapter."""
GROUP = "storage.example.com"
VERSION = "v1alpha1"
CONNECTIONS = "storageconnections"
RUNS = "storagevalidationruns"
REPORTS = "nodestoragereports"
PREFIX = "/api/storage-setup/v1alpha1"


class ServiceError(Exception):
    def __init__(self, status: int, code: str):
        self.status, self.code = status, code
        super().__init__(code)


class GatewayError(Exception):
    """Never includes an upstream body/token in its message."""
    def __init__(self, status: int):
        self.status = status
        super().__init__(f"upstream-status-{status}")
