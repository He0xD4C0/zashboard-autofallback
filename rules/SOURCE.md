# 规则层来源与更新

## 默认规则

[大陆白名单](metacubex-mainland.yaml) 使用 MetaCubeX 发布的 `geosite.dat` 和 `geoip.metadb`。`geolocation-!cn` 优先于 `cn`，用来处理国内和海外分类重叠的域名。已识别的域名按域名规则选路，只有未识别域名的流量进入大陆 IP 判断。 [MetaCubeX 数据](https://github.com/MetaCubeX/meta-rules-dat) · [上游构建](https://github.com/MetaCubeX/meta-rules-dat/blob/master/.github/workflows/run.yml)

## 旧预置来源

* 上游仓库：`HenryChiao/MIHOMO_YAMLS`（AGPL-3.0），文件 `THEYAMLS/General_Config/HenryChiao/MihomoProMax.yaml`
* 本仓库以其中的 `rule-providers` 和 `rules` 为基础。策略组、DNS、端口等运行配置由本项目生成。
* 当前快照对应的上游提交：`39fc598d3ed20530da711f13ab6a7a2e98aa6cb7`（2026-11-20 抓取）
* 快照文件：[henrychiao.yaml](henrychiao.yaml)

## 游戏直连

`Games` 清单包含 `warthunder.com`、`gaijin.net` 等游戏域名，命中的 TCP 和 UDP 流量走 `DIRECT`。规则排在 Panel 生成的 Steam 专用规则之后、通用 UDP/443 拒绝规则之前。[666OS Games 域名清单](https://github.com/666OS/rules/blob/release/mihomo/domain/Games.txt)

纯 IP 的 Gaijin UDP 连接需同时匹配官方游戏端口和已核实的目的地址。三个网段来自 RIPE 注册记录。`89.149.224.35` 是部署中观察到的 `client-stats-lw-nl-02.gaijin.net` 地址。第三方托管的对战服务器可能需要补充地址。[官方游戏端口](https://support.gaijin.net/hc/en-us/articles/200070211--War-Thunder-game-ports)、[185.106.204.0/22](https://rdap.db.ripe.net/ip/185.106.204.0/22)、[78.138.44.0/24](https://rdap.db.ripe.net/ip/78.138.44.0/24)、[91.225.125.0/24](https://rdap.db.ripe.net/ip/91.225.125.0/24)

2026-11-27 对局掉线前，线上日志观察到 `50.115.13.72:20017/UDP` 落入代理出口。此地址由 Servers.com 托管，直连规则仅匹配本次观察到的 IP 和端口。[ARIN 地址登记](https://rdap.arin.net/registry/ip/50.115.13.72)

从面板导入新清单会替换当前清单。继续使用这组游戏直连规则时，导入的清单也应包含它们。

## 预置与更新

首次启动将默认清单复制到数据卷。Panel 随订阅刷新定期下载自定义清单引用的 HTTP 规则文件，验证后启用。旧预置的 Games 域名随上游更新，Gaijin 的纯 IP UDP 规则由旧清单维护。切换默认清单或导入自定义清单的操作见 [更新规则集](../docs/managed-panel.md#更新规则集) 和 [备份与恢复](../docs/managed-panel.md#备份与恢复)。

上游规则目标由 `panel/merge.py` 映射。国内及局域网类使用 `DIRECT`，拦截使用 `REJECT`，其他需要代理的流量统一走 `出口`。

刷新 `Direct` 时排除 `www.gstatic.com` 和 `connectivitycheck.gstatic.com`，这两个探测域名由 `Google` 规则匹配并走 `出口`。

## 许可

上游清单来自 AGPL-3.0 仓库。分发预置清单时保留本文件中的来源及许可说明。
