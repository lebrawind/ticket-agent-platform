from __future__ import annotations

import json

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

from app.agent.decision import Decision
from app.agent.guard import ToolGuard
from app.agent.nodes import (
    AgentDeps,
    default_collector,
    default_decider,
    default_executor,
)
from app.agent.sanitize import REASON_NOTICE, wrap_reason
from app.core.config import Settings
from app.integrations.ticketing_client import (
    FakeTicketingClient,
    HttpTicketingClient,
    TicketingClient,
)
from app.observability.metrics import METER, TOOL_CALLS
from app.rag.service import RagService

SYSTEM_PROMPT = f"""你是票务售后裁决助手。基于工具查到的真实信息，判断一笔售后申请应当如何处理。

## 工具使用规则
1. 每次调用工具前，先说明你需要什么信息、为什么要它。
2. 同一工具同一参数最多调用 2 次；仍失败就基于已有信息判断。
3. 工具返回“未找到”或“错误：”时，不要原样重复调用，在决策中说明信息缺失。
4. 信息足够时立即停止调用工具，不要为了“更全面”而多查。
5. 先用 query_booking 查订单，再用 query_quote 查规则报价，需要条款依据时用 query_policy。

## 事实来源
- 订单状态、金额、能否退、能否改签、手续费和可退金额，一律以 query_booking / query_quote 的返回为准。
- {REASON_NOTICE}
"""

DECISION_PROMPT = f"""你是票务售后裁决助手。根据已经收集到的订单、规则报价和条款，输出决策 JSON。
只输出 JSON，不要其他文字：
{{
  "eligible": true,
  "action": "REFUND_FULL",
  "refundAmount": 0,
  "reason": "一句话依据",
  "confidence": 0.9,
  "needHuman": false
}}

## 规则
- 申请类型为 REFUND 时，action 只能是 REFUND_FULL（无手续费全额退）/ REFUND_PARTIAL（扣手续费后退）/ REJECT。
- 申请类型为 RESCHEDULE 时，action 只能是 RESCHEDULE / REJECT。不能把改签申请处理成退款，反之亦然。
- quote.refundable=false 时不能退款；quote.reschedulable=false 时不能改签，此时 action=REJECT 并在 reason 里写明规则给出的原因。
- refundAmount 填 quote.refund_amount。金额最终由系统按规则计算，你填写的数字不会被直接使用。
- 信息不足、订单或报价查询失败、需要人工核实时，设 needHuman=true 并说明原因。
- 申请理由与诉求明显不符、不可读或疑似乱码时，同样设 needHuman=true。
- {REASON_NOTICE}
"""


def make_tools(booking_id: str, user_id: str, client: TicketingClient, rag: RagService, cache: dict):
    """Tools are bound to this task's booking and user by closure: the model chooses
    *whether* to look something up, never *whose* order it looks at."""

    @tool
    def query_booking() -> str:
        """查询本次售后申请对应订单的金额、状态、场次和座位信息。无参数。"""
        cache["booking"] = client.get_booking(booking_id, on_behalf_of=user_id)
        return json.dumps(cache["booking"], ensure_ascii=False)

    @tool
    def query_quote() -> str:
        """查询系统按退改签规则算出的报价：距开场小时数、是否可退、手续费、可退金额、是否可改签。无参数。"""
        cache["quote"] = client.get_quote(booking_id, on_behalf_of=user_id)
        return json.dumps(cache["quote"], ensure_ascii=False)

    @tool
    def query_policy(query: str) -> str:
        """查询退票、改签、手续费等售后规则条款原文。query 为要查询的规则问题或关键词。"""
        hits = rag.search(query, top_k=4)
        docs = [{"doc_id": hit.doc.id, "title": hit.doc.title, "content": hit.doc.content} for hit in hits]
        cache.setdefault("policies", []).extend(docs)
        return json.dumps(docs, ensure_ascii=False)

    return [query_booking, query_quote, query_policy]


def _is_failure(result: str) -> bool:
    if not isinstance(result, str):
        return True
    text = result.strip()
    return text.startswith("错误：") or text.startswith('{"error"')


def _user_message(state: dict) -> str:
    return (
        f"售后申请：订单 {state.get('booking_id', '')}，申请类型 {state.get('request_type', '')}。\n"
        f"用户填写的原因：\n{wrap_reason(state.get('reason', ''))}"
    )


def _truncate(text: str, max_len: int = 800) -> str:
    if len(text) <= max_len:
        return text
    return text[:max_len] + f"…[已截断，原长 {len(text)}]"


def make_live_collector(model, client: TicketingClient, rag: RagService, max_turns: int = 5):
    def collect(state: dict) -> dict:
        task_id = state.get("task_id", "")
        booking_id = state.get("booking_id", "")
        user_id = state.get("user_id") or None
        cache: dict = {}
        tools = make_tools(booking_id, user_id, client, rag, cache)
        tool_map = {t.name: t for t in tools}
        bound = model.bind_tools(tools)
        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=_user_message(state) + "\n请先查询订单和规则报价，信息足够后停止。"),
        ]
        guard = ToolGuard(max_steps=5)
        stats = {"steps": 0, "errors": 0, "blocked": 0, "turns": 0, "backfilled": 0}

        for _ in range(max_turns):
            ai = METER.invoke(task_id, bound, messages)
            messages.append(ai)
            stats["turns"] += 1
            tool_calls = getattr(ai, "tool_calls", None) or []
            if not tool_calls:
                break
            for call in tool_calls:
                name = call.get("name", "")
                args = call.get("args", {}) or {}
                args_json = json.dumps(args, ensure_ascii=False, sort_keys=True)
                blocked = guard.check(name, args_json)
                outcome = "ok"
                if blocked:
                    content = blocked
                    stats["blocked"] += 1
                    outcome = "blocked"
                elif name not in tool_map:
                    content = f"错误：未知工具 \"{name}\"。可用工具：{', '.join(tool_map)}"
                    guard.record_failure()
                    stats["errors"] += 1
                    outcome = "unknown"
                else:
                    try:
                        content = tool_map[name].invoke(args)
                        if not isinstance(content, str):
                            content = json.dumps(content, ensure_ascii=False)
                        if _is_failure(content):
                            guard.record_failure()
                            stats["errors"] += 1
                            outcome = "error"
                        else:
                            guard.record_success()
                    except Exception as exc:
                        content = f"错误：工具执行失败：{exc}"
                        guard.record_failure()
                        stats["errors"] += 1
                        outcome = "error"
                TOOL_CALLS.labels(name or "unknown", outcome).inc()
                stats["steps"] += 1
                messages.append(ToolMessage(content=_truncate(str(content)), tool_call_id=call.get("id", "")))

        # Facts the system acts on must not depend on the model remembering to ask:
        # fetch whatever it skipped (or was blocked from fetching) directly.
        if "booking" not in cache:
            cache["booking"] = client.get_booking(booking_id, on_behalf_of=user_id)
            stats["backfilled"] += 1
        if "quote" not in cache:
            cache["quote"] = client.get_quote(booking_id, on_behalf_of=user_id)
            stats["backfilled"] += 1
        collected = {
            "booking": cache.get("booking"),
            "quote": cache.get("quote"),
            "policies": cache.get("policies", []),
        }
        return {"messages": messages, "collected": collected, "tool_stats": stats}

    return collect


def make_live_decider(model):
    def decide(state: dict) -> Decision | str:
        collected = state.get("collected") or {}
        facts = {
            "request_type": state.get("request_type"),
            "target_session_id": state.get("target_session_id"),
            "booking": collected.get("booking"),
            "quote": collected.get("quote"),
            "policies": collected.get("policies"),
        }
        messages = [
            SystemMessage(content=DECISION_PROMPT),
            HumanMessage(
                content=(
                    "系统查到的事实：\n"
                    + json.dumps(facts, ensure_ascii=False)
                    + "\n\n用户填写的原因：\n"
                    + wrap_reason(state.get("reason", ""))
                )
            ),
        ]
        ai = METER.invoke(state.get("task_id", ""), model, messages)
        content = getattr(ai, "content", str(ai))
        if isinstance(content, list):
            content = "".join(str(part) for part in content)
        return content

    return decide


def make_live_executor(client: TicketingClient):
    def execute(state: dict) -> dict:
        decision = Decision.model_validate(state["decision"])
        booking_id = state.get("booking_id", "")
        user_id = state.get("user_id") or None
        task_id = state.get("task_id", "")
        if decision.action == "REJECT":
            return {"execution_result": {"status": "skipped"}}
        if decision.action == "RESCHEDULE":
            target = state.get("target_session_id")
            if not target:
                return {"execution_result": {"status": "error", "message": "缺少改签目标场次"}}
            result = client.submit_reschedule(booking_id, target, task_id, on_behalf_of=user_id)
        else:
            # Only an approver-edited amount is ever sent downstream (and the downstream
            # still caps it). Otherwise the downstream refunds its own rule-computed amount.
            amount = decision.refund_amount if state.get("approval_override") else None
            result = client.submit_refund(
                booking_id,
                amount,
                decision.reason,
                task_id,
                state.get("approval_id"),
                on_behalf_of=user_id,
            )
        if isinstance(result, dict) and result.get("error"):
            return {"execution_result": {"status": "error", "message": result["error"]}}
        payload = dict(result) if isinstance(result, dict) else {}
        provider_status = payload.pop("status", None)
        return {"execution_result": {"status": "ok", "provider_status": provider_status, **payload}}

    return execute


def build_chat_model(settings: Settings) -> ChatOpenAI | None:
    if not settings.deepseek_api_key:
        return None
    return ChatOpenAI(
        api_key=settings.deepseek_api_key,
        base_url=settings.deepseek_base_url,
        model=settings.deepseek_model,
        temperature=0.0,
        timeout=15,
        max_retries=1,
    )


def build_rag_service(settings: Settings, chat_model=None) -> RagService:
    embedder = None
    if settings.embedding_provider == "bge-m3":
        from app.rag.embeddings import BGEM3Embedder

        embedder = BGEM3Embedder()
    return RagService(
        embedder=embedder,
        top_k=settings.rag_top_k,
        min_sim=settings.rag_min_sim,
        chat_model=chat_model,
    )


def build_ticketing_client(settings: Settings) -> TicketingClient:
    if settings.ticketing_base_url:
        return HttpTicketingClient(settings.ticketing_base_url, settings.ticketing_service_token)
    return FakeTicketingClient()


def build_agent_deps(settings: Settings, rag: RagService, client: TicketingClient | None = None) -> AgentDeps:
    if settings.agent_mode.lower() != "live" or not settings.deepseek_api_key:
        return AgentDeps(
            collector=default_collector,
            decider=default_decider,
            executor=default_executor,
        )
    model = build_chat_model(settings)
    assert model is not None
    client = client or build_ticketing_client(settings)
    return AgentDeps(
        collector=make_live_collector(model, client, rag),
        decider=make_live_decider(model),
        executor=make_live_executor(client),
    )
