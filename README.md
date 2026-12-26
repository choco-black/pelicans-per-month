# Pelicans Per Month 🐦

> **纯娱乐，不构成任何购买建议。**
>
> 开卷施工，允许返工。只用达标作品统计产量，不考虑成功率。

**你的 AI 订阅，一个月能画多少只骑自行车的鹈鹕？**

脱胎于经典的「鹈鹕骑自行车」测试，PPM v1 直接把自行车拆掉一个轮子，再塞给鹈鹕三个球。你可以读全部测试，画错了就改。我们只问交付这一只用了多少 Token、花了多久。

**[v1 施工图](TASK.md) · [14 项公开验收](acceptance.py) · [施工计量规范](SPEC.md)**

| 最终交付 | 展览馆 | 正式榜 |
| --- | --- | --- |
| 文件安全合规，0～13 项通过或计量缺失 | 展出，列出失败原因 | 不计入 |
| 14 项全过，计量完整，缺少可靠价格或样本 | 展出 | 不计入 |
| 14 项全过，计量完整，有换算依据且最终置信度中或高 | 展出 | 计入 |
| 不安全、抄袭或伪造 | 拒收或移除 | 不计入 |

## 投一只

**[复制这段提示词给本地 Agent →](SUBMISSION_PROMPT.md)**　·　[手动投稿](CONTRIBUTING.md)　·　[测试与计算规范](SPEC.md)　·　[施工委托](prompt.txt)

每次只交两个文件。一个是原始 HTML，另一个记录模型、客户端、思考强度、耗时和 Token 分项。无需订阅截图、账号账单或价格。通过 API 生成也可以。

## 每天发布

[月产量排行与投稿记录](https://klarkxy.github.io/pelicans-per-month/) · [发布工作流](https://github.com/klarkxy/pelicans-per-month/actions/workflows/ppm.yml)

- 投稿从 **submissions** 分支创建，PR 目标也选 **submissions**。Submission CI 始终按 **main** 分支的最新可信规则校验，非草稿投稿通过后自动合入。开发改动单独投 **main**，不会自动合并。
- 北京时间每天 00:00 启动一次同步。只允许合入新增的成对投稿文件。冲突或检查失败会停止发布，保留原分支。GitHub 调度可能延迟。
- 发布流程始终从 **main** 构建并使用最新价格重算，即使没有新投稿也会刷新；每次推送 **main** 或发布完成后，工作流会自动把 **main** 同步回 **submissions**，避免双分支规则漂移。手动运行 PPM 会立即同步并发布。站点只输出独立的静态 SVG 预览文件（`_site/previews/*.svg`，懒加载），绝不执行投稿 HTML。
- 维护者首次在 Settings → Pages 选择 GitHub Actions。若设置部署分支限制，允许触发定时任务的默认分支。未启用时仍生成 github-pages 构建产物。

## 看结果

[Actions → PPM → 最新成功的发布运行 → ppm-report](https://github.com/klarkxy/pelicans-per-month/actions/workflows/ppm.yml) 可下载 report.json 和上游版本号。每天及合入后自动重算。首批样本不足时，榜单留空。

| 指标 | 读法 |
| --- | --- |
| PPM | 假定额度全用来画鹈鹕，每月约能画几只 |
| per_usd | 每美元月费对应的理论只数 |
| PPH | 单会话连续生成，每小时约能画几只，不考虑限流 |

works 包含所有作品和逐项验收原因。中、高置信度组合放进 ranked，低置信度单列 estimates；gallery 仅存作品 ID（不合格、计量不全或组内达标样本不足 3 份的作品）；无法换算或因离散度过大而降级低于低档的套餐组合在 skipped 解释原因。同一模型组会按上游所有提供该模型的套餐做理论映射，不代表该客户端官方支持或被允许用于全部套餐；额度共享的套餐每行独立估算，不能相加。

## 本地复算

Python 3.11+ 和 Git，无第三方 Python 依赖（Windows 用户可将命令中的 `python3` 替换为 `python`）。首次运行在仓库根目录执行以下命令。

```sh
python3 ppm.py
python3 -m unittest -v
git clone --depth 1 --filter=blob:none --sparse https://github.com/Fei-Craft/real-api-pricing.git .rap
git -C .rap sparse-checkout set --no-cone /data/adopted.csv /data/conventions.json
python3 ppm.py .rap > report.json
```

以后用 `git -C .rap pull --ff-only` 更新。已安装上游仓库时直接传它的路径即可。

月费、额度、置信度、负载与计价权重来自 [Fei-Craft/real-api-pricing](https://github.com/Fei-Craft/real-api-pricing)。PPM 独立维护样本与换算方法。
