from __future__ import annotations

import html
import re
from typing import Any

import httpx

_TAG = re.compile(r"<[^>]+>")
_TRAILING_WS = re.compile(r"(?<![ \t])[ \t]+\n")


def html_to_text(value: str | None) -> str:
    if not value:
        return ""
    text = re.sub(r"<br\s*/?>", "\n", value, flags=re.IGNORECASE)
    text = re.sub(r"</(p|div|li|h\d|tr)>", "\n", text, flags=re.IGNORECASE)
    text = _TAG.sub("", text)
    text = html.unescape(text)
    return _TRAILING_WS.sub("\n", text).strip()


class OdooError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, name: str | None = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.name = name

    @property
    def method_missing(self) -> bool:
        return (
            self.status == 404
            and "does not exist" in self.message
            and self.message.lstrip().lower().startswith("the method")
        )


class Odoo:
    def __init__(
        self,
        url: str,
        db: str,
        api_key: str,
        timeout: float = 60.0,
        transport: httpx.BaseTransport | None = None,
        user_agent: str = "ohb-bot",
    ):
        self.url = url.rstrip("/")
        self.db = db
        self.api_key = api_key
        self.user_agent = user_agent
        self.http = httpx.Client(base_url=self.url, timeout=timeout, transport=transport)
        self.uid: int | None = None
        self.partner_id: int | None = None

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"bearer {self.api_key}",
            "User-Agent": self.user_agent,
        }
        if self.db:
            headers["X-Odoo-Database"] = self.db
        return headers

    def _post(self, model: str, method: str, body: dict) -> Any:
        where = f"/json/2/{model}/{method}"
        try:
            res = self.http.post(where, json=body, headers=self._headers())
        except httpx.HTTPError as exc:
            raise OdooError(f"{where}: {type(exc).__name__}: {exc}") from exc
        try:
            data = res.json()
        except ValueError:
            data = None
        if not res.is_success:
            message = name = None
            if isinstance(data, dict):
                message, name = data.get("message"), data.get("name")
            raise OdooError(
                str(message or f"HTTP {res.status_code} from {where}"),
                status=res.status_code,
                name=name,
            )
        if data is None and res.content.strip() not in (b"null", b""):
            raise OdooError(f"non-JSON response (HTTP {res.status_code}) from {where}")
        return data

    def authenticate(self) -> int:
        try:
            ctx = self._post("res.users", "context_get", {})
        except OdooError as exc:
            raise OdooError(f"authentication with the API key failed: {exc}", exc.status) from exc
        uid = ctx.get("uid") if isinstance(ctx, dict) else None
        if not isinstance(uid, int):
            raise OdooError("context_get returned no uid")
        rows = self._post("res.users", "read", {"ids": [uid], "fields": ["partner_id"]})
        self.uid = uid
        self.partner_id = rows[0]["partner_id"][0]
        return uid

    def call(
        self,
        model: str,
        method: str,
        ids: list[int] | None = None,
        context: dict | None = None,
        **kwargs: Any,
    ) -> Any:
        if self.uid is None:
            self.authenticate()
        body: dict[str, Any] = dict(kwargs)
        if ids:
            body["ids"] = list(ids)
        if context:
            body["context"] = context
        return self._post(model, method, body)

    def search_read(
        self,
        model: str,
        domain: list,
        fields: list[str],
        limit: int = 80,
        offset: int = 0,
        order: str | None = None,
        context: dict | None = None,
    ) -> list[dict]:
        kwargs: dict[str, Any] = {"domain": domain, "fields": fields, "limit": limit}
        if offset:
            kwargs["offset"] = offset
        if order:
            kwargs["order"] = order
        return self.call(model, "search_read", context=context, **kwargs)

    def fields_get(self, model: str, fields: list[str]) -> dict:
        return self.call(model, "fields_get", allfields=fields, attributes=["type"])

    def xmlid(self, ref: str) -> int | None:
        module, name = ref.split(".", 1)
        try:
            return self.call("ir.model.data", "check_object_reference", module=module, xml_id=name)[1]
        except (OdooError, TypeError, IndexError):
            return None
