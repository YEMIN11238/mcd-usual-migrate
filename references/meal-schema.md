# 餐单格式 v1

`examples/meal.json` 是明确标注的技术演示餐单，不代表任何用户的真实饮食偏好。

| 字段 | 含义 |
|---|---|
| version | 固定为 1 |
| name | 本地餐单名称；同名保存默认拒绝覆盖 |
| product_names | 用户明确允许的套餐名称，精确名称匹配，忽略空白和大小写 |
| budget_yuan | 可选，整单预算，元；最多两位小数 |
| components | 套餐的所有组成项，各轮次各一份 |
| components[].slot | 供用户理解的标签，例如主食、小食、饮料 |
| components[].name | 想保留的具体餐品；不只写“鸡肉堡”这样的宽泛类别 |
| components[].aliases | 可选，用户已确认的同一餐品名称别名；不等于替代品 |
| components[].required | 默认 true；true 时不能声明替代品 |
| components[].alternatives | 明确许可的替代餐品，每项最多 5 个。不是自动放宽规则 |
| components[].modifications | `{action: remove或set, target: 官方选项名称, required: true或false}` |

移除“烤味酱”使用 `remove`；选择“去冰”使用 `set`。若把去冰写成 remove，脚本拒绝，不能自行把冰量当可删除配料。

必须特制无法找到时整个候选失效。非必须特制无法找到时，结果会把保留默认列为一项改变，并要求用户接受后才能用于任何后续流程；本版没有交易流程。

预算不自动与卡费、优惠券面值抵消。币种固定人民币。代码不推断食物组成、味觉相似度或医疗意义。不能表达的条件需在比较前说明，不能将其伪装成已检查的硬约束。

本地库存餐单语义，不复用旧门店的 round id、商品编码或特制 key。脚本从目标门店实际详情重新构建这些参数。默认库目录权限 700、文件 600。不要把 `.mcd-private` 上传 GitHub。
