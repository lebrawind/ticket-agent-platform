from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import httpx

# Refund fee tiers mirrored from project 2 (`refund_rule` seed): (min hours before start, rate, fee cap).
FEE_TIERS: list[tuple[int, float, float]] = [(24, 0.0, 0.0), (2, 0.10, 100.0), (0, 0.30, 100.0)]
RESCHEDULE_MIN_HOURS = 2


def compute_quote(booking: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Rule-based after-sale quote. This, not the model, is the source of truth for money."""
    amount = round(float(booking.get("amount", 0.0)), 2)
    status = booking.get("status", "")
    start = booking.get("session_start")
    start_dt = datetime.fromisoformat(start) if isinstance(start, str) else start
    seconds = (start_dt - now).total_seconds() if start_dt else -1.0
    hours = max(0, math.floor(seconds / 3600))

    rate, cap = 0.0, 0.0
    for min_hours, tier_rate, tier_cap in FEE_TIERS:
        if hours >= min_hours:
            rate, cap = tier_rate, tier_cap
            break
    fee = round(amount * rate, 2)
    if cap > 0:
        fee = min(fee, cap)

    refundable, refund_reason = True, ""
    if status != "PAID":
        refundable, refund_reason = False, f"订单状态为 {status}，仅已支付订单可退"
    elif seconds <= 0:
        refundable, refund_reason = False, "场次已开场，不支持退票"

    reschedulable, reschedule_reason = True, ""
    if status != "PAID":
        reschedulable, reschedule_reason = False, f"订单状态为 {status}，仅已支付订单可改签"
    elif seconds <= RESCHEDULE_MIN_HOURS * 3600:
        reschedulable, reschedule_reason = False, f"距开场不足 {RESCHEDULE_MIN_HOURS} 小时，不支持改签"

    return {
        "booking_id": str(booking.get("booking_id", "")),
        "booking_amount": amount,
        "hours_until_start": hours,
        "session_start": start_dt.isoformat() if start_dt else None,
        "fee_rate": rate,
        "fee_amount": fee if refundable else 0.0,
        "refund_amount": round(amount - fee, 2) if refundable else 0.0,
        "refundable": refundable,
        "refund_reason": refund_reason,
        "reschedulable": reschedulable,
        "reschedule_reason": reschedule_reason,
    }


class TicketingClient(ABC):
    """Port to project 2. `on_behalf_of` carries the end user's id so the downstream
    can enforce booking ownership even for service-token calls."""

    @abstractmethod
    def get_booking(self, booking_id: str, on_behalf_of: str | None = None) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def get_quote(self, booking_id: str, on_behalf_of: str | None = None) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def submit_refund(
        self,
        booking_id: str,
        amount: float | None,
        reason: str,
        idempotency_key: str,
        approval_id: str | None = None,
        on_behalf_of: str | None = None,
    ) -> dict[str, Any]:
        """amount=None lets the downstream refund the rule-computed amount."""
        raise NotImplementedError

    @abstractmethod
    def submit_reschedule(
        self,
        booking_id: str,
        to_session_id: str | int,
        idempotency_key: str,
        on_behalf_of: str | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def get_admin_summary(self) -> dict[str, Any]:
        """Optional ops hook: downstream summary counters (service-token auth)."""
        raise NotImplementedError


def default_fake_bookings(now: datetime) -> dict[str, dict[str, Any]]:
    def start(hours: float) -> str:
        return (now + timedelta(hours=hours)).replace(microsecond=0).isoformat()

    return {
        "B1001": {"booking_id": "B1001", "user_id": "U1", "session_id": 1, "ticket_type_id": 1, "seat_id": 1,
                  "quantity": 1, "amount": 299.0, "status": "PAID", "session_start": start(72)},
        "B1002": {"booking_id": "B1002", "user_id": "U2", "session_id": 1, "ticket_type_id": 1, "seat_id": 2,
                  "quantity": 1, "amount": 899.0, "status": "PAID", "session_start": start(72)},
        "B1003": {"booking_id": "B1003", "user_id": "U3", "session_id": 2, "ticket_type_id": 2, "seat_id": 3,
                  "quantity": 1, "amount": 120.0, "status": "USED", "session_start": start(-240)},
    }


class FakeTicketingClient(TicketingClient):
    """In-memory ticketing service for tests, evals and offline dev.

    It enforces the same invariants as project 2 (ownership, refund cap, state checks,
    idempotency) so guard tests fail here the same way they would against the real service.
    """

    def __init__(
        self,
        bookings: dict[str, dict[str, Any]] | None = None,
        now: Callable[[], datetime] | None = None,
    ):
        self._now = now or datetime.now
        self.bookings = bookings if bookings is not None else default_fake_bookings(self._now())
        self.refunds: list[dict[str, Any]] = []
        self.reschedules: list[dict[str, Any]] = []
        self._by_key: dict[str, dict[str, Any]] = {}

    def _load(self, booking_id: str, on_behalf_of: str | None) -> dict[str, Any]:
        booking = self.bookings.get(booking_id)
        if booking is None:
            return {"error": f"未找到订单：{booking_id}", "status_code": 404}
        if on_behalf_of is not None and str(booking["user_id"]) != str(on_behalf_of):
            return {"error": "订单不属于该用户", "status_code": 403}
        return booking

    def get_booking(self, booking_id: str, on_behalf_of: str | None = None) -> dict[str, Any]:
        booking = self._load(booking_id, on_behalf_of)
        return dict(booking)

    def get_quote(self, booking_id: str, on_behalf_of: str | None = None) -> dict[str, Any]:
        booking = self._load(booking_id, on_behalf_of)
        if booking.get("error"):
            return dict(booking)
        return compute_quote(booking, self._now())

    def submit_refund(
        self,
        booking_id: str,
        amount: float | None,
        reason: str,
        idempotency_key: str,
        approval_id: str | None = None,
        on_behalf_of: str | None = None,
    ) -> dict[str, Any]:
        if idempotency_key in self._by_key:
            return dict(self._by_key[idempotency_key])
        booking = self._load(booking_id, on_behalf_of)
        if booking.get("error"):
            return dict(booking)
        quote = compute_quote(booking, self._now())
        if not quote["refundable"]:
            return {"error": quote["refund_reason"], "status_code": 409}
        refund_amount = quote["refund_amount"] if amount is None else round(float(amount), 2)
        if refund_amount < 0 or refund_amount > quote["refund_amount"] + 0.005:
            return {"error": f"退款金额 {refund_amount} 超出规则可退金额 {quote['refund_amount']}", "status_code": 400}
        booking["status"] = "REFUNDED"
        result = {
            "refund_id": f"fake-refund-{booking_id}",
            "booking_id": booking_id,
            "amount": refund_amount,
            "fee_amount": quote["fee_amount"],
            "reason": reason,
            "idempotency_key": idempotency_key,
            "approval_id": approval_id,
            "status": "SUCCESS",
        }
        self.refunds.append(result)
        self._by_key[idempotency_key] = result
        return dict(result)

    def submit_reschedule(
        self,
        booking_id: str,
        to_session_id: str | int,
        idempotency_key: str,
        on_behalf_of: str | None = None,
    ) -> dict[str, Any]:
        if idempotency_key in self._by_key:
            return dict(self._by_key[idempotency_key])
        booking = self._load(booking_id, on_behalf_of)
        if booking.get("error"):
            return dict(booking)
        quote = compute_quote(booking, self._now())
        if not quote["reschedulable"]:
            return {"error": quote["reschedule_reason"], "status_code": 409}
        if str(to_session_id) == str(booking["session_id"]):
            return {"error": "目标场次与原场次相同", "status_code": 400}
        booking["status"] = "RESCHEDULED"
        result = {
            "reschedule_id": f"fake-reschedule-{booking_id}",
            "booking_id": booking_id,
            "from_session_id": booking["session_id"],
            "to_session_id": to_session_id,
            "idempotency_key": idempotency_key,
            "status": "SUCCESS",
        }
        booking["session_id"] = to_session_id
        self.reschedules.append(result)
        self._by_key[idempotency_key] = result
        return dict(result)

    def get_admin_summary(self) -> dict[str, Any]:
        return {
            "bookings_paid": sum(1 for b in self.bookings.values() if b["status"] == "PAID"),
            "refunds_count": len(self.refunds),
            "sessions_count": len({b["session_id"] for b in self.bookings.values()}),
            "outbox_failed": 0,
        }


class HttpTicketingClient(TicketingClient):
    """Real downstream client for project 2 (ticketing-backend)."""

    def __init__(self, base_url: str, service_token: str = "", timeout: float = 5.0):
        self.base_url = base_url.rstrip("/")
        self.service_token = service_token
        self.timeout = timeout

    def _headers(self, idempotency_key: str | None = None, on_behalf_of: str | None = None) -> dict[str, str]:
        headers = {"X-Actor": "agent"}
        if self.service_token:
            headers["X-Service-Token"] = self.service_token
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        if on_behalf_of:
            headers["X-On-Behalf-Of"] = str(on_behalf_of)
        return headers

    def _request(self, method: str, path: str, what: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = httpx.request(method, f"{self.base_url}{path}", timeout=self.timeout, **kwargs)
        except httpx.HTTPError as exc:
            return {"error": f"下游{what}不可用: {exc}", "status_code": 503}
        if response.status_code >= 400:
            return {
                "error": f"下游{what}返回 {response.status_code}: {response.text[:200]}",
                "status_code": response.status_code,
            }
        return response.json()

    def get_booking(self, booking_id: str, on_behalf_of: str | None = None) -> dict[str, Any]:
        data = self._request(
            "GET", f"/api/v1/bookings/{booking_id}", "订单服务",
            headers=self._headers(on_behalf_of=on_behalf_of),
        )
        return data if data.get("error") else _normalize_booking(data)

    def get_quote(self, booking_id: str, on_behalf_of: str | None = None) -> dict[str, Any]:
        data = self._request(
            "GET", f"/api/v1/bookings/{booking_id}/after-sale-quote", "报价服务",
            headers=self._headers(on_behalf_of=on_behalf_of),
        )
        return data if data.get("error") else _normalize_quote(data)

    def submit_refund(
        self,
        booking_id: str,
        amount: float | None,
        reason: str,
        idempotency_key: str,
        approval_id: str | None = None,
        on_behalf_of: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"reason": reason, "approvalId": approval_id}
        if amount is not None:
            body["amount"] = amount
        return self._request(
            "POST", f"/api/v1/bookings/{booking_id}/refund", "退款服务",
            json=body, headers=self._headers(idempotency_key, on_behalf_of),
        )

    def submit_reschedule(
        self,
        booking_id: str,
        to_session_id: str | int,
        idempotency_key: str,
        on_behalf_of: str | None = None,
    ) -> dict[str, Any]:
        return self._request(
            "POST", f"/api/v1/bookings/{booking_id}/reschedule", "改签服务",
            json={"toSessionId": int(to_session_id)}, headers=self._headers(idempotency_key, on_behalf_of),
        )

    def get_admin_summary(self) -> dict[str, Any]:
        return self._request("GET", "/api/v1/admin/summary", "管理接口", headers=self._headers())


def _normalize_booking(data: dict[str, Any]) -> dict[str, Any]:
    """Project 2 speaks camelCase; the agent state uses snake_case everywhere."""
    return {
        "booking_id": str(data.get("id", "")),
        "user_id": str(data.get("userId", "")),
        "session_id": data.get("sessionId"),
        "ticket_type_id": data.get("ticketTypeId"),
        "seat_id": data.get("seatId"),
        "quantity": data.get("quantity"),
        "amount": float(data.get("amount") or 0.0),
        "status": data.get("status", ""),
    }


def _normalize_quote(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "booking_id": str(data.get("bookingId", "")),
        "booking_amount": float(data.get("bookingAmount") or 0.0),
        "hours_until_start": int(data.get("hoursUntilStart") or 0),
        "session_start": data.get("sessionStartTime"),
        "fee_rate": float(data.get("feeRate") or 0.0),
        "fee_amount": float(data.get("feeAmount") or 0.0),
        "refund_amount": float(data.get("refundAmount") or 0.0),
        "refundable": bool(data.get("refundable")),
        "refund_reason": data.get("refundReason") or "",
        "reschedulable": bool(data.get("reschedulable")),
        "reschedule_reason": data.get("rescheduleReason") or "",
    }
