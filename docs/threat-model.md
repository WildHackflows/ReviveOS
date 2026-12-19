# ReviveOS 威胁模型（T-PRD-01）

> 版本：v1.0（2026-12-20）
> 范围：ReviveOS 单机生产拓扑（`infra/compose/prod.docker-compose.yml`）。本文只描述仓库中**真实存在**的缓解措施，每条都给出验证入口；没有实现的写成残留风险，不写概念。

## 1. 系统边界

```
Browser / Desktop / CLI
        │ HTTPS（Caddy 终结 TLS，/api/* → API，其余 → 静态控制台）
        ▼
   API（FastAPI）── 请求级 UoW ── PostgreSQL（pgvector）
        │                          Redis（事件总线、限流）
        │ Celery 队列              S3/MinIO（胶囊正文）
        ▼
   Worker（唯一执行用户代码的进程；挂载 Docker socket）
        │
        ▼
   沙箱容器（断网、非 root、只读根、cap_drop ALL）
```

信任级别：控制面进程与 Worker 主进程属于 **高信任区**；沙箱容器内运行的被复生项目属于 **零信任区**；Caddy 之后的网络属于内网。

## 2. 资产清单

| 资产 | 位置 | 泄露/破坏后果 |
|---|---|---|
| 用户源码与考古证据 | Worker 本地临时目录、`evidence_items` 表（仅摘要哈希）、胶囊 `source.tar` | 知识产权泄露 |
| LLM 凭据 | `runtime_settings.api_key_enc`（AES 加密）或 `REVIVE_LLM__API_KEY` | 直接产生账单、被用于第三方调用 |
| DB / Redis / S3 凭据 | `infra/envs/revive.prod.env`、Compose `environment` | 数据库被拖库、对象存储被清空 |
| `.revive` 胶囊 | S3 桶 `capsules/`、`capsules` 表 | 产物被篡改后无法察觉 |
| 事件流 | Redis `revive:events:{job_id}`、SSE | 内部构建细节（含 stderr 片段）外泄 |
| 宿主 Docker daemon | Worker 容器挂载的 `/var/run/docker.sock` | **等价于宿主 root** |
| JWT 签名密钥 | `REVIVE_JWT__SECRET` | 任意账号伪造 |

## 3. 威胁 ①：任意用户代码在自有服务器上执行（沙箱逃逸 / 资源耗尽）

**攻击面**：任何注册用户都可以提交一个 GitHub 仓库。仓库内的 `setup.py`、`conftest.py`、构建脚本都会在沙箱容器内以 uid 1000 执行。LLM 生成的补丁也会被 `git apply` 到工作区后重新构建。

**影响**：逃逸 → 宿主 root（Docker socket 在 Worker 而非沙箱内，但逃逸后可横向）；不逃逸 → fork 炸弹、磁盘写满、CPU 占满导致控制面不可用。

**缓解措施**（全部在 `packages/core/src/revive_core/sandbox/port_impl.py` 的 `sandbox_security_kwargs()`）：

| 控制 | 值 | 验证 |
|---|---|---|
| 网络 | `network_disabled=True`；只有镜像构建阶段可联网 | `tests/integration/sandbox/test_hardening.py::test_runtime_sandbox_kwargs_match_the_hardening_contract` |
| 用户 | `user="1000:1000"`，非 root | 同上 |
| 根文件系统 | `read_only=True` + tmpfs `/tmp`(256m,noexec) 与 `/workspace`(512m) | 同上 |
| 权限 | `cap_drop=["ALL"]`、`security_opt=["no-new-privileges"]`、`privileged=False` | 同上 |
| 进程数 | `pids_limit=256` | 同上 |
| 资源 | `mem_limit`、`nano_cpus`（常量在 `sandbox/executor.py`） | 同上 |
| 超时 | 每个 stage `timeout --kill-after=5`，外层 `asyncio.wait_for` 兜底 kill | `DockerExecutionPort.run()` |
| 镜像来源 | `image_matrix.plan_image()` 只接受矩阵内 Python 版本；`REVIVE_SANDBOX__REQUIRE_DIGEST=1` 时 digest 解析失败即拒绝 | 实现见 `packages/core/src/revive_core/sandbox/image_matrix.py`（当前无独立单测） |
| 补丁上限 | 修复最多 5 轮 / 10 文件 / 300 行，测试文件不可改，依赖版本不可由 LLM 改 | `agents/src/revive_agents/nodes/repairer.py`、`tools/check_global_rules.py` |
| 快照回传 | `put_archive` 前校验 tar 成员：拒绝绝对路径、`..`、符号链接、特殊文件、重复条目 | `port_impl.py::_validate_snapshot_archive` |
| 孤儿清理 | 容器带 `revive.job_id` 标签，`tasks/sweeper.py` 每 600s 只清终态 job 的容器 | `tests/unit/api/test_worker_tasks.py` |

**残留风险**：

1. **Docker socket 等价宿主 root**。Worker 容器挂载它，任何能逃出沙箱的代码都等价于宿主 root。缓解只有限制逃逸概率，没有第二道隔离。**必须**把 Worker 跑在专用隔离主机（`DELIVERY.md` §5 第 6 条），不要与控制面共机。
2. **seccomp profile 默认未启用**。`hardening.py::host_config()` 写了 `seccomp:revive`，但 `DockerExecutionPort` 默认 `seccomp_profile=None`（走 Docker 默认 seccomp），需设置 `REVIVE_SANDBOX__SECCOMP_PROFILE` 指向宿主可见路径。`infra/sandbox/seccomp.revive.json` 已存在但未在 compose 中挂载。
3. **逃逸用例只有静态断言**。`test_hardening.py` 目前是两个"配置值等于契约"的断言，不是真正起容器后的 fork 炸弹 / 写 `/etc` / mount / 访问 socket 的逃逸尝试。真实逃逸测试属于 P-08，需在 Docker 可用的环境补齐。
4. **基础镜像 digest 未强制**。生产 compose 锁定了 pgvector/redis/caddy 的 digest，但沙箱 Python 基础镜像（`python:3.x-slim`）的 digest 只在 `REVIVE_SANDBOX__REQUIRE_DIGEST=1` 时强制。

## 4. 威胁 ②：服务端被诱导访问内网（SSRF）

**攻击面**：`POST /projects` 的 `repo_url`、`resurrect` 的仓库地址、LLM `custom` provider 的 `base_url`、`/admin/llm` 保存的配置。任何一处若能接受 `http://169.254.169.254/` 或 `http://localhost:6379/`，就能让控制面或 Worker 去访问内网。

**影响**：云元数据凭据窃取、内网服务探测、Redis 未授权访问。

**缓解措施**：

| 控制 | 实现 | 验证 |
|---|---|---|
| 仓库地址白名单 | `main.py::_validate_repo_url`：只接受 `https://github.com/...`，拒绝用户名密码、非 443 端口、fragment | `tests/integration/api/test_backend_api.py::test_github_allowlist_authentication_and_uniform_errors` |
| 出站二次校验 | `netguard.assert_safe_url(url, allowed_hosts={"github.com"})`：DNS 解析后逐个 IP 检查，拒绝私网/环回/链路本地/多播/保留地址，重定向同样校验 | `tests/integration/api/test_ssrf.py` |
| Git 凭据不进 URL | token 走 `GIT_CONFIG_*` 环境变量，`clone_args` 不含 token | `packages/core/src/revive_core/archaeology/fetcher.py::github_auth_env` |
| LLM base_url 校验 | `admin_llm_put` 调用 `validate_base_url`，拒绝非 https 与内网地址 | `apps/api/src/revive_api/main.py`、`agents/src/revive_agents/llm/_http.py` |
| Worker 上传不走外网 | 胶囊上传目标 `REVIVE_API_URL` 在 compose 中固定为 `http://api:8000` | `infra/compose/prod.docker-compose.yml` |

**残留风险**：

1. **DNS rebinding 窗口**。`assert_safe_url` 在解析时检查，实际连接时由 `httpx`/`git` 再次解析；两次解析之间 TTL 可被攻击者控制。当前没有连接期 IP pinning。残留风险等级：中（需要攻击者控制权威 DNS，且目标仅限 github.com 白名单，实际可利用面很窄）。
2. **`custom` LLM provider 允许任意公网 https 地址**。这是产品需要的功能（用户自带端点），但意味着管理员保存的 `base_url` 若指向攻击者控制的服务器，prompt 内容（含用户源码片段）会外发。管理员应只配置可信端点。

## 5. 威胁 ③：凭据泄漏

**攻击面**：日志、事件流、胶囊产物、错误响应、OpenAPI 文档、Git 历史。

**影响**：LLM/DB/S3 凭据泄露 → 直接经济损失；用户源码片段泄露 → 知识产权损失。

**缓解措施**：

| 控制 | 实现 | 验证 |
|---|---|---|
| 生产 fail-closed | `REVIVE_ENV=prod` 缺 DB/Redis/S3/durable 适配器即 `ConfigurationError`，绝不退回内存 | `tests/unit/api/test_no_memory_fallback.py`、`test_app_lifespan.py` |
| 密钥只走环境变量 | `tools/check_global_rules.py` 扫描仓库，命中真实密钥形态即失败 | CI `global rules` 步骤 |
| LLM 密钥加密存储 | `secrets.py::encrypt_secret`（AES-GCM，密钥来自 `REVIVE_SECRET_KEY`），`runtime_settings` 只存密文与末 4 位提示 | `tests/unit/api/test_llm_settings.py` |
| 日志脱敏 | `packages/core/src/revive_core/logging.py::redact` 覆盖 `sk-`、`ghp_`、`Bearer`、邮箱本地部分 | `tests/unit/core/test_logging.py` |
| 证据只存摘要 | `evidence_service.persist_evidence` 把 `excerpt` 替换为 sha256，原文不入库不进日志；`public_evidence` 白名单投影 | `tests/unit/api/test_evidence_service.py` |
| 胶囊不含密钥/宿主路径 | `capsule/builder.py::_assert_clean` 拒绝打包任何等于当前环境密钥的字符串或宿主路径 | `tests/unit/core/test_capsule_builder.py` |
| 错误响应不回显输入 | `main.py::_safe_validation_errors` 删除 `input`/`ctx`/`url` | `tests/integration/api/test_backend_api.py::test_github_allowlist_authentication_and_uniform_errors` |
| 请求体大小上限 | `BodySizeLimitMiddleware` 普通请求 1 MiB、胶囊上传单独上限 | `tests/unit/api/test_request_security.py` |
| 登录防爆破 | 失败计数按客户端 IP，锁定 TTL；邮箱维度只计数不锁定（避免定向锁号） | `tests/unit/api/test_login_ip_throttle.py` |
| 指标端点 | 配置了 `REVIVE_METRICS__*` 时要求 Basic Auth；生产未配置时只允许私网来源 | `main.py::metrics_endpoint` |
| `/metrics` 不进 OpenAPI | `include_in_schema=False` | `tests/unit/api/test_openapi_contract.py` |

**残留风险**：

1. **证据原文仍存在于 Worker 内存与沙箱工作区**。脱敏发生在持久化边界，Worker 进程的 core dump 或沙箱 `/workspace` 快照（`artifacts/snapshots/*.tar`）仍可能含用户源码。这些目录在宿主上，清理依赖 `sweeper` 与临时目录生命周期。
2. **`REVIVE_DEBUG_LLM=1` 时 `tracing.full_text()` 会落 prompt/response 全文**。已做密钥正则清洗，但用户源码片段会进日志。生产环境应保持关闭。
3. **登录限流的"窗口内失败次数 + 锁定 TTL"语义不是精确滑动窗口**，攻击者可以在 TTL 到期瞬间重置计数。对暴力破解的防护是概率性的，不是硬上限。

## 6. 威胁 ④：供应链与产物完整性

**攻击面**：基础镜像、Python 依赖、胶囊内容。

**缓解措施**：生产 compose 对 postgres/redis/caddy 使用 `@sha256:` digest 锁定（`tools/image_digests.py` 在 CI 校验无全零占位）；`Dockerfile.*` 从 `pyproject.toml` 安装；胶囊 `digests.json` 逐文件 sha256，`verify_capsule_structure()` 读取后自校验；`capsule_storage.put` 后 `upload_capsule` 比对声明摘要。

**残留风险**：应用镜像当前**没有** `uv sync --frozen` + 基础镜像 digest 锁定（`DELIVERY.md` §5 第 10 条），`uv.lock` 存在但 Dockerfile 未强制。建议在首次 tag 发布前切换。

## 7. 验证矩阵（上线前必跑）

| 命令 | 覆盖 |
|---|---|
| `uv run pytest -q tests -m "not requires_docker"` | 威胁 ②③ 的单元/集成用例 |
| `REVIVE_DOCKER_AVAILABLE=1 uv run pytest -q tests -m requires_docker` | 威胁 ① 的真实容器用例（含 P-08 待补的逃逸测试） |
| `uv run python tools/check_global_rules.py .` | 密钥扫描、修复上限常量 |
| `docker compose -f infra/compose/prod.docker-compose.yml config --quiet` | 生产拓扑、digest 占位 |
| `uv run python tools/image_digests.py` | digest 无全零 |

## 8. 变更记录

- 2026-12-20 v1.0：首版。威胁 ①③ 基于 `port_impl.py`、`netguard.py`、`secrets.py`、`logging.py` 的实际实现；威胁 ① 的逃逸用例如实标注为"静态断言，真实逃逸测试待 P-08"。
