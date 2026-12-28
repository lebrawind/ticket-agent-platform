from __future__ import annotations

import json

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

from app.agent.decision import Decision, parse_decision
from app.agent.guard import ToolGuard
from app.agent.nodes import AgentDeps, default_collector, default_decider, default_executor
from app.core.config import Settings
from app.integrations.ticketing_client import FakeTicketingClient, HttpTicketingClient, TicketingClient
from app.rag.service import RagService

SYSTEM_PROMPT = """你是票务售后裁决助手。基于工具查到的真实信息，判断一笔售后申请应当如何处理。

## 工具使用规则
1. 每次调用工具前，先说明你需要什么信息、为什么要它。
2. 同一工具同一参数最多调用 2 次；仍失败就基于已有信息判断。
3. 工具返回“未找到”或“错误：”时，不要原样重复调用，在决策中说明信息缺失。
4. 信息足够时立即输出决策，不要为了“更全面”而多查。
5. 先用 query_booking 查订单，再用 query_policy 查退改签规则。

## 输出要求
信息足够时，输出且仅输出如下 JSON（不要有任何其他文字）：
{
  "eligible": true,
  "action": "REFUND_FULL",
  "refundAmount": 299,
  "reason": "一句话依据",
  "confidence": 0.9,
  "needHuman": false
}
action 只能是 REFUND_FULL / REFUND_PARTIAL / RETURN_THEN_REFUND / RESCHEDULE / REJECT 之一。
信息不足或需要人工核实时，设 needHuman=true 并说明原因。
"""

DECISION_PROMPT = """你是票务售后裁决助手。根据已经收集到的订单和规则信息，输出决策 JSON。
只输出 JSON，不要其他文字：
{
  "eligible": true,
  "action": "REFUND_FULL",
  "refundAmount": 0,
  "reason": "一句话依据",
  "confidence": 0.9,
  "needHuman": false
}
action 只能是 REFUND_FULL / REFUND_PARTIAL / RETURN_THEN_REFUND / RESCHEDULE / REJECT 之一。
信息不足或需要人工核实时，设 needHuman=true 并说明原因。
申请理由与诉求明显不符、不可读或疑似乱码时，同样设 needHuman=true。
"""


def make_tools(booking_id: str, client: TicketingClient, rag: RagService):
    @tool
    def query_booking() -> str:
        """查询本次售后申请对应订单的金额、状态、场次和座位信息。无参数。"""
        return json.dumps(client.get_booking(booking_id), ensure_ascii=False)

    @tool
    def query_policy(query: str) -> str:
        """查询退票、改签、手续费等售后规则。query 为要查询的规则问题或关键词。"""
        hits = rag.search(query, top_k=4)
        return json.dumps(
            [
                {
                    "doc_id": hit.doc.id,
                    "title": hit.doc.title,
                    "content": hit.doc.content,
                }
                for hit in hits
            ],
            ensure_ascii=False,
        )

    return [query_booking, query_policy]


def _is_failure(result: str) -> bool:
    if not isinstance(result, str):
        return True
    text = result.strip()
    return text.startswith("错误：") or text.startswith('{"error"')


def _truncate(text: str, max_len: int = 800) -> str:
    if len(text) <= max_len:
        return text
    return text[:max_len] + f"…[已截断，原长 {len(text)}]"


def make_live_collector(model, client: TicketingClient, rag: RagService, max_turns: int = 5):
    def collect(state: dict) -> dict:
        booking_id = state.get("booking_id", "")
        request_type = state.get("request_type", "")
        reason = state.get("reason", "")
        tools = make_tools(booking_id, client, rag)
        tool_map = {t.name: t for t in tools}
        bound = model.bind_tools(tools)
        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(
                content=(
                    f"售后申请：订单 {booking_id}，售后类型 {request_type}，"
                    f"用户原因：{reason}。请先查询订单和规则，再给出决策。"
                )
            ),
        ]
        guard = ToolGuard(max_steps=5)
        stats = {"steps": 0, "errors": 0, "blocked": 0, "turns": 0}
        collected = {"booking": None, "policies": []}

        for _ in range(max_turns):
            ai = bound.invoke(messages)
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
                if blocked:
                    content = blocked
                    stats["blocked"] += 1
                elif name not in tool_map:
                    content = f"错误：未知工具 \"{name}\"。可用工具：{', '.join(tool_map)}"
                    guard.record_failure()
                    stats["errors"] += 1
                else:
                    try:
                        content = tool_map[name].invoke(args)
                        if not isinstance(content, str):
                            content = json.dumps(content, ensure_ascii=False)
                        if _is_failure(content):
                            guard.record_failure()
                            stats["errors"] += 1
                        else:
                            guard.record_success()
                        if name == "query_booking":
                            try:
                                collected["booking"] = json.loads(content)
                            except Exception:
                                pass
                        elif name == "query_policy":
                            try:
                                collected["policies"].extend(json.loads(content))
                            except Exception:
                                pass
                    except Exception as exc:
                        content = f"错误：工具执行失败：{exc}"
                        guard.record_failure()
                        stats["errors"] += 1
                stats["steps"] += 1
                messages.append(ToolMessage(content=_truncate(str(content)), tool_call_id=call.get("id", "")))

        return {"messages": messages, "collected": collected, "tool_stats": stats}

    return collect


def make_live_decider(model):
    def decide(state: dict) -> Decision | str:
        payload = {
            "request_type": state.get("request_type"),
            "reason": state.get("reason"),
            "collected": state.get("collected"),
        }
        messages = [
            SystemMessage(content=DECISION_PROMPT),
            HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
        ]
        ai = model.invoke(messages)
        content = getattr(ai, "content", str(ai))
        if isinstance(content, list):
            content = "".join(str(part) for part in content)
        return content

    return decide


def make_live_executor(client: TicketingClient):
    def execute(state: dict) -> dict:
        decision = Decision.model_validate(state["decision"])
        booking_id = state.get("booking_id", "")
        if decision.action == "REJECT":
            return {"execution_result": {"status": "skipped"}}
        if decision.action == "RESCHEDULE":
            target = 2
            booking = client.get_booking(booking_id)
            if isinstance(booking, dict) and booking.get("session_id") is not None:
                target = int(booking["session_id"]) + 1
            result = client.submit_reschedule(booking_id, target, state.get("task_id", ""))
        else:
            result = client.submit_refund(
                booking_id,
                decision.refund_amount,
                decision.reason,
                state.get("task_id", ""),
                state.get("approval_id"),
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


def build_agent_deps(settings: Settings, rag: RagService) -> AgentDeps:
    if settings.agent_mode.lower() != "live" or not settings.deepseek_api_key:
        return AgentDeps(
            collector=default_collector,
            decider=default_decider,
            executor=default_executor,
        )
    model = build_chat_model(settings)
    assert model is not None
    client: TicketingClient = (
        HttpTicketingClient(settings.ticketing_base_url, settings.ticketing_service_token)
        if settings.ticketing_base_url
        else FakeTicketingClient()
    )
    return AgentDeps(
        collector=make_live_collector(model, client, rag),
        decider=make_live_decider(model),
        executor=make_live_executor(client),
    )
