# 生产部署

此 runbook 描述当前 Compose/Caddy 配置。首次上线仍需在可运行 Docker 的隔离主机完成，并保存执行记录；本仓库不能代替云账号、域名、证书和 S3 账户。

## 上线前置条件

1. 选择专用隔离 Docker 主机。worker 可以访问 Docker socket，这相当于宿主机 root 权限；不要把该 worker 当作安全的多租户边界。
2. 创建 HTTPS S3 bucket，设置 API/worker 使用的 access key 对该 bucket 仅具备所需读写权限。bucket 必须在启动 API 前存在，因为 readiness 对 bucket 做 HEAD 检查。
3. 准备 Compose 环境文件：按 `infra/envs/compose.env.template` 填入 GHCR 镜像路径、已发布镜像 digest、六个镜像 digest、域名、Docker GID 与高熵密码。
4. 准备 `infra/envs/revive.prod.env`：从模板填入 HTTPS S3 endpoint、bucket 和凭据、JWT secret、worker token。禁止提交真实值。
5. 执行 `python tools/validate_prod_env.py --compose-env .env --app-env infra/envs/revive.prod.env`。它验证两份配置但不会打印密钥；Compose 的 `REVIVE_WORKER_TOKEN` 必须与应用配置 `REVIVE_WORKER__TOKEN` 一致。
6. 解析域名到主机公网地址，并允许入站 TCP 80/443。Caddyfile 使用域名自动 HTTPS；公网部署通过 ACME 获取证书。`localhost` 仅用于本地静态验证，不代表公网证书部署。

## 启动与验收

两种等价方式，任选其一。Makefile 版本要求主机有 `make` 和 POSIX shell（Linux/WSL/CI）；Windows 直接用下面的 Compose 命令。

```sh
# 方式 A：一条命令，幂等可重复执行
make deploy-prod PROD_ENV=.env PROD_DOMAIN=<REVIVE_DOMAIN>
make prod-smoke PROD_DOMAIN=<REVIVE_DOMAIN>
```

```sh
# 方式 B：逐步执行，便于在每一步后检查
docker compose --env-file .env -f infra/compose/prod.docker-compose.yml config --quiet
docker compose --env-file .env -f infra/compose/prod.docker-compose.yml pull
docker compose --env-file .env -f infra/compose/prod.docker-compose.yml up -d --remove-orphans
docker compose --env-file .env -f infra/compose/prod.docker-compose.yml ps
curl --fail https://<REVIVE_DOMAIN>/healthz
curl --fail https://<REVIVE_DOMAIN>/readyz
```

`deploy-prod` 的顺序固定为：`config --quiet`（缺变量立即失败，不打印展开后的配置）→ `pull`（digest 已存在时为空操作）→ `up -d`（只重建有变化的服务）→ 轮询 `/readyz` 最多 60 秒。因此它可以连续执行两次而不会产生副作用。

确认 `migrate` 成功退出，API、worker、beat、web、caddy 持续运行；`/readyz` 的 `postgres`、`redis`、`object_storage` 均为 `ok`。随后通过登录、提交一个获准的测试仓库、查看 SSE 终态、下载并执行 `revive verify` 验收端到端流程。

不要在日志、命令输出或工单中贴出已展开的 Compose 配置，因为其中会含有数据库/Redis 凭据。

## 回滚

保留上一个 API/worker/Web digest 和数据库备份。应用镜像回滚不能自动反向迁移数据库；必须检查当前迁移与旧版本兼容性，再恢复镜像或按已演练的数据库恢复流程回滚。
