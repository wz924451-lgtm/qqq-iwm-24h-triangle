# QQQ / IWM 5分钟统一三角形 V1.0
仅形态监控、不自动下单。替换原 qqq-iwm-24h-triangle 三角扫描任务；不影响该仓库日历监控，也不影响 qqq-5m-triangle 仓库盘前最强股任务及 stock-scanner。
本版几何检测重新设计，非 ajaygm18/chart 原版算法；原 pattern_detection.py 可保留，统一扫描器不调用它。

## 更新现有仓库
1. 在 https://github.com/wz924451-lgtm/qqq-iwm-24h-triangle 中，将解压后根目录的 scanner.py、geometry.py、test_scanner.py、requirements.txt、README.md 添加或替换到 main 分支。
2. 将压缩包内 .github/workflows/triangle_24h.yml 的内容替换现有同名工作流，不要再创建一个新的工作流。请最后提交工作流，避免扫描器与工作流不同步。不得将 .git、密钥或真实行情上传。
3. 保留现有 ALPACA_API_KEY、ALPACA_SECRET_KEY、DISCORD_WEBHOOK 三个仓库 Secrets；不需要公开其值。如果还没有就由本人在 GitHub Settings → Secrets and variables → Actions → Secrets 中添加。
4. Actions → QQQ IWM 5m Unified Triangle → Run workflow → test-notification。必须收到模拟图、日志显示 Discord通知已确认发送（服务端返回消息 ID）。这仅验证通知链路，不代表真实形态出现。
5. 正常交易时段 Run workflow → dry-run 验证实际行情、K线截止时间、feed 和候选数。随后 scan 正常运行。
6. 两项测试成功后，只停用 https://github.com/wz924451-lgtm/qqq-5m-triangle/actions/workflows/qqq_triangle.yml 的旧 QQQ 5m Stock-Pattern triangle 工作流（Actions → 对应工作流 → … → Disable workflow）。不要删除仓库或停用 “盘前最强股新闻监控”；不要停用另一仓库的 QQQ calendar。保留旧工作流以便回退。
7. 旧去重 triangle_state.json 不再使用，可以保留；新状态 triangle_unified_state.json 由工作流在成功通知后自动维护。状态仅保存触点哈希、日期时间和标的，不保存价格。状态写入失败会标记 workflow 失败；下一次可能重复发送，需查看日志。

## 核心逻辑
- QQQ、IWM 5分钟完整K线，至少两个上沿、两个下沿真实局部高低点。两根右侧K确认，不向过去回填报警。
- 四个以上交替触点、收敛且当前价格在上下沿之间、宽度和ATR合理、历史包含率至少90%，最多允许少量影线误差。不为画线而画线。
- 预计交点按直线外推，不是确定突破时刻。距离实际当前时间 0–8 分钟、最新行情有效、交点未到且尚未收盘才发一条图文提醒。每标的形态近似重复去重；提前突破会取消预警。由于确认时间、价格变化、调度延迟，可能无提醒或不足8分钟，不能保证每天固定次数。
- 图中蓝线为真实锚点外推，DC显示预计剩余、北京时间预计交点、触点、收缩百分比、上下沿、行情源和K线截止时间。不是入场或收益确认。
- 默认 basic_realtime，正常交易时段使用 IEX 实时单交易所行情，非全市场报价，缺K线不补；盘前/盘后 SIP 与夜盘 BOATS 按至少15分钟延迟仅诊断，不发送虚假的实时提醒，若数据权限不足会报告错误。此前 basic_delayed 变量自动兼容为这个模式。
- 如果已有实时 SIP/BOATS 权限，可设置 GitHub repository variable DATA_MODE=plus_realtime；没有权限不要更改。交易日历处理休市、早收盘；夜盘按 21:00–04:00 ET（含维护窗口）处理。各时段不拼接不同来源K线。
- 即使使用实时数据，GitHub cron 也是尽力调度，实际可能延迟很久或漏掉任务。不要把此免费工作流当作可靠实时期权入场工具。

## 更可靠的持续运行（可选）
如果有常开电脑或专用服务器，使用相同代码在本地设置三个环境变量后：
    python -m pip install -r requirements.txt
    python scanner.py --mode test-notification
    python scanner.py --loop
每60秒检查；仍只按5分钟完整K线检测。只选 GitHub 定时或持续运行其中一种，避免重复通知。需确保电脑不休眠、网络与行情权限正常。不要在命令历史或代码中留下凭证。持续运行也并非保证报警准时；无实时权限不能提供实时信号。

## 验证
    python -m unittest -v test_scanner
    python scanner.py --mode demo
均是本地模拟验证；真实 Alpaca 与 Discord 权限需在本人仓库验证。无真实交易胜率数据，不宣称高胜率。
