# 官方 MCP 接入与验证边界

来源：[麦当劳官方工具说明](https://open.mcd.cn/mcp/doc)、[官方 GitHub 指南](https://github.com/M-China/mcd-mcp-server)。实测字段以本轮远端响应为准。

- 固定服务地址 `https://mcp.mcd.cn`，Streamable HTTP，Bearer Token。客户端支持 JSON 或 SSE 响应，优先 `structuredContent`，必要时解析 `## Original Response` 后的 JSON。
- 只读白名单：`now-time-info`、`query-nearby-stores`、`query-meals`、`query-meal-detail`、`calculate-price`。没有任意工具调用 CLI，没有下单／取消／领券／兑换入口。
- 本版每个餐单一份套餐，到店自取 `beType=1, orderType=1`。不传该场景下无效的 beCode。
- 可售列表取本轮菜单分类中列出的 code，与 meals 详情映射交叉检查；不因为详情缓存有某 code 就当作在售。
- 仅匹配明确的餐品名／别名。不认名称相似就认为味道相同，不假定 code 跨套餐／单点可复用。
- 套餐从 rounds/choices 选项构造 roundList。配料组含 unselectedKey 时全量发送该组，保留其他默认选择；冰量单选组只发送目标值。key、code 取当前详情，不硬编码。
- 价格比较以 `calculate-price.data.price` 的整数分为准。菜单 currentPrice、diffPrice 只作信息，不能替代最终整单核价。
- 有选择不代表有库存保证；核价成功不代表全部特制被逐项回显，更不证明已出餐。第一版不发起订单验证。
- 本地规划、匹配和排序由代码完成，MCP 不提供口味记忆或相似度评分。

## 可复现回放

`--record /private/path/fixture.json` 只记录白名单内的公开门店、菜单、详情和核价结果，排除认证头、会话头及菜单 frequent。只在技术测试或用户明确需要记录时使用；不要把用户常用地点和私有餐单公开。

回放严格匹配工具名与参数，未命中报错，不自动填模拟值或偷偷联网。回放报告标注采集日期，生成时间与报价时间分开。

本轮报价／搜索上限会限制覆盖率。失败门店与预算外结果保留解释，不能让用户误以为所有门店均已完整检查。
