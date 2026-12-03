# 会员小程序 · 企业认证申请接口（工单 2106）

会员端「企业认证」的四个接口、状态机、提交限流与 outbox 事件的完整实现。
后端 Python 3.11 / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16。纯后端，无界面。

## 一、接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | /api/mini/auth/applications | 提交认证申请，201，返回 application_id 与 auth_status=pending |
| GET | /api/mini/auth/applications/current | 返回当前会员最近一条申请（状态、提交时间、驳回原因）|
| POST | /api/mini/auth/applications/{id}/withdraw | 撤回 submitted 状态的申请，auth_status 回滚 |
| POST | /api/mini/auth/applications/{id}/decide | 员工端审批（approve / reject + reason），用于驳回后重提 |

## 二、状态机

```
none --submit--> submitted
submitted --approve--> approved
submitted --reject--> rejected
submitted --withdraw--> withdrawn   (auth_status 恢复 status_before_submit)
rejected --submit--> submitted      (驳回后可重提)
```

- `mini_users.auth_status`：`unverified → pending → verified`；驳回为 `rejected`；撤回回到 `status_before_submit`。
- `status_before_submit` 只能取 `unverified` 或 `rejected`：已认证（verified）用户提交直接被 409 ALREADY_VERIFIED 拦下，不会产生申请。

## 三、业务规则

- 已认证用户提交 → 409 `ALREADY_VERIFIED`。
- 已有 submitted 申请时再次提交 → 409 `APPLICATION_PENDING`。
- 滚动 24 小时内第 4 次提交 → 429 `RATE_LIMITED`，带 `Retry-After`。窗口按 `mini_auth_submission_attempts` 表持久化计数，不依赖内存计数器，重启不失效。
- `proof_file_ids` 为 1–3 个，逐个校验 `owner_mini_user_id == 当前会员`；越权 → 403 `PROOF_FILE_FORBIDDEN`，且先校验后写、零写入。文件仅限 image/jpeg、image/png，单张 ≤ 5MB。
- 提交成功同事务插入 outbox 事件 `member_auth.submitted`，供员工端待办与提醒消费。
- 文本字段先去除首尾空白再做 HTML 转义（XSS 防护）。

## 四、鉴权与租户

三个请求头：

- `X-Agent-Token`：`agent_id|role|ts|sig`（4 段）或 `agent_id|role|ts|mini_user_id|sig`（5 段）。
  `sig = HMAC_SHA256(IDENTITY_SIGNING_KEY, "agent_id|role|ts")`（5 段时参与签名的是 `agent_id|role|ts|mini_user_id`）。ts 为 Unix 秒，与服务器时间偏差超过 300 秒拒绝。
- `X-Org-Id` / `X-Site-Id`：必填 UUID，缺失或非 UUID 返 422；跨租户访问返 404 且零写入。

## 五、配置（只从环境变量读取，缺失即 ConfigError 启动失败）

| 变量 | 说明 |
| --- | --- |
| `DATABASE_URL` | PostgreSQL 连接串，形如 `postgresql+psycopg://<user>:<password>@<host>:<port>/<db>` |
| `IDENTITY_SIGNING_KEY` | 身份令牌 HMAC 签名密钥，至少 16 字符 |

没有任何默认值：`app/config.py` 的 `load_settings` 在变量缺失、URL 非 PostgreSQL、密钥过短时抛 `ConfigError`，进程拒绝启动。

## 六、运行

```bash
python -m pip install -r requirements.txt
# 通过环境变量注入数据库连接串与签名密钥后：
python -m alembic upgrade head
python -m uvicorn app.main:create_app --factory
```

## 七、测试

测试连真实 PostgreSQL 16；`DATABASE_URL` 指向一个空库，测试会用 alembic 建表并在用例间 TRUNCATE。

```bash
python -m pytest -q
```

结果：10 个测试文件、88 条用例全部通过。逐文件用例数：

| 文件 | 用例数 | 覆盖 |
| --- | --- | --- |
| tests/test_submit_flow.py | 16 | 提交 201、重复 409、字段长度/去空白/转义、证明材料数量、撤回后重提、驳回后重提 |
| tests/test_rate_limit.py | 8 | 24 小时滚动窗口第 2/3 次放行、第 4 次 429、窗口滑出后可再提交、按会员隔离 |
| tests/test_proof_file_ownership.py | 8 | 他人文件 403 且零写入、混合归属 403、未知 404、非图片 422、超 5MB 422、跨租户 404 |
| tests/test_outbox_event.py | 5 | member_auth.submitted 同事务写入、主题精确匹配、每次提交一条、带租户上下文 |
| tests/test_withdraw.py | 7 | 撤回恢复 unverified、驳回后撤回恢复 rejected、重复撤回 409、他人申请 404、撤回写事件 |
| tests/test_current_application.py | 7 | 最近一条、驳回原因、提交时间、无申请 404、重提后取最新、跨会员/跨租户隔离 |
| tests/test_state_machine.py | 9 | 五条状态边、重复审批 409、驳回需原因、审批更新 auth_status |
| tests/test_identity_and_tenant.py | 9 | 缺 token 401、签名篡改 401、过期 401、缺/非法租户头 422、角色越权 403、跨租户 404 |
| tests/test_migration.py | 5 | 建表、可逆 downgrade/upgrade、统一租户列、updated_at 触发器 |
| tests/test_unit_helpers.py | 14 | 配置必填无默认、HTML 转义、去空白、请求模型校验、限流常量 |

## 八、目录结构

```
app/
  config.py           环境变量装载，缺失即 ConfigError
  clock.py            Clock 协议、SystemClock、FrozenClock（测试注入）
  errors.py           DomainError（带机器码）
  sanitize.py         去首尾空白 + HTML 转义
  policy.py           状态常量、限流参数、证明材料规则
  models.py           mini_users / platform_files / mini_auth_applications /
                      mini_auth_submission_attempts / outbox_events
  identity.py         X-Agent-Token HMAC 校验、租户头解析
  schemas.py          Pydantic 请求/响应模型
  db.py               引擎与会话工厂
  services/auth_app.py 提交 / 查询 / 撤回 / 审批业务逻辑
  api.py              四个路由
  main.py             create_app 工厂
alembic/versions/0001_mini_auth_applications.py  五张表 + 索引 + updated_at 触发器
tests/                10 个测试文件，88 条用例
scripts/collect_evidence.py  一键复跑迁移与测试并落 UTF-8 证据日志
docs/checks/          真实运行日志
```

## 九、对接点（与其他工单的边界）

- `mini_users`：会员账号由登录/会员域工单维护，本单只新增与读写 `auth_status`。
- `platform_files`：证明材料的真实上传由平台文件服务负责，本单只按其行契约校验 `owner_mini_user_id`、`content_type`、`size_bytes`。
- `outbox_events`：员工端待办与提醒的消费者读取 `member_auth.submitted` 事件；本单只负责同事务写入，不实现消费。
- 工单说明「依赖无，可先用接口桩或 mock」；上述三张表在本单迁移中自建，便于独立验收，接入真实服务时替换为对外键即可。

## 十、Alembic 迁移

`alembic/env.py` 的 URL 从 `DATABASE_URL` 读取，仓库不含连接串。

```bash
python -m alembic upgrade head     # 建表
python -m alembic current          # 0001_mini_auth_applications (head)
python -m alembic check            # No new upgrade operations detected.
python -m alembic downgrade base   # 可逆
```