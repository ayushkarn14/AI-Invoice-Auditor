from __future__ import annotations

import json
import os
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from app_config import ERP_API_BASE_URL, ERP_API_TOKEN


class ERPClientError(Exception):
    """Raised when the ERP API cannot be reached or returns an invalid result."""


class ERPClient:
    def __init__(self) -> None:
        self.base_url = ERP_API_BASE_URL.rstrip("/")

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        if not self.base_url:
            raise ERPClientError("ERP_API_BASE_URL is not configured")

        url = f"{self.base_url}{path}"
        if params:
            url = f"{url}?{urlencode(params)}"

        headers = {"Accept": "application/json"}
        token = ERP_API_TOKEN or os.getenv("ERP_API_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"

        try:
            with urlopen(Request(url, headers=headers), timeout=10) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            if exc.code == 404:
                return None
            raise ERPClientError(f"ERP API returned HTTP {exc.code}") from exc
        except (URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise ERPClientError(f"ERP API request failed: {exc}") from exc

    def find_vendor(self, vendor_name: str) -> dict[str, Any] | None:
        result = self._get("/vendors/search", {"name": vendor_name})
        if isinstance(result, list):
            return result[0] if result else None
        return result if isinstance(result, dict) else None

    def get_purchase_order(self, po_number: str) -> dict[str, Any] | None:
        result = self._get(f"/purchase-orders/{quote(po_number, safe='')}")
        return result if isinstance(result, dict) else None


erp_client = ERPClient()
