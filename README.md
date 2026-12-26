# Pelicans Per Month 🐦

**你的 AI 订阅，一个月能画多少只骑自行车的鹈鹕？**

大家都说这道题已经被训练烂了。那就换个问法。能画几只？

PPM 用同一个提示词收集成功作品，按每只的典型消耗估算订阅月产量。横轴看月费，纵轴看只数。失败和重试不计入，因此它衡量的是这道题的理论产能，不能外推到编程任务。

## 投一只

**[复制这段提示词给本地 Agent →](SUBMISSION_PROMPT.md)**　·　[手动投稿](CONTRIBUTING.md)　·　[测试与计算规范](SPEC.md)　·　[唯一绘画提示词](prompt.txt)

每次只交两个文件。一个是原始 HTML，另一个记录模型、客户端、思考强度、耗时和 Token 分项。无需订阅截图、账号账单或价格。通过 API 生成也可以。

## 看结果

[Actions → PPM → 最新成功的 main 运行 → ppm-report](https://github.com/klarkxy/pelicans-per-month/actions/workflows/ppm.yml) 可下载 report.json 和上游版本号。每天及合入后自动重算。首批样本不足时，榜单留空。

| 指标 | 读法 |
| --- | --- |
| PPM | 假定额度全用来画鹈鹕，每月约能画几只 |
| per_usd | 每美元月费对应的理论只数 |
| PPH | 单会话连续生成，每小时约能画几只，不考虑限流 |

只将中、高置信度放进 ranked。低置信度单列 estimates，样本不足进 gallery，无法换算的组合在 skipped 解释原因。额度共享的套餐每行独立估算，不能相加。

## 本地复算

Python 3.11+ 和 Git，无第三方 Python 依赖。首次运行在仓库根目录执行以下命令。

```sh
python3 ppm.py
python3 -m unittest -v
git clone --depth 1 --filter=blob:none --sparse https://github.com/Fei-Craft/real-api-pricing.git .rap
git -C .rap sparse-checkout set --no-cone /data/adopted.csv /data/conventions.json
python3 ppm.py .rap > report.json
```

以后用 `git -C .rap pull --ff-only` 更新。已安装上游仓库时直接传它的路径即可。

月费、额度、置信度、负载与计价权重来自 [Fei-Craft/real-api-pricing](https://github.com/Fei-Craft/real-api-pricing)。PPM 独立维护样本与换算方法。
