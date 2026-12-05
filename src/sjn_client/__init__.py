"""Synchronous client for the SJN platform REST API (Python 3.11+)."""

import json
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID


class SJNError(Exception):
    def __init__(self, status: int, details: dict):
        self.status = status
        self.details = details
        super().__init__(f"SJN request failed with HTTP {status}")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class SJN:
    def __init__(self, base_url: str, api_key: str, *, timeout: float = 65):
        target = urlsplit(base_url)
        if target.scheme != "https" and not (
            target.scheme == "http"
            and target.hostname in {"localhost", "127.0.0.1", "::1"}
        ):
            raise ValueError("Use HTTPS or a loopback development endpoint")
        if target.username or target.password or target.query or target.fragment:
            raise ValueError("Invalid API base URL")
        self.base_url = base_url.rstrip("/")
        self._key = api_key
        self.timeout = timeout
        self._opener = build_opener(_NoRedirect())

    def invoke(
        self,
        deployment_id: str,
        text: str,
        *,
        max_output_tokens: int = 512,
        idempotency_key: str | None = None,
    ) -> dict:
        path = f"/v1/deployments/{UUID(deployment_id)}/invoke"
        headers = {
            "Authorization": "Bearer " + self._key,
            "Content-Type": "application/json",
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        body = json.dumps(
            {"input": text, "max_output_tokens": max_output_tokens}
        ).encode()
        req = Request(self.base_url + path, data=body, headers=headers)
        try:
            with self._opener.open(req, timeout=self.timeout) as res:
                return json.load(res)
        except HTTPError as exc:
            try:
                detail = json.load(exc)
            except ValueError:
                detail = {}
            raise SJNError(exc.code, detail) from None
