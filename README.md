# 纸灯罩折叠几何打样选样

弦月社区活动站四人纸样组，制作节庆纸灯罩的无灯源展示外壳的纯后端工作流。纸样员量折面展开宽度、压扁高度、弹回弧长和边缘偏差。固定半径会冲淡密排平折样，又容易丢掉几何分散的弧折样。疏漏直到合页拼接时才暴露。把不同密度的几何家族和游离纸样交给拼接工位，按架位容量领用代表样或重新量弧。

## 目录结构

```text
├── backend/                   构建 FastAPI 服务和后台计算进程
│   ├── migrations/            PostgreSQL 建表脚本，定义用户、数据集、计算任务、审核记录和换签对照
│   ├── scripts/               装载演示账号和样本数据
│   │   └── seed_demo.py       创建演示用户并导入本项目的样本批次
│   ├── src/                   API 和后台任务共用的 Python 源码
│   │   ├── app.py             FastAPI 应用入口，挂载路由和中间件
│   │   ├── worker.py          后台进程入口，领取并执行队列中的计算任务
│   │   ├── domain/            纸灯罩折叠几何打样选样的输入约束、算法和样本生成逻辑
│   │   │   ├── contract.py    定义观测字段、取值范围和计算参数
│   │   │   ├── algorithm.py   实现OPTICS 可达性密度聚类
│   │   │   ├── relabel.py     换签对照的沿用、改判、待核判定
│   │   │   └── fixture.py     生成演示用的合成观测数据
│   │   ├── models/            读写 PostgreSQL 中的用户、数据集、任务和审计记录
│   │   ├── routes/            提供登录、数据集导入、任务查询和结果审核接口
│   │   ├── schemas/           校验数据集和计算任务的请求字段
│   │   └── services/          处理数据导入、执行计算，并导出审核通过的结果
│   ├── Dockerfile             构建 API 和后台进程共用的镜像
│   └── requirements.txt       后端 Python 依赖
├── gateway/                   Nginx 入口配置，将 HTTP 请求转发至后端 API
└── docker-compose.yml         配置网关、API、后台进程、PostgreSQL 和 Redis
```

## 本机启动

```bash
cp .env.example .env
python3 -c 'import pathlib,secrets; p=pathlib.Path(".env"); s=p.read_text(); p.write_text(s.replace("replace-with-a-random-string-of-32-or-more-characters",secrets.token_hex(32))); p.chmod(0o600)'
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18311/healthz
curl --fail http://127.0.0.1:18311/api/workflow
```

直接访问 API 使用端口 19311，通过网关使用 18311，PostgreSQL 映射至 17811。所有对外端口绑定到回环地址。`/openapi.json` 提供请求与响应结构。Redis、PostgreSQL、API、后台作业和 Nginx 网关各自带健康检查。

首次启动会按 `SEED_DEMO=true` 准备 `xianyue-paperfold-S12.csv` 的合成观测及三种角色。可在容器里执行 `docker compose exec -T backend python -m scripts.seed_demo` 重跑装载。密码 `Local-lantern-2026!` 仅供本地演示。非演示部署应设置独立的 `JWT_SECRET` 和 `POSTGRES_PASSWORD`，禁用 `SEED_DEMO`，并按部署环境配置 TLS。手工清理使用 `docker compose down`。只有明确要清除本地数据时才加 `-v`。

| 用户 | 角色权限 |
|---|---|
| analyst | 导入观测、提交计算、浏览并下载已发布产物 |
| reviewer | 审核门槛、记录最终结论、读取审计、下载已发布产物 |
| reader | 查看观测、运行摘要和已发布产物 |

## 按班次交接

1. 分析员在 08:30 从 `POST /api/auth/login` 获得令牌。
2. 值班员通过 `GET /api/lantern-paper-fold-profiles` 定位 `xianyue-paperfold-S12.csv`。自有批次通过 `POST /api/lantern-paper-fold-profiles` 以名称和 JSON 行导入。
3. 通过 `POST /api/runs` 提交 `dataset_id` 及可选 `parameters`。重复请求复用 `Idempotency-Key`。
4. 运行从 `queued` 进入 `running`，最终保存 `succeeded` 或 `failed`。使用 `GET /api/runs/{id}` 获取结果。该结果的 `handoff.review_ids` 列出待复核项。
5. 审核员检查 OPTICS 可达性密度聚类 指标 `holdout_supported_share`。门槛为 ≥ 0.70，低质量输出只能拒绝。
6. 审核员向 `PUT /api/runs/{id}/review` 写入 `approve` 或 `reject` 及说明。
7. 下游从 `GET /api/runs/{id}/release` 取带输入 SHA-256 的发布清单，并从同前缀的 `release.csv` 获取观测级或特征级交付。

登录请求样例

```bash
curl --fail http://127.0.0.1:18311/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"Local-lantern-2026!"}'
```

后续请求需提供 `Authorization: Bearer <access_token>`。读接口使用 `limit`、`offset` 分页。数据名称在同一工程内唯一，重复上传相同内容返回同一批次 ID。

## 容量约束交接

审批通过后，`GET /api/runs/{id}/release/shade-template-checks?capacity=5` 生成本班次计划。
容量接受 0–500 的整数。容量为 0 时交接项为空，同时保留本批的需求摘要。下游可用返回的输入 SHA-256 定位源批次。

纸样组记录六套模板的几何尺寸，样本中兼有集中平折形、松散大弧形和少量游离样。值班员导入 `xianyue-paperfold-S12.csv` 对应的 JSON，再向纸样拼接工位发布需实物带去的样片号。

模型以展开跨度、压扁高度和弧长相对跨度的比例及边缘偏差为特征，通过拟合样本的中位数和四分位距缩放。OPTICS 按密度可达距离构造排序，邻域搜索上限为 0.85 个标准化距离单位，再按 xi 提取形态家族。对未参与拟合的样片，计算到各家族成员的最近距离除以该家族由核心距离统计导出的支持半径，取最小比例，只有比例不超过 1 的样片归入家族。门槛为留出已归组占比。若弧长小于跨度、压扁高度超过跨度，或聚类不足两个家族，作业失败。拟合最多取 420 条，所有样本均估计支持度。

`capacity` 计纸样架位。优先用能代表各家族的实物样片填满不同家族，再在余下位置中优先安排边缘偏差较大的游离样。模板系列已安排得较少的样片优先入余位。同一工位可用参考样与游离样对照重测。

检查容量为 0、5、覆盖全部候选时的装架变化，核对两个及以上家族至少各一件有参考样可供带去，并用不可能的几何尺寸验证失败记录。

## 换签对照交接

同批纸样换签重导后编号乱序，聚类的留出划分随编号变化，已批纸样可能被改判或需复测。换签对照把原批、换签批和每张的凭据绑定，回读每张纸样沿用、改判还是待核。

1. 分析员把换签批按新名称经 `POST /api/lantern-paper-fold-profiles` 导入（编号变化即内容变化，会得到新批次 ID）。
2. 原批须已有审核 `approve` 的成功运行。分析员向 `POST /api/relabel-maps` 提交 `original_dataset_id`、`relabeled_dataset_id`、`original_run_id` 和每张的 `{new_id, old_id, credential}`。
3. 凭据是换签时打在新标签上的唯一编码（8–96 位字母数字及 `._:-`）。服务侧比对新旧两行的全部量测字段证实同一纸样后才允许沿用旧家族；指纹不符记为待核。凭据在对照内唯一，两张同尺寸纸样不得共用一个凭据，同一原号最多换出一个新号，违反即整单拒收（422）。
4. `GET /api/relabel-maps/{id}` 回读汇总，`GET /api/relabel-maps/{id}/entries?status=pending` 逐张回读。沿用项按旧审批放行（`released_under_original_approval`），改判与待核一律暂扣（`withheld`）。待核仅暂扣对应纸样，其余先放行；需要整批暂扣的下游可自行检查 `summary.pending`。
5. 未绑定凭据的新样：换签批已有成功运行时记为改判，否则记为待核；两者都不能借旧审批放行。换签批自身的运行仍须独立审核才能发布。
6. 同一对照重复提交返回同一对照 ID，不重复写入，3 秒内完成；同批对提交不同条目返回 409。
7. 旧回执按原号查：`GET /api/relabel-maps/{id}/receipts/{old_id}` 返回原判定、审核结论和换签去向；原运行的发布接口不受影响。

创建对照限 analyst 角色，回读与回执查询对全部登录角色开放，创建会写入审计。

## 观测与算法

每行均需提供批次内唯一的 `id`。范围、参数默认值和错误由 `/api/workflow` 与 API 共同约束。

| 字段 | 输入范围 |
|---|---|
| `template_series` | 类别字符串 |
| `span_mm` | 20–900 |
| `collapsed_mm` | 1–300 |
| `arc_after_open_mm` | 20–1500 |
| `edge_offset_mm` | 0–50 |

调优字段为 `xi`。可查阅 `backend/src/domain/algorithm.py` 中的拟合、指标和导出字段。`fixture.py` 固定模拟数据随机种子，作业保存输入哈希及算法参数。演示数据用于验证代码和交接流程，门槛为该模拟团队的验收设置。

## 源码

- `backend/src/domain/` 定义观测、算法、复核门槛和样本。
- `backend/src/routes/`、`schemas/`、`services/`、`models/` 分别处理 HTTP、数据结构、业务和查询。
- `backend/src/worker.py` 执行后台任务。PostgreSQL 保存队列和领取租约，Redis 加速唤醒并执行请求配额。
- `backend/migrations/` 保存数据库约束。角色、作业状态及审核枚举同时见 `backend/src/enums.py`。
- `backend/tests/` 覆盖换签对照的沿用、改判、待核判定、幂等重跑和放行规则，在 `backend/` 下以 `python3 -m pytest tests` 运行。

本地开发使用 Python 3.11.2，容器构建时验证补丁版本。安装 `backend/requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后，在 `backend/` 执行 `uvicorn src.app:app` 及 `python -m src.worker`。也可以直接通过 Compose 验证完整工作流。

License: MIT
