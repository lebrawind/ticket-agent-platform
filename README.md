# ticket-agent-platform

票务售后 Agent 平台（项目1）：FastAPI + LangGraph StateGraph + 持久化 checkpointer + HITL 审批 + 审计轨迹（本地默认 SQLite，生产可切 Postgres）。

## 本地开发

前置：Python 3.11+；本地默认不需要 Docker/Postgres（SQLite 文件存储）。

```bash
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
copy .env.example .env
# 编辑 .env 填入 DEEPSEEK_API_KEY
uvicorn app.main:app --reload
```

- Health: <http://localhost:8000/health>
- Docs: <http://localhost:8000/docs>

## 当前接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/after-sales` | 提交售后任务；高风险返回 `PENDING_APPROVAL` 与 `approval_id` |
| GET | `/api/v1/after-sales/{id}` | 任务详情（决策、风险原因、审批单） |
| GET | `/api/v1/tasks?status=&page=&page_size=` | 任务列表 |
| GET | `/api/v1/after-sales/{id}/audit` | 状态审计轨迹 |
| GET | `/api/v1/approvals?status=PENDING` | 待审批列表 |
| POST | `/api/v1/approvals/{id}/decide` | 审批三态：`APPROVE` / `REJECT` / `MODIFY` |
| POST/GET | `/api/v1/ask` | RAG 问答（带 sources / 引用校验 / 证据门控） |
| POST | `/api/v1/ask/stream` | RAG SSE 流式回答（`retrieval` / `delta` / `done` / `error`） |
| GET | `/api/v1/after-sales/{id}/events` | 任务事件 SSE（`Last-Event-ID` + `follow=false` 快照） |
| GET | `/api/v1/metrics/summary` | 任务/审批漏斗计数（工作台 Dashboard 用） |

## Agent 工具环与 RAG

- 工具：`query_booking`（订单/场次信息）、`query_policy`（退改签规则检索）；工具由任务 `booking_id` 闭包绑定，模型无法越权查其他订单。
- 运行模式：`.env` 默认 `AGENT_MODE=fake`（离线假模型/假工具，测试用）；设为 `AGENT_MODE=live` 后接入 DeepSeek 工具调用。
- 真实下游：设置了 `TICKETING_BASE_URL` 时调项目2 HTTP；否则用进程内 FakeTicketingClient。
- RAG：12 条票务规则文档，向量 + 关键词混合召回，证据门控 + `[n]` 引用校验；`EMBEDDING_PROVIDER=bge-m3` 可切 BGE-M3（需安装 sentence-transformers）。

```bash
python eval/run_rag.py   # starter 16 题：HitRate@5 / MRR，写 eval/rag_report.md
```

## 前端工作台

```bash
cd web
npm install
npm run dev
```

打开 <http://localhost:5173>，Vite 会把 `/api` 代理到 `http://127.0.0.1:8000`。

页面：售后任务列表、任务详情（决策/审计/任务事件 SSE）、待审批（通过/驳回/修改后通过）、规则问答（SSE 流式 + 引用来源）。

## 测试

```bash
pytest
```

## 目录

```text
app/
  main.py                 # FastAPI 工厂 + 启动恢复
  core/config.py          # 环境变量配置
  agent/                  # LangGraph 状态图、决策、护栏、checkpointer
  api/routes/             # 任务/审批/审计接口
  persistence/models.py   # SQLAlchemy 表模型
  services/               # TaskService、状态机、错误类型
tests/                    # 决策、护栏、图、API、恢复测试
```

> 当前：本地 SQLite + 假 LLM/假工具跑通 StateGraph 与 HITL；下一步接入真实 DeepSeek 工具环、RAG 工具、Postgres/Docker 与前端。
