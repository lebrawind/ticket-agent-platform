# RAG starter evaluation（16 题，HitRate@5 / MRR）

- HitRate@5: **16/16** (100%)
- MRR: **0.967**
- Embedding: HashingEmbedder(1024) for offline tests; switch `EMBEDDING_PROVIDER=bge-m3` to evaluate BGE-M3.
- 说明：当前为 starter 集（12 条规则文档/16 题），后续扩到 30–45 题 + holdout。

| # | 问题 | 期望 | 结果 |
|---|---|---|---|
| 1 | 退票手续费怎么算 | R001 | rank=1 |
| 2 | 开场前两小时退票扣多少 | R001 | rank=1 |
| 3 | 退票后钱多久到账 | R002 | rank=1 |
| 4 | 改签要手续费吗 | R003 | rank=1 |
| 5 | 已经用过的票还能退吗 | R004 | rank=1 |
| 6 | 儿童票多少钱 | R005 | rank=1 |
| 7 | 学生票打几折 | R005 | rank=1 |
| 8 | 下单后座位保留多久 | R006 | rank=1 |
| 9 | 支付失败怎么办 | R007 | rank=1 |
| 10 | 场次取消了怎么退款 | R008 | rank=1 |
| 11 | 发票怎么开 | R009 | rank=1 |
| 12 | 退款后积分会退吗 | R010 | rank=1 |
| 13 | 入场要带什么证件 | R011 | rank=1 |
| 14 | VIP票退票手续费怎么算 | R012 | rank=2 |
| 15 | 套票可以部分退票吗 | R012 | rank=1 |
| 16 | 今天天气怎么样 | NEGATIVE | 拦截 |
