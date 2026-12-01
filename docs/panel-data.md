# Panel 数据卷

`compose.example.yaml` 将外部 Docker 卷挂载到 Panel 的 `/data`。默认卷名为 `mihomo-stack_data`。用 `MIHOMO_DATA_VOLUME` 指定其他卷。宿主配置 `.env` 与数据卷分别存放。

## 目录与内容

| 卷内路径 | 用途 |
| --- | --- |
| `panel/mihomo-base.yaml` | 可编辑的主内核启动模板，首次启动从镜像复制 |
| `panel/settings.json` | Panel 的自动故障切换开关，默认开启 |
| `runtime/versions/<tag>/mihomo` | 已安装的内核可执行文件 |
| `runtime/state.json` | 当前及上一内核版本、是否应启动内核 |
| `secrets/subscriptions.yaml` | 持久化的订阅链接、顺序和启用状态，可能含订阅凭据 |
| `secrets/local-nodes.yaml` | 手工配置的节点 |
| `assets/` | 用于启动的 `geoip.metadb` 与 `geosite.dat` |
| `rules/active.yaml` | 已生效的规则清单、来源和固定的规则文件引用 |
| `cache/rule-providers/` | 校验通过的本地规则文件 |
| `cache/cache.db` | Mihomo 管理的缓存与节点选择等状态 |
| `artifacts/config.yaml`、`artifacts/probe-config.yaml` | 最近通过验证的主内核与探测内核配置，供离线恢复 |
| `artifacts/scores.json`、`artifacts/purity.json` | 最新的评分与纯净度结果 |
| `archive/` | 评分和纯净度压缩快照，各最多保留 7 份 |
| `probe/` | 按需启动的探测进程使用的目录 |
| `subscription-cache/` | 每个订阅源最近一次通过验证的内容 |
| `diagnostics/state.json`、`run.log` | 诊断快照与巡检日志 |
| `last-failure/` | 设置 `KEEP_FAILURE=1` 时记录刷新失败状态 |

## 维护约定

- 根据 [订阅清单 schema](../schemas/subscriptions.schema.json) 编辑订阅文件。订阅顺序影响同分节点和未评分节点的顺序。评分快照索引使用节点名称，改名后原有分数和选中记录可能不再对应。
- `panel/mihomo-base.yaml` 和 `panel/settings.json` 随数据卷保留。`artifacts/config.yaml` 由 Panel 根据卷内模板、部署参数、订阅和规则生成，包含运行时解析出的节点。要更新订阅和规则，请使用面板对应的管理入口。规则清单与本地规则文件需一起备份和恢复。
- 评分与纯净度默认有效期为 12 小时。过期的评分快照会被忽略，节点按订阅顺序排列。
- 文件级更新使用临时文件和原子替换。规则更新会在确认热重载及规则加载成功后保存清单，Panel 可在启动时恢复中断的规则更新。
- 卷及备份可能含订阅凭据和节点密码。备份宿主 `.env` 与整个数据卷，并限制访问权限。

参阅 [部署指南的备份与恢复步骤](managed-panel.md#备份与恢复)。
