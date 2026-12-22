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
