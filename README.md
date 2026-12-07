# QQQ / IWM 五分钟 24/5 三角形（第三方原算法）

原始项目：[ajaygm18/chart](https://github.com/ajaygm18/chart)，锁定 revision `fdbfc0ca1d127fa65802a71940251eff60b51ab7`。`pattern_detection.py` 与上游完全一致。使用原参数 `min_pattern_length=20`, `peak_prominence=0.02`，原 `find_peaks` 和原三角形分类函数直接计算。没有加自己的形态、评分、成交量过滤、收口计时、突破规则或止盈止损。只调用三角形分支。原作者采用收盘价波峰/波谷，斜率由首尾点计算；图上的两条线连接原算法的这些点。上游的置信分数不是胜率。原算法可能重复、识别过去已完成形态，不提供“交点前8分钟”的原生条件，因此本版本不承诺提前收口或突破报警。它仅用于独立形态交叉比较。

## 免费版和实际行情

- 默认 `DATA_MODE=basic_delayed`，使用 Alpaca 官方允许的至少15分钟延迟 SIP（白天及盘前盘后）+ BOATS（20:00–04:00 ET 夜盘）历史 5 分钟K线；为了避免最新数据权限边界，额外等1分钟再取整到5分钟。DC 每条消息注明行情截止时间和延迟。不能视为实时0DTE入场信号。
- 已有且明确具备 Alpaca Algo Trader Plus 的实时 SIP/BOATS 访问权限时，才可设置 repository variable `DATA_MODE=plus_realtime`。不会自动购买或升级订阅。即使付费，GitHub 调度仍可能延迟或丢任务。
- 使用美东交易日历，24/5（周日20:00至周五20:00），节假日按日历；缺失5分钟K线不补、不伪造。跨午夜和四种时段扫描滚动24小时，遇到数据缺口则从最新连续段开始。早收盘后仅使用实际存在的成交K线。
- GitHub 公开仓库标准 runner 免费，仍受平台使用限制；每5分钟触发仅表示请求调度，不保证准时。没有真实账户下单功能。
- 代码公开，不要公开API密钥、Webhook、实际行情文件。请核对行情数据许可，DC 仅自己有权使用数据的频道，尤其不要把行情图发送到公共收费/公开群。

## 安装（独立公开仓库，避免影响已运行的 Stock-Pattern）
1. 新建仓库 `qqq-iwm-24h-triangle`，选择 Public，并初始化 README。
2. 解压 ZIP。将 `scanner.py`, `pattern_detection.py`, `requirements.txt`, `UPSTREAM-README.md`, `UPSTREAM-LICENSE.txt`, `README.md`, `test_scanner.py` 上传至根目录。
3. 在根目录点“添加文件 → 创建新文件”，完整文件名输入 `.github/workflows/triangle_24h.yml`，粘贴对应 YAML 内容并提交。一定不能重复 `.github/workflows`。
4. 仓库设置 → 秘密和变量 → 操作 → 新的存储库密钥，建立 `ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `DISCORD_WEBHOOK`。请用新生成的有效密钥，不要把值写进代码。
5. 设置 → 操作 → 常规 → 工作流程权限，允许读写（状态文件用于去重）。如组织策略禁止写入，工作流会失败，不能保证去重。
6. 操作 → QQQ IWM 5m 24h original triangle → 运行工作流程 → `demo`，生成模拟图并上传测试制品。`test-notification` 会在已授权频道发送模拟图；`dry-run` 在有行情时检查真实数据（不发DC）；`scan` 为正常运行。首个 scan 建立去重基线，不推送历史形态；后续发现新结果才报警。
7. 保持默认分支工作流启用。免费版无需设置 DATA_MODE。

## 代码来源和权限
原项目 README 声明 MIT 授权，锁定版本未另附独立 LICENSE 文件。附上原 README、原作者归属和 MIT 标准条款。原始检测文件完全未改动。外层行情、定时、绘图显示、去重和DC是部署适配，不是作者算法。当前包已离线测试，真实行情权限与 Discord 发图仍需在你仓库验证。
