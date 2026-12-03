# Zashboard 托管 Mihomo

从 `zashboard-autofallback` 仓库根目录使用 `compose.example.yaml`。Compose 项目 `mihomo-stack` 由 `panel` 管理内核、订阅、分流规则、节点评分和故障切换。Panel 保留完整候选池，每次向正式 Mihomo 发布一份配置，包含当前出口节点和合并后的内联规则。

| 用途 | 宿主机默认地址 |
| --- | --- |
| Zashboard | `http://<主机地址>:19091`，发布到所有 IPv4 接口 |
| 内核管理与规则更新 | `http://<主机地址>:19091/#/system/core` |
| Mihomo API | 同一地址下的 `/mihomo-api/`，例如 `http://127.0.0.1:19091/mihomo-api/version` |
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

4. 打开界面，输入 `.env` 中的 `DEV_API_SECRET`。浏览器自动使用当前地址的 `/mihomo-api/` 连接容器内核。内核停机时，登录后进入「内核管理」。

默认数据卷为 `mihomo-stack_data`，通过 Compose 的外部卷声明接入。空卷按 `MIHOMO_INITIAL_VERSION` 从官方 Release 下载内核，并使用预置规则清单生成初始配置。第一次生成配置需要可用的订阅和规则文件。

## 启动策略与订阅

### 单节点托管改造计划

1. 并行开发面板的候选节点与健康度逻辑、规则编译、GUI。面板按组管理订阅与规则来源，按明确顺序合并自定义覆盖。正式内核每次发布收到一份完整配置和一个节点。
2. 在新栈卷内导入订阅、当前出口和本地覆盖。先校验候选配置，再发布到正式内核。发布失败时由事务恢复上一版运行配置。
3. CI 验证规则优先级、来源故障、节点退化切换、数据迁移、真实内核加载和 GUI 操作。验证通过后只更新 `mihomo-stack` 的 `panel`，沿用现有卷、代理端口和 DNS 地址。

默认规则来自 MetaCubeX。用户可主动启用其他 HTTPS 来源。大陆白名单与海外集合重叠时走代理，域名流量按域名分类，无可识别域名的连接才按大陆 IP 白名单分类。

主内核的监听、DNS 和嗅探基于数据卷的 `/data/panel/mihomo-base.yaml`。首次启动从[默认模板](../panel/mihomo-base.yaml)复制，之后重建镜像会继续使用卷内模板。模板变更在下一次配置发布时生效。已验证的主配置和 Panel 的私有探测配置保存在 `artifacts/`，供离线启动、评分和校验。

「订阅」管理来源和节点预览，「分流规则管理」管理规则组及本地覆盖，「代理」选择和检测节点。来源的新增、停用和排序先保存为草稿，点击「应用」发布。界面显示订阅主机名，链接及凭据保存在卷内的 `panel/managed.json`。

自动模式下，Panel 在当前节点连续三次健康检查失败或持续明显慢于一个可用备选时切换。手动模式下可设定偏好节点，确实失效时同样使用通过探测的备选。已恢复的节点仍在候选池中。

「诊断 → 节点巡检」显示每一轮检测的候选节点数。接管记录含原出口、新出口、首次观测到的故障时间，以及新出口首次通过主动 HTTP 204 检查的确认时间。

部署按环境选择网络参数。`MIHOMO_PANEL_IPV4` 留空时由 Docker 分配容器 IP。使用 `MIHOMO_DNS_BIND` 和 `MIHOMO_DNS_PORT` 调整宿主 DNS 监听地址和端口。Panel 镜像可通过 `ZASHBOARD_IMAGE` 选择，Compose 默认从本仓库构建 `zashboard-autofallback:managed`。

混合端口在容器内监听 `7897`，Compose 默认发布为宿主的 `127.0.0.1:17897`。修改 `DEV_MIXED_PORT` 时，页面按实际发布端口显示客户端配置。自定义 Compose 端口映射时，将 `PANEL_MIXED_PUBLISH_ADDRESS` 和 `PANEL_MIXED_PUBLISH_PORT` 同步为发布地址和端口。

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

Web 界面和 Mihomo API 共用容器的一个管理端口。通过宿主机或局域网直连 `19091` 即可使用界面和 API。宿主机反向代理只负责远程浏览器访问。

容器内的 `panelctl` 通过容器回环地址控制本地管理进程。卷中已有内核和已验证配置时，可离线启停、重启和校验内核。首次下载内核、更新未缓存的版本，以及从上游刷新订阅或规则需要相应的网络连接。

## 更新规则集

默认来源为 MetaCubeX 发布的域名和 IP 列表，Panel 将同一版本的列表编译为内联规则。匹配顺序为私网、本地覆盖、启用的自定义规则组、官方分流。大陆和海外域名集合重叠时走代理。大陆 IP 白名单匹配无可识别域名的连接，其余流量走 `出口`。

规则来源支持公开 HTTPS 地址、`domain` 或 `ipcidr` 行为和 YAML、文本或 MRS 格式。本地覆盖支持 `DOMAIN`、`DOMAIN-SUFFIX`、`IP-CIDR` 和 `IP-CIDR6`，以每行一条规则配置 `DIRECT` 或 `出口`。规则下发失败时继续使用已验证的配置。

GUI 中先在「合并预览」核对候选顺序，再点击「确认应用」。规则草稿和未发布的订阅草稿在同一次操作中发布。仅有订阅草稿时可直接应用。

```bash
docker compose -f compose.example.yaml exec panel panelctl preview-rules
docker compose -f compose.example.yaml exec panel panelctl apply --preview <previewId>
```

`previewId` 位于预览结果的 `job.result` 中，有效期 10 分钟。纯订阅草稿可直接运行 `panelctl apply`。

### 旧版多节点内核模式

设置 `PANEL_MANAGED_SINGLE_NODE=0` 的部署使用 [MetaCubeX 大陆白名单预置](../rules/metacubex-mainland.yaml)，通过本地 GeoData 匹配规则。已有部署可保留本地规则并切换到该预置。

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

在已有 `mihomo-stack` 更新 `panel` 时沿用原数据卷、管理入口及 API 凭据。旧脚本如果直接使用 `127.0.0.1:19090`，请改为 `http://127.0.0.1:19091/mihomo-api`，或替换为实际配置的 `DEV_PANEL_PORT`。可用 `PANEL_MIGRATION_ACTIVE` 传入当前 `出口` 正在使用的节点名。首次启动导入已配置订阅、候选节点和支持的本地覆盖。需要人工确认的旧规则会显示在本地规则页。通过 `panelctl validate`、代理探针和面板候选列表确认迁移结果。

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
