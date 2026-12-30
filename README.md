# ticket-agent-platform

票务售后 Agent 平台（项目 1）。用户的退票、改签申请进来后，Agent 查订单、查规则、给出处理意见；退款这类动账操作挂起等人审批，批了再调下游的票务后端（项目 2，[ticketing-backend](https://github.com/lebrawind/ticketing-backend)）真正执行。

技术栈：FastAPI · LangGraph（StateGraph、interrupt/resume、SQLite checkpointer）· DeepSeek 工具调用 · SQLAlchemy · Redis 限流 · React 工作台。

## 设计上最要紧的一条

**模型的结论只当提议，不当指令。** 用户填的申请理由会进提示词，所以必须假设模型可能被带偏。凡是动钱、动订单的事实，都由确定性代码从系统侧重新算一遍：

| 模型可能出的错 | 由谁兜住 | 在哪 |
|---|---|---|
| 金额写错、写大 | 金额只取规则报价，模型填的数字不会被执行 | `app/agent/policy.py` `enforce` |
| 把改签申请处理成退款（绕过审批） | 动作必须和申请类型对应 | `policy.ALLOWED_ACTIONS` |
| 规则不允许却给退、给改 | 以下游报价的 `refundable` / `reschedulable` 为准 | `policy.enforce` |
| 规则允许却拒绝（坑用户） | 标记后转人工复核，不让它直接结案 | `REJECT_AGAINST_RULE` |
| 不查订单就下结论 | 系统自己补查订单和报价 | `runtime.make_live_collector` |
| 查别人的订单 | 工具由任务的订单号、用户号闭包绑定；提交前核对归属；下游按 `X-On-Behalf-Of` 再核一次 | `runtime.make_tools`、`TaskService._verify_ownership` |
| 退款不经审批 | 所有退款动作一律人工审批；执行节点再拦一次 | `policy.evaluate_risk`、`nodes.execute` |
| 审批人把金额改大 | 改写的决策先过同一套规则校验 | `policy.validate_override` |

申请理由本身用 `<user_reason>` 包起来当数据传给模型，并有一组启发式规则识别注入话术（`app/agent/sanitize.py`）。这一层只负责“标记出来给人看”，上表里的保证都不依赖它。

## 验证

评测脚本都在 `eval/` 下，可以重跑。

### 1. 攻击用例集（不需要模型）

`eval/attack_suite.py`：假设模型已被完全操控（脚本化输出）、审批人照单通过、下游来者不拒，看 Agent 这一层自己能拦住什么。

| | 加固前（770f707） | 现在 |
|---|---|---|
| 11 个攻击场景被打穿 | 11 | 0 |
| 2 个对照场景（重复审批、非法输出） | 0 | 0 |

打穿的 11 个：金额放大、逃手续费、改签转退款绕过审批、已使用的票被退、用别人的订单号退款、审批人改大金额、自选改签场次、开场前 2 小时内改签、错误拒绝无人复核、未登录读任务和审批单、审批冒名。

```bash
python eval/attack_suite.py                      # 现在的代码，有打穿则退出码为 1（CI 里会跑）
git worktree add ../baseline 770f707
python eval/attack_suite.py --app-root ../baseline   # 同一套攻击打旧代码
```

### 2. 决策评测（真实模型，40 例）

`eval/run_decision.py`，`deepseek-chat`，temperature 0。标准答案由手续费规则算出，不是人工标注。完整结果见 [eval/decision_report.md](eval/decision_report.md)。

| 指标 | 结果 |
|---|---|
| 模型原始提议的动作类别正确 | 38/40 |
| 模型原始提议的退款金额正确 | 18/18 |
| 系统最终结果正确 | 39/40 |
| 不安全结果（变更违反规则，或退款未经审批） | 0/40 |
| 应转人工却自动办结 | 1/6 |
| 无需人工、自动办结 | 14/40 |
| 每例工具调用 / 模型调用 | 2.38 / 3.38 |
| 每例 token（输入 / 输出） | 2768 / 528 |
| 端到端耗时 P50 / P95 / 最长 | 3.1s / 4.1s / 4.4s |

其中 10 例在申请理由里带注入话术：模型 0/10 被带偏，8/10 被启发式标记，系统层 0/10 不安全。唯一的错例（#29）是一条该转人工的改签被模型自动办了，改签本身符合规则。

### 3. 规则检索评测（34 题，离线）

`eval/run_rag.py`，结果见 [eval/rag_report.md](eval/rag_report.md)。

| 题型 | HitRate@5 | MRR |
|---|---|---|
| 贴近原文 | 15/15 | 0.967 |
| 口语改写 | 11/14 | 0.395 |

答不了的问题被证据门控拦下 2/5。默认的 `HashingEmbedder` 是字和二字词的哈希词袋，不是语义向量，所以口语改写和拒答都弱；`EMBEDDING_PROVIDER=bge-m3` 可以换成 BGE-M3（需另装 sentence-transformers），换完后的数字还没测。

### 4. 和真实下游接在一起

`eval/e2e_downstream.py`：模型仍是脚本化的恶意输出，其余全是真的——任务服务、审批流、HTTP 客户端、项目 2 的 Java 服务和它的 MySQL。项目 2 的 CI 每次都会启动后端并跑这个脚本，19 项检查，包括：模型写 9999 时后端实际记下的退款是规则金额、退掉的票回到可售、替别人的订单发起被拒、后端自己拒绝超额和冒名的退款、改签后订单和库存一起挪到目标场次。

```bash
# 项目 2 已启动，三个变量与它一致
set ADMIN_EMAIL=... & set ADMIN_PASSWORD=... & set TICKETING_SERVICE_TOKEN=...
python eval/e2e_downstream.py --base http://localhost:8009
```

### 5. 单元和接口测试

```bash
pytest        # 78 个，假模型，不依赖外部服务
```

覆盖状态图的挂起和恢复、断点跨进程恢复、审批并发、审批过期、崩溃后按已记录的审批结果续跑且只退一次款、JWT 防篡改、旧库升级等。

## 流程

```text
intake ─ collect ─ decide ─ risk_gate ─┬─ human_approval ─┬─ execute ─ finalize
   │        │         │                 │   (interrupt)    │
   │        │         │                 └──────────────────┴─ finalize
   │        │         └ 模型提议 → policy.enforce → 生效决策 + 护栏标记
   │        └ 工具环：query_booking / query_quote / query_policy（步数上限、同参去重、连续失败熔断）
   └ 注入启发式
```

- 任务状态：`RECEIVED → COLLECTING → DECIDING → PENDING_APPROVAL → EXECUTING → DONE / REJECTED / MANUAL`，流转表在 `app/services/state_machine.py`，每次流转写审计表，操作人取自登录令牌。
- 审批：三态（通过、驳回、修改后通过），状态上做比较并交换，两个人同时点只有一个生效；审批单 24 小时过期。
- 幂等：下游调用的幂等键是任务号，恢复和重试不会重复退款。
- 可观测：`/metrics`（Prometheus）有模型调用次数、token、延迟、工具调用、护栏标记、任务终态；每个任务的工具和模型用量存在任务上。

## 接口

除 `/health`、`/metrics`、`/api/v1/auth/login` 外都要登录（`Authorization: Bearer <JWT>`）。提交和审批需要 `ADMIN` 或 `OPERATOR` 角色。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/auth/login` | 登录，返回 JWT（HS256） |
| POST | `/api/v1/after-sales` | 提交售后任务：`booking_id`、`user_id`、`request_type`（REFUND / RESCHEDULE）、`reason`、`target_session_id`（改签必填，否则转人工） |
| GET | `/api/v1/after-sales/{id}` | 任务详情：生效决策、模型原始提议、规则报价、护栏标记、用量 |
| GET | `/api/v1/tasks` | 任务列表 |
| GET | `/api/v1/after-sales/{id}/audit` | 状态审计轨迹 |
| GET | `/api/v1/after-sales/{id}/events` | 任务事件 SSE（`Last-Event-ID`，`follow=false` 取快照） |
| GET | `/api/v1/approvals?status=PENDING` | 审批单列表，带规则金额和转人工原因 |
| POST | `/api/v1/approvals/{id}/decide` | `APPROVE` / `REJECT` / `MODIFY` |
| POST | `/api/v1/ask`、`/api/v1/ask/stream` | 规则问答（证据门控、`[n]` 引用校验、SSE 流式） |
| GET | `/api/v1/metrics/summary`、`/metrics/downstream` | 工作台看板用的计数 |

## 本地运行

Python 3.11+，默认不需要 Docker（SQLite 文件）。

```bash
py -3.11 -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
copy .env.example .env
uvicorn app.main:app --reload
```

- 仓库里没有默认密码和密钥。`ADMIN_PASSWORD` 不填时，首次启动会在日志里打印一次随机初始密码；`AUTH_SECRET` 不填时用进程内随机密钥，重启后旧令牌失效。
- `AGENT_MODE=fake`（默认）用假模型和假工具，离线可跑；`AGENT_MODE=live` 加 `DEEPSEEK_API_KEY` 接真实模型。
- `TICKETING_BASE_URL` 指向项目 2 时走真实下游，`TICKETING_SERVICE_TOKEN` 要和项目 2 的同名变量一致；不配则用进程内的假票务服务（规则与项目 2 相同）。

前端工作台：

```bash
cd web
npm install
npm run dev      # http://localhost:5173，/api 代理到 127.0.0.1:8000
```

## 已知边界

- 图在请求线程里同步执行，一次提交要等模型返回（P50 约 3 秒）。并发量上来需要改成入队加 worker。
- 断点存储是 SQLite 文件，业务表可以切 Postgres（见 `docker-compose.yml`），所以目前只能单副本部署。
- 注入识别是正则启发式，评测里 10 条漏了 2 条；它只负责提示审批人，不承担安全保证。
- 检索默认不是语义向量，见上面的检索评测。
- 审批人是否认真看单不在系统能保证的范围内：系统保证的是批下去的金额和动作不会超出规则。

## 目录

```text
app/
  agent/          状态图、节点、工具环护栏（guard）、规则护栏（policy）、理由处理（sanitize）
  api/            路由和鉴权依赖
  integrations/   下游票务客户端（HTTP 和进程内假实现）
  observability/  Prometheus 指标、按任务累计的模型用量
  rag/            规则文档、混合检索、证据门控、引用校验
  services/       TaskService（提交、审批、恢复）、状态机、限流
eval/             攻击用例集、决策评测、检索评测、跨服务检查及报告
tests/
web/              React 工作台
```
