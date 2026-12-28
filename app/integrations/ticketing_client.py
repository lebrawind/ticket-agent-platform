from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

import httpx


class TicketingClient(ABC):
    @abstractmethod
    def get_booking(self, booking_id: str) -> dict[str, Any]:
        raise NotImplementedError

    def get_admin_summary(self) -> dict[str, Any]:
        """Optional ops hook: downstream summary counters (service-token auth)."""
        raise NotImplementedError

    @abstractmethod
    def submit_refund(
        self,
        booking_id: str,
        amount: float,
        reason: str,
        idempotency_key: str,
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def submit_reschedule(self, booking_id: str, to_session_id: int, idempotency_key: str) -> dict[str, Any]:
        raise NotImplementedError


class FakeTicketingClient(TicketingClient):
    """In-memory ticketing service for tests and offline dev."""

    BOOKINGS = {
        "B1001": {
            "booking_id": "B1001",
            "user_id": "U1",
            "session_id": 1,
            "ticket_type_id": 1,
            "seat_id": 1,
            "quantity": 1,
            "amount": 299.0,
            "status": "PAID",
            "session_start": "2026-12-30T19:30:00",
        },
        "B1002": {
            "booking_id": "B1002",
            "user_id": "U2",
            "session_id": 1,
            "ticket_type_id": 1,
            "seat_id": 2,
            "quantity": 1,
            "amount": 899.0,
            "status": "PAID",
            "session_start": "2026-12-30T19:30:00",
        },
        "B1003": {
            "booking_id": "B1003",
            "user_id": "U3",
            "session_id": 2,
            "ticket_type_id": 2,
            "seat_id": 3,
            "quantity": 1,
            "amount": 120.0,
            "status": "USED",
            "session_start": "2026-12-20T19:30:00",
        },
    }

    def get_booking(self, booking_id: str) -> dict[str, Any]:
        booking = self.BOOKINGS.get(booking_id)
        if booking is None:
            return {"error": f"未找到订单：{booking_id}"}
        return dict(booking)

    def submit_refund(
        self,
        booking_id: str,
        amount: float,
        reason: str,
        idempotency_key: str,
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        return {
            "refund_id": f"fake-refund-{booking_id}",
            "booking_id": booking_id,
            "amount": amount,
            "reason": reason,
            "idempotency_key": idempotency_key,
            "approval_id": approval_id,
            "status": "SUCCESS",
        }

    def submit_reschedule(self, booking_id: str, to_session_id: int, idempotency_key: str) -> dict[str, Any]:
        return {
            "reschedule_id": f"fake-reschedule-{booking_id}",
            "booking_id": booking_id,
            "to_session_id": to_session_id,
            "idempotency_key": idempotency_key,
            "status": "SUCCESS",
        }

    def get_admin_summary(self) -> dict[str, Any]:
        return {
            "bookings_paid": 1,
            "refunds_count": 1,
            "sessions_count": 2,
            "outbox_failed": 0,
        }


class HttpTicketingClient(TicketingClient):
    """Real downstream client for project 2 (ticketing-backend)."""

    def __init__(self, base_url: str, service_token: str = "", timeout: float = 5.0):
        self.base_url = base_url.rstrip("/")
        self.service_token = service_token
        self.timeout = timeout

    def _headers(self, idempotency_key: str | None = None) -> dict[str, str]:
        headers = {"X-Actor": "agent"}
        if self.service_token:
            headers["X-Service-Token"] = self.service_token
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    def get_booking(self, booking_id: str) -> dict[str, Any]:
        response = httpx.get(
            f"{self.base_url}/api/v1/bookings/{booking_id}",
            headers=self._headers(),
            timeout=self.timeout,
        )
        if response.status_code >= 400:
            return {"error": f"下游订单服务返回 {response.status_code}: {response.text[:200]}"}
        return response.json()

    def submit_refund(
        self,
        booking_id: str,
        amount: float,
        reason: str,
        idempotency_key: str,
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        response = httpx.post(
            f"{self.base_url}/api/v1/bookings/{booking_id}/refund",
            json={"amount": amount, "reason": reason, "approvalId": approval_id},
            headers=self._headers(idempotency_key),
            timeout=self.timeout,
        )
        if response.status_code >= 400:
            return {"error": f"下游退款服务返回 {response.status_code}: {response.text[:200]}"}
        return response.json()

    def submit_reschedule(self, booking_id: str, to_session_id: int, idempotency_key: str) -> dict[str, Any]:
        response = httpx.post(
            f"{self.base_url}/api/v1/bookings/{booking_id}/reschedule",
            json={"to_session_id": to_session_id},
            headers=self._headers(idempotency_key),
            timeout=self.timeout,
        )
        if response.status_code >= 400:
            return {"error": f"下游改签服务返回 {response.status_code}: {response.text[:200]}"}
        return response.json()

    def get_admin_summary(self) -> dict[str, Any]:
        response = httpx.get(
            f"{self.base_url}/api/v1/admin/summary",
            headers=self._headers(),
            timeout=self.timeout,
        )
        if response.status_code >= 400:
            return {"error": f"下游管理接口返回 {response.status_code}: {response.text[:200]}"}
        return response.json()
