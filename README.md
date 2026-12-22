# ticket-agent-platform

票务售后 Agent 平台（项目1）：FastAPI + LangGraph + PostgreSQL checkpointer + HITL 审批 + RAG 工具 + 评测与可观测。

## 本地开发

前置：Python 3.11+、Docker Desktop（Postgres/Redis）、DeepSeek API Key。

```bash
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
copy .env.example .env
# 编辑 .env 填入 DEEPSEEK_API_KEY
docker compose up -d postgres redis
uvicorn app.main:app --reload
```

- Health: <http://localhost:8000/health>
- Docs: <http://localhost:8000/docs>

## 测试

```bash
pytest
```

## 目录

```text
app/
  main.py
  core/config.py
tests/
deploy/
```

> 项目处于第 1 周骨架阶段，后续按任务卡补 LangGraph、数据层、审批与 RAG。
