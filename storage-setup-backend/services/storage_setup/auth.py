from __future__ import annotations
from dataclasses import dataclass, field
from typing import Protocol, Callable
from fastapi import Request
from . import ServiceError


@dataclass(frozen=True)
class Principal:
    username: str
    uid: str
    groups: tuple[str, ...] = ()
    extra: dict[str, list[str]] = field(default_factory=dict)

    @property
    def identity(self):
        # Username is part of the stable identity if an authenticator omits uid.
        return {"username": self.username, "uid": self.uid}


def review_token(gateway, token: str, audience: str) -> Principal:
    if not token or len(token) > 32768 or not audience:
        raise ServiceError(401, "AuthenticationRequired")
    review = gateway.token_review(token, audience)
    status = review.get("status", {})
    user = status.get("user", {})
    if (status.get("authenticated") is not True or audience not in status.get("audiences", [])
            or not user.get("username") or user["username"] == "system:anonymous"
            or "system:unauthenticated" in user.get("groups", [])):
        raise ServiceError(401, "AuthenticationFailed")
    if len(user["username"]) > 256:
        raise ServiceError(401, "AuthenticationFailed")
    return Principal(user["username"], user.get("uid", ""), tuple(user.get("groups", [])), user.get("extra", {}))


class UserAuthenticator(Protocol):
    def authenticate(self, request: Request, gateway, audience: str) -> Principal: ...


class KubernetesBearerAuthenticator:
    def authenticate(self, request, gateway, audience):
        auth = request.headers.get("authorization", "")
        scheme, _, token = auth.partition(" ")
        if scheme.lower() != "bearer":
            raise ServiceError(401, "AuthenticationRequired")
        # No X-User headers, token cache, credentials stored in status or logs.
        return review_token(gateway, token, audience)


class VerifiedHarvesterSessionExchange(Protocol):
    def exchange(self, request: Request, audience: str) -> str:
        """Verify the real session, CSRF/origin and audience; issue short-lived user token.
        This is an integration contract, NOT a verified Rancher/Harvester implementation.
        Never derive identity from untrusted X-User headers.
        """
        ...


class HarvesterSessionAuthenticator:
    """Example adapter: only usable after deploying a verified exchange implementation."""
    def __init__(self, exchange: VerifiedHarvesterSessionExchange):
        self.exchange = exchange

    def authenticate(self, request, gateway, audience):
        return review_token(gateway, self.exchange.exchange(request, audience), audience)


def authorize(gateway, who: Principal, verb: str, resource: str, namespace=None, name=None, group="storage.example.com", subresource=None):
    attributes = {"verb": verb, "group": group, "resource": resource}
    if namespace is not None:
        attributes["namespace"] = namespace
    if name is not None:
        attributes["name"] = name
    if subresource:
        attributes["subresource"] = subresource
    status = gateway.subject_access_review(who, attributes).get("status", {})
    if status.get("allowed") is not True or status.get("denied") is True:
        raise ServiceError(403, "AuthorizationDenied")
