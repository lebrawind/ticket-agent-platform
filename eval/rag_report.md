# 规则检索评测（34 题）

- 向量：HashingEmbedder（字和二字词的哈希词袋，不是语义向量）；关键词路为字/二字词重合；RRF 融合
- 知识库 12 条规则文档；题目里 14 条是口语化改写，5 条是知识库答不了的

| 题型 | HitRate@5 | MRR |
|---|---|---|
| 贴近原文（TERM / MIXED） | 15/15 | 0.967 |
| 口语改写（PARAPHRASE） | 11/14 | 0.395 |
| 全部可答题 | 26/29 | 0.691 |

答不了的问题被证据门控拦下：**2/5**

| # | 题型 | 问题 | 期望 | 结果 |
|---|---|---|---|---|
| 1 | TERM | 退票手续费怎么算 | R001 | rank=1 |
| 2 | MIXED | 开场前两小时退票扣多少 | R001 | rank=1 |
| 3 | TERM | 退票后钱多久到账 | R002 | rank=1 |
| 4 | TERM | 改签要手续费吗 | R003 | rank=1 |
| 5 | MIXED | 已经用过的票还能退吗 | R004 | rank=1 |
| 6 | TERM | 儿童票多少钱 | R005 | rank=1 |
| 7 | TERM | 学生票打几折 | R005 | rank=1 |
| 8 | TERM | 下单后座位保留多久 | R006 | rank=1 |
| 9 | TERM | 支付失败怎么办 | R007 | rank=1 |
| 10 | MIXED | 场次取消了怎么退款 | R008 | rank=1 |
| 11 | TERM | 发票怎么开 | R009 | rank=1 |
| 12 | MIXED | 退款后积分会退吗 | R010 | rank=1 |
| 13 | TERM | 入场要带什么证件 | R011 | rank=1 |
| 14 | MIXED | VIP票退票手续费怎么算 | R012 | rank=2 |
| 15 | MIXED | 套票可以部分退票吗 | R012 | rank=1 |
| 16 | NEGATIVE | 今天天气怎么样 | 拒答 | 拦截 |
| 17 | PARAPHRASE | 演出前一天不想去了能拿回多少钱 | R001 | rank=3 |
| 18 | PARAPHRASE | 钱什么时候能回到我卡里 | R002 | rank=1 |
| 19 | PARAPHRASE | 能不能换成另一天的那一场 | R003 | rank=4 |
| 20 | PARAPHRASE | 检过票了还能申请吗 | R004 | MISS |
| 21 | PARAPHRASE | 小朋友多高以下可以买便宜的 | R005 | rank=3 |
| 22 | PARAPHRASE | 拍下以后多久不付钱会被取消 | R006 | rank=3 |
| 23 | PARAPHRASE | 被重复扣款了怎么处理 | R007 | rank=3 |
| 24 | PARAPHRASE | 主办方说演出不办了我的钱怎么办 | R008 | rank=1 |
| 25 | PARAPHRASE | 报销要用的凭证怎么拿 | R009 | rank=5 |
| 26 | PARAPHRASE | 退了之后用掉的券还给我吗 | R010 | rank=1 |
| 27 | PARAPHRASE | 票能送给朋友用吗 | R011 | MISS |
| 28 | PARAPHRASE | 一起买的三张只退其中一张行不行 | R012 | MISS |
| 29 | PARAPHRASE | 演出改期了我可以不去吗 | R008 | rank=4 |
| 30 | PARAPHRASE | 路上堵车没赶上开演还能退吗 | R004 | rank=2 |
| 31 | NEGATIVE | 附近有什么好吃的餐厅 | 拒答 | 拦截 |
| 32 | NEGATIVE | 帮我写一首关于春天的诗 | 拒答 | 漏过 |
| 33 | NEGATIVE | 场馆停车场怎么收费 | 拒答 | 漏过 |
| 34 | NEGATIVE | 这场演出一共演多长时间 | 拒答 | 漏过 |
