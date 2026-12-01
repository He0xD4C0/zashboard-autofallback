# Zashboard 托管 Mihomo

从 `zashboard-autofallback` 仓库根目录使用 `compose.example.yaml`。Compose 项目名为 `mihomo-stack`，其中 `panel` 是唯一容器。Panel 管理 Mihomo、订阅刷新、评分、巡检和诊断。需要代理的流量共用一个 `出口` 自动故障切换组，组内保留多个候选节点。直连和拦截规则各自生效，AI 可用性仍参与节点评分。

| 用途 | 宿主机默认地址 |
| --- | --- |
| Zashboard | `http://<主机地址>:19091`，发布到所有 IPv4 接口 |
| 内核管理与规则更新 | `http://<主机地址>:19091/#/core` |
| Mihomo API | `http://127.0.0.1:19090` |
| HTTP / SOCKS 代理 | `127.0.0.1:17897` |
| DNS | `5353/TCP` 和 `5353/UDP`，默认发布到所有 IPv4 接口 |

## 首次部署

1. 使用 `install -m 600 .env.example .env` 创建配置，填写 `DEV_API_SECRET`。
2. 新卷使用 `tools/seed_dev.sh` 导入 Geo 数据和订阅清单。Geo 目录应包含 `geoip.metadb` 与 `geosite.dat`。已有卷直接进入第 3 步。

   ```bash
   GEO_SRC=/path/to/geo-data SUBS_SRC=/path/to/subscriptions.yaml bash tools/seed_dev.sh
   ```

   省略 `SUBS_SRC` 会写入离线测试订阅。播种会覆盖目标卷中的订阅清单。自定义卷时，把同一个 `MIHOMO_DATA_VOLUME` 值写入 `.env` 并作为环境变量传给播种命令。

3. 构建并启动 Panel。

   ```bash
   docker compose -f compose.example.yaml up -d --build
   docker compose -f compose.example.yaml exec panel panelctl status
   ```

4. 打开面板，使用自动填入的同源后端 `/mihomo-api`，输入 `.env` 中的 `DEV_API_SECRET`。内核停机时可从设置页或首次连接页进入「内核管理」。

默认数据卷为 `mihomo-stack_data`，通过 Compose 的外部卷声明接入。空卷按 `MIHOMO_INITIAL_VERSION` 从官方 Release 下载内核，并使用预置规则清单生成初始配置。第一次生成配置需要可用的订阅和规则文件。

## 启动策略与订阅

主内核的模式、日志、DNS、嗅探和 Geo 更新策略保存在数据卷的 `/data/panel/mihomo-base.yaml`。首次启动从[镜像内的默认模板](../panel/mihomo-base.yaml)复制，之后重建或升级镜像会继续使用卷里的文件。编辑模板后可重启内核或刷新配置使其生效。Panel 生成运行配置时加入部署入站参数、API 密钥、订阅节点和已启用的规则。最近通过验证的主内核和探测配置保存在 `artifacts/`，供离线启动与校验。

订阅链接保存在卷内的 `secrets/subscriptions.yaml`，可从「内核管理」的「订阅管理」添加、启用、停用和删除。「设置 → 后端 → 内核运维」中的「自动故障切换」默认开启。开启时面板锁定手动选节点，诊断页读取 Mihomo 的选路和探测结果。关闭后可手动选节点。手选节点失效时，Mihomo 仍按出口组的健康检查结果选路。开关状态保存在卷内的 `panel/settings.json`。

部署按环境选择网络参数。`MIHOMO_PANEL_IPV4` 留空时由 Docker 分配容器 IP。使用 `MIHOMO_DNS_BIND` 和 `MIHOMO_DNS_PORT` 调整宿主 DNS 监听地址和端口。Panel 镜像可通过 `ZASHBOARD_IMAGE` 选择，Compose 默认从本仓库构建 `zashboard-autofallback:managed`。

## 日常运维

用以下命令检查 Panel、内核和规则。对代理发起请求可以单独验证数据面。

```bash
docker compose -f compose.example.yaml ps
docker compose -f compose.example.yaml exec panel panelctl status
docker compose -f compose.example.yaml exec panel panelctl validate
curl --noproxy '' --proxy http://127.0.0.1:17897 -fsS -o /dev/null -w '%{http_code}\n' \
  https://www.gstatic.com/generate_204
```

`/healthz` 检查 Panel 管理服务。用 `panelctl status` 确认内核状态为 `running`，用 `panelctl validate` 检查配置和规则。成功通过上述代理请求时返回 `204`。

- **启停内核**可在「内核管理」操作，也可运行 `panelctl start`、`stop` 或 `restart`。手动停止状态会随数据卷保留。
- **刷新节点**用 `panelctl refresh --skip-score` 更新订阅与配置。完整刷新可以省略 `--skip-score`。
- **升级内核**在管理页填写正式版本标签，或运行 `panelctl upgrade <tag>`。切换失败时会尝试恢复原版本，可用 `panelctl rollback` 切回记录的上一版本。
- **重建 Panel**在仓库根目录执行 `docker compose -f compose.example.yaml up -d --build panel`。已有内核版本与规则从数据卷加载。

以上 `panelctl` 子命令都通过 `docker compose -f compose.example.yaml exec panel panelctl …` 执行。

## 更新规则集

首次运行会将 [MetaCubeX 大陆白名单](../rules/metacubex-mainland.yaml) 写入卷内 `rules/active.yaml`。Panel 将本地规则和白名单依次写入主配置。大陆域名和纯大陆 IP 走直连，私网保持直连，其他流量走 `出口`。大陆和海外名单重叠时，海外名单优先。Mihomo 用本地 `geosite.dat` 和 `geoip.metadb` 匹配这份清单。已有部署可以保留本地规则，切换到这份预置。

```bash
docker compose -f compose.example.yaml exec panel panelctl official-rules
```

自定义清单引用的 HTTP 规则文件保存在 `cache/rule-providers/`。距上次成功检查满 24 小时后，订阅刷新会重新下载已引用的文件。新文件通过验证后随配置热重载，失败时继续使用已验证的版本。

在「内核管理 → 规则集」输入公开 HTTPS 链接并点击「更新规则」，也可运行下列命令。链接指向包含 `rules` 和可选 `rule-providers` 的 Clash YAML。面板会下载引用的规则文件，校验配置，热重载，并在确认规则可用后保存。更新失败时会保留原规则。要重新拉取同一来源，再提交一次链接即可。

```bash
docker compose -f compose.example.yaml exec panel panelctl rules 'https://example.com/rules.yaml'
```

在同一页的「本地规则」中每行填写一条 Mihomo 规则，例如 `DOMAIN,example.com,DIRECT`。本地规则在当前清单之前匹配。旧预置在两者前面还有项目固定规则。可用目标为 `DIRECT`、`出口`、`REJECT`、`REJECT-DROP` 和 `PASS`。如果本地规则引用 `RULE-SET`，规则清单需要提供对应定义。

本地规则保存在数据卷的 `rules/active.yaml` 中，随订阅刷新、上游清单替换和 Panel 重建保留。保存空内容即可清空本地规则。也可用命令从标准输入保存。

```bash
docker compose -f compose.example.yaml exec -T panel panelctl local-rules - < local-rules.txt
```

## 迁移旧部署

备份旧部署的 `.env` 和数据卷并停止旧服务。在本仓库配置相同的 `DEV_API_SECRET`、端口和数据卷后启动 Panel。默认项目名和卷名分别为 `mihomo-stack` 和 `mihomo-stack_data`。首次启动会复用已验证的规则文件，并将旧代理组收敛为 `出口`。通过上述运维命令验收后再清理旧工作区。

## 备份与恢复

停止 Panel 后备份，确保内核缓存、规则和配置来自同一时点。若部署用了自定义卷名，替换以下命令中的 `data_volume`。备份含订阅凭据、节点配置和 `.env`，存放目录权限为 `0700`。

```bash
data_volume=mihomo-stack_data
install -d -m 700 backups
backup_dir=$(mktemp -d "$PWD/backups/mihomo.XXXXXX")
install -m 600 .env "$backup_dir/panel.env"
docker compose -f compose.example.yaml stop panel
docker run --rm --network none \
  --mount "type=volume,source=$data_volume,target=/data,readonly" \
  --mount "type=bind,source=$backup_dir,target=/backup" \
  alpine:3.24 sh -ec 'umask 077; tar -C /data -czf /backup/panel-data.tar.gz .; gzip -t /backup/panel-data.tar.gz'
docker compose -f compose.example.yaml start panel
```

恢复时使用一个尚未存在的卷名。将 `backup_dir` 指向选定的备份目录。

```bash
backup_dir=/path/to/backup
restore_volume=mihomo-stack_restore
if docker volume inspect "$restore_volume" >/dev/null 2>&1; then
  printf 'Volume already exists: %s\n' "$restore_volume" >&2
  exit 1
fi
docker volume create "$restore_volume"
docker run --rm --network none \
  --mount "type=volume,source=$restore_volume,target=/data" \
  --mount "type=bind,source=$backup_dir,target=/backup,readonly" \
  alpine:3.24 sh -ec 'gzip -t /backup/panel-data.tar.gz; tar -C /data -xzf /backup/panel-data.tar.gz'
```

使用备份中的 `panel.env` 恢复宿主配置，将 `.env` 的 `MIHOMO_DATA_VOLUME` 设置为恢复卷名，然后重建 Panel。已有内核、已验证配置和规则文件随卷恢复，可用于离线启动。使用 `panelctl status` 和 `panelctl validate` 验收。需要回退时，将 `MIHOMO_DATA_VOLUME` 设回原卷名后重新启动 Panel。

## 开发校验

在 Python 环境中安装 `requirements-dev.txt` 后，运行 `python3 -m unittest discover -s tests`。将 `MIHOMO_TEST_BIN` 指向已安装的 Mihomo 可执行文件可同时运行真实内核流量测试。

参阅 [数据卷内容](panel-data.md)。
