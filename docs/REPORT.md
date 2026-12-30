# 查报告 · 我的鹈鹕去哪了？

[返回首页](../README.md) · [换算规则](SPEC.md) · [本地复算](DEVELOPMENT.md)

从[网站](https://klarkxy.github.io/pelicans-per-month/report.json)读取当前报告，或在 [PPM 工作流](https://github.com/klarkxy/pelicans-per-month/actions/workflows/ppm.yml)中选择一次成功的发布，下载 `ppm-report`。其中 `report.json` 是该次计算结果，`upstream.txt` 是使用的价格仓库提交号。

## 按投稿目录名排查

以 `alice_20261226T091703Z` 为例，查找时去掉 `submissions/` 前缀。

1. **在 `works` 里找 `sample`。** 找不到就检查 PR 是否已合入 `submissions`，以及本次发布是否已包含这份提交。
2. **看 `evaluation_status` 和 `checks`。** 每项通过时值为 `null`，失败时给出原因。9 项全过的作品 ID 在 `gallery`，其余已收录作品 ID 在 `archive`。这两个列表互斥，合起来覆盖全部作品。
3. **看 `qualified` 和 `reasons`。** 例如 `custom` 作品即便 9/9 也只进图鉴。计量不全时核对耗时及四项用量。
4. **在 `ranked` 各行的 `samples` 里找作品 ID。** 有记录但页面没显示时，先检查思考档筛选，默认只看 `high`。没有记录时检查客户端映射、模型 ID 和缓存写单价。一行可能只使用该组的一部分样本。
5. **再看 `projections` 和 `skipped`。** 前者是跨客户端估算，来源客户端为 `group[1]`，只在自由比较中手动开启。后者记录无法换算的套餐组合及原因。兼容字段 `estimates` 保留为空列表。

## 套餐行怎么读

邮件代投稿的 `author` 为「匿名」，`sample` 使用不含账号的随机编号和代投准备时间。`n` 包括可用匿名稿，`authors` 仅统计不同的署名作者。有匿名样本时另给 `anonymous_samples`，代表该行实际使用的匿名样本数。

| 字段 | 含义 |
| --- | --- |
| `group`、`samples`、`confidence` | 模型、客户端、思考强度组成的分组，实际用到的作品 ID，以及置信度 |
| `usd`、`monthly_tokens`、`standard_mix`、`weights` | 月费、标准月额度、标准用量构成、相对计价权重 |
| `weight_source`、`weight_evidence` | 权重来源类型及上游相对文件路径。`metered` 为独立标价，`list_price` 为结构化标价，`quota_coefficients` 为套餐系数，`channel_price` 为渠道价，`subscription_note` 为订阅折算记录 |
| `quota_note` | 可选。当某档月额度按上游同池 1:1 关系临时派生时，注明来源与待上游补齐状态 |
| `ppm`、`per_usd`、`pph` | 每月鹈鹕产量（`PPM`）、每美元鹈鹕产量（`PPU`，字段名保留 `per_usd`）、单会话每小时鹈鹕产量（`PPH`） |
| `ppm_ratio`、`speed_ratio` | 未取整的月产量与小时产量。各用两个十进制整数字符串保存分子和分母，方便先叠加再取整 |

跳过的候选套餐行中，`client_matched=false` 说明该套餐与样本客户端不匹配。`unverified plan weights` 表示补充权重和已采纳套餐记录无法互相校验。`no subscription` 是该模型连订阅行都没有。

## 运动数据

作品的 `profile` 用来观察动作，不评分、不加权、不影响上榜。无法测量时记为 `null`，页面显示「—」。R 指拟合轮圈的**半径**。

| 字段 | 读法 |
| --- | --- |
| `wheel_radius_px` | 轮圈半径，单位为像素 |
| `wing_sweep_r` | 翼端扫过的距离，以 R 为单位 |
| `post_catch_wing_response_r` | 接球后翼端的位移，以 R 为单位 |
| `ball_airborne_ratio` | 三球平均腾空时间占比，0 到 1 |
| `max_simultaneous_airborne` | 同时在空中的球数峰值，0 到 3 |
| `mean_simultaneous_airborne` | 同时在空中的球数均值，0 到 3 |
| `velocity_smoothness_r_per_s` | 非冲击段球速跳变中位数，单位为 R/s |
| `eval_ms` | 验收程序耗时，单位为毫秒。作画耗时看 `duration_ms` |
