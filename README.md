# Pelicans Per Month 🎪🐦

[![Live Dashboard](https://img.shields.io/badge/Live_Dashboard-GitHub_Pages-143f38?logo=githubpages&logoColor=white)](https://klarkxy.github.io/pelicans-per-month/)
[![PPM](https://github.com/klarkxy/pelicans-per-month/actions/workflows/ppm.yml/badge.svg)](https://github.com/klarkxy/pelicans-per-month/actions/workflows/ppm.yml)
[![Submission CI](https://github.com/klarkxy/pelicans-per-month/actions/workflows/submission.yml/badge.svg)](https://github.com/klarkxy/pelicans-per-month/actions/workflows/submission.yml)
[![Python 3.11+ · Chromium 渲染验收](https://img.shields.io/badge/Python_3.11%2B-Chromium_%E6%B8%B2%E6%9F%93%E9%AA%8C%E6%94%B6-227563?logo=python&logoColor=white)](#本地复算)

> **纯娱乐，不构成任何购买建议。**
>
> 开卷挑战，允许返工。只用达标作品统计产量，不统计成功率。

**你的 AI 订阅，一个月能画多少只骑独轮车、抛接三球的鹈鹕？**

脱胎于经典的「鹈鹕骑自行车（Pelican on a Bicycle）」测试，**PPM v1** 直接拆掉一个轮子换上独轮车，再给鹈鹕塞进红、黄、蓝三个杂技球！

这里不考「一发入魂」，而是**开放创作 + 全开卷硬核验收**：画风、构图、车轮尺寸、动作编排全都放开，没有预填抛物线公式也没有死板的圆点模板——全靠模型自己画出真正会踩踏板、会挥动双翅抛接三球的鹈鹕，并闯过无头 Chromium 真实渲染的 **9 项硬门禁**。最后我们只关心一件事：**为了交出这只活蹦乱跳的杂技鹈鹕，一共烧了多少 Token、花了几分钟？**

**[🎪 围观月产量榜与默认图鉴 ↗](https://klarkxy.github.io/pelicans-per-month/)**　·　**[⚡ 30 秒让 Agent 投一只 →](SUBMISSION_PROMPT.md)**　·　[题面与技术契约](TASK.md)　·　[9 项公开验收](acceptance.py)　·　[规则与换算说明](SPEC.md)

---

## 这只鹈鹕要完成什么绝活？

画风完全自由，但每只作品都要经由 Layer A 安全净化（[svg_v1.py](svg_v1.py)）与 Layer B 隔离 Chromium 渲染探针（[render_probe.py](render_probe.py) + [acceptance.py](acceptance.py)）验证 **9 项公开硬门禁**：

- **🛡️ 安全白名单与真实可见性（`structure` / `visibility`）**：单文件离线无脚本 HTML/SVG，16 个语义角色齐全、允许自由嵌套与合法 SMIL 形变/变换，且每个角色都在真实像素上清晰可见（杜绝常驻遮挡与同色伪装）。
- **🐦 特征鲜明的鹈鹕与真实踩踏（`bird_beak` / `wheel_road` / `pedals` / `pedaling`）**：鹈鹕长喙与喉囊轮廓清晰；车轮带可追踪纹理顺时针转动，路面带纹理按 `v_ground ≈ v_center − ωR` 无滑移后退；双腿双脚通过真实着色面积接触跟随双踏板整周踩踏（拒绝 1px 细丝桥接和静态大色块）。
- **🔴🟡🔵 双翅交替抛接三球与无缝循环（`wings` / `juggling` / `loop`）**：双翅锚定躯干并真实挥动，交替抛接红、黄、蓝三球完成左右往返与重力抛物线飞行，且具备明显的多球同时腾空窗口（拒绝串行单球伪杂技），跨 6 秒接缝平滑衔接无瞬移。
- **🎞️ 安全矢量动态预览与客观物理遥测**：GitHub Pages 主预览使用 Layer A 严格白名单重建、剥离静态 HTML 的规范 SVG（`<img src="previews/<sample>.svg">`，原生 60 FPS，浏览器 `<img>` 沙箱阻断脚本与外部加载），并附带 CI 离线渲染的 6 帧非谐波关键时刻总览图（`_strip.png`），**绝不直接发布原始投稿 HTML**；作品页附带客观连续物理遥测（扫掠幅度、腾空占比等，不打分、不设徽章）。

## 三层分层：正式榜 / 默认图鉴 / 实验记录

安全合规但还没全过 9 项门禁？依然可以合入留档，避免幸存者偏差，但**默认图鉴和正式榜只展示真正通过 9/9 硬门禁的达标作品**：

| 最终交付 | 正式月产量榜 (`ranked`) | 默认图鉴 (`gallery`) | 实验记录归档 (`archive`) |
| --- | --- | --- | --- |
| 9/9 通过、计量完整、`setup: clean` 且上游有同客户端换算依据 | 🏆 计入（如实标出 `low` / `medium` / `high`） | 🎪 展示 | — |
| 9/9 通过，但 `setup: custom`、计量缺失或上游暂缺订阅/标价 | 不计入 | 🎪 展示（注明原因） | — |
| Layer A 安全与格式合规，但未全过 9 项硬门禁 | 不计入 | 不展示 | 🧪 收录至可折叠「实验记录（未达标归档）」并列出失败门禁 |
| 不安全、格式错误、重复、抄袭、外部模型代打或伪造 | 🚫 拒收或移除 | 🚫 拒收或移除 | 🚫 拒收或移除 |

## 30 秒投一只

**[📋 复制整段提示词给本地 Agent →](SUBMISSION_PROMPT.md)**　·　**[🧰 内置纯净跑分 Skill](skills/ppm-submit/SKILL.md)**　·　[手动投稿指南](CONTRIBUTING.md)　·　[题面原文](prompt.txt)　·　[规则与换算说明](SPEC.md)

1. **先备好本机浏览器验收环境**：`pip install -r requirements.txt && python3 -m playwright install chromium`（在计时前完成，不计入作画耗时）。
2. **表层用什么 Agent 都行，按内置 Skill 纯净拉起底层 CLI 开跑**：把提示词交给手头的任意本地 Agent，它只当考官与裁判不自己下场画——自动按 [skills/ppm-submit/SKILL.md](skills/ppm-submit/SKILL.md) 建好隔离空沙箱、查 CLI 配方纯净拉起底层客户端、用内置 `parse_usage.py` 归一化四栏 Token，并产出 `pelican.html` 与 `metadata.json`。（也支持按 [手动投稿指南](CONTRIBUTING.md) 自己编排。）
3. **自动终审合入**：向 `submissions` 分支提 PR，Submission CI 会在隔离的 Chromium 环境下执行完整的 Layer A + Layer B 9 项验收（绝不在仅预检状态下合入），校验通过后自动合入，坐等每日发榜！

## 榜单指标怎么读

前往 **[月产量排行与默认图鉴](https://klarkxy.github.io/pelicans-per-month/)** 查看最新榜单与作品卡片，或在 [Actions → PPM](https://github.com/klarkxy/pelicans-per-month/actions/workflows/ppm.yml) 下载最新 `ppm-report`（含 `report.json` 与上游版本号）。单份纯净达标样本且上游有换算依据即可按 `low` 档上榜展示，欢迎继续补样校准中位数并提升置信度。

| 指标 | 读法 |
| --- | --- |
| **PPM** | 假定整个月的订阅额度全拿来画鹈鹕，理论上每月约能画几只 |
| **per_usd** | 每花 1 美元月费对应的理论鹈鹕只数 |
| **PPH** | 单会话连续作画、不计限流时，每小时约能画几只 |

榜单按「模型 × 客户端 × 思考强度」聚合：只在同客户端支持相同模型的套餐之间换算。自由比较可手动开启「跨客户端估算」，用来源客户端的实际消耗推算其他套餐的理论产量。开关默认关闭，分享链接与本地配置不会自动开启它；共享额度的套餐各自独立估算，不能相加。月费、额度、置信度、负载与计价权重来自 [Fei-Craft/real-api-pricing](https://github.com/Fei-Craft/real-api-pricing)，PPM 独立维护样本与换算方法。

<details>
<summary><strong>🕒 每日更新与安全预览说明</strong></summary>

- **投稿通道**：从 `submissions` 分支创建新分支，PR 目标选 `submissions`。非草稿投稿经 Submission CI 完成完整 Chromium 验收后自动合入。
- **每日发榜**：北京时间每天 `00:00` 自动汇总新投稿并使用最新上游价格重算榜单（即使当天没有新投稿也会同步最新价格；GitHub 定时调度可能存在延迟）。
- **安全双预览**：网站主图鉴使用 Layer A 严格白名单重建的纯静态 HTML 无关规范 SVG（`_site/previews/*.svg`，通过 `<img src="previews/<sample>.svg">` 沙箱以原生 60 FPS 播放，拦截脚本与外部资源加载），并附带隔离 Chromium 离线渲染的 6 帧非谐波关键时刻总览图（`_site/previews/*_strip.png`，`0 / 0.5 / 1.25 / 2.25 / 3.5 / 4.75` 秒），绝不向 GitHub Pages 发布原始投稿 HTML。

</details>

<details>
<summary><strong>🧾 report.json 字段与置信度细节</strong></summary>

线上页面顶部与 [PPM 发布工作流](https://github.com/klarkxy/pelicans-per-month/actions/workflows/ppm.yml) 的 `ppm-report` 产物均提供完整 `report.json`（含七个顶层列表）：

- `works`：收录的全部作品，包含 9 项门禁结果（`checks`）、连续物理遥测（`profile`）、验收状态（`evaluation_status`）与原因（`reasons`）。
- `ranked`：同客户端可换算组合的正式榜条目，按样本/作者数与离散度如实标注置信度（`high`：≥10 份样本且 ≥3 位作者；`medium`：≥5 份样本且 ≥2 位作者；`low`：≥1 份样本且 ≥1 位作者；`n ≥ 3` 且 `Q3 − Q1 > 50% × M` 时降一级，最低保留 `low` 档不移出榜单）。
- `projections`：仅供自由比较手动启用的跨客户端估算，含来源客户端和样本，不进正式榜。
- `estimates`：保留为空列表以保持数据结构向后兼容。
- `gallery`：默认图鉴作品 ID 列表（9/9 全部通过的达标作品）。
- `archive`：实验记录归档 ID 列表（安全与格式合规但未全过 9 项门禁的作品，不进默认图鉴和任何榜单）。
- `skipped`：无法换算（缺订阅套餐、缺分项价、非等比分档、无限额、带促销期限、无月费或可用样本均含无价缓存写等）而未出数的套餐组合及原因。

完整计数、缓存 Token 归一化与换算公式见 [SPEC.md](SPEC.md)。

</details>

## 本地复算

需要 **Python 3.11+**、**Git** 与锁定版本的 Playwright Chromium 依赖（Windows 用户可将下方命令中的 `python3` 替换为 `python`）：

```sh
pip install -r requirements.txt
python3 -m playwright install chromium
python3 ppm.py --require-browser
python3 -m unittest -v
git clone --depth 1 --filter=blob:none --sparse https://github.com/Fei-Craft/real-api-pricing.git .rap
git -C .rap sparse-checkout set --no-cone data/adopted.csv data/conventions.json
python3 ppm.py --require-browser .rap > report.json
```

之后用 `git -C .rap pull --ff-only` 拉取最新上游价格即可；如果本地已有 `Fei-Craft/real-api-pricing` 仓库，直接把它的路径传给 `ppm.py` 就行。

## 本地预览交互首页

在上面的本地复算生成 `report.json` 后，使用 Node.js 22 和 npm 构建静态资源。

```sh
git -C .rap rev-parse HEAD > upstream.txt
npm ci --ignore-scripts
npm test
python3 build_site.py
npm run build
python3 -m http.server 8000 --directory _site
```

访问 http://localhost:8000/ 。Python 每次构建会重建 `_site`、写出 Layer A 白名单重建的规范 SVG 预览并离线渲染 6 帧关键时刻总览图，请在它之后执行前端构建。资源随站点发布，浏览器只读取同源报告与预览资源。关闭脚本或报告加载失败时仍可查看静态榜单、默认图鉴与实验归档。

- **排行榜**默认精确匹配 `high`。价格轴从各套餐起购价绘制阶梯线，可按预算查看整份数量、实际月费和产量，关闭叠加后显示单份散点。时间轴展示 0–24 小时的单实例累计产量，默认 8 小时，完全重合的曲线合并显示，图例保留每档套餐的额度使用比例。拖动游标查看排名，图例同步显示规范 SVG 动态缩略图，点图例查看样本，「本榜图鉴」汇总当前比较对象的作品。
- **自由比较**只显示至少 1 份的套餐，调高预算会恢复符合条件的行。统一预算默认按小数份等价折算，也可选择整份统一。每格展示对应的动态缩略图，「本表图鉴」按样本去重并列出关联套餐。相对倍率以当前可见首行为基准。分享链接仅记录选择，打开时重新读取当期报告。
- **图鉴**默认只展示 9/9 硬门禁全部通过的达标作品，支持按模型、作者、客户端、思考档筛选，并在作品详情抽屉展示动态预览、6 帧总览条带、客观物理遥测（`profile`）与缓存分析。未通过 9 项门禁的安全作品单独收纳在页面底部的可折叠「实验记录（未达标归档）」中。

报告中的 `ppm_ratio` 与 `speed_ratio` 是分子、分母的十进制整数字符串对，分别表示未取整的每月与每小时产量。多份订阅按独立额度线性叠加后取整，不放大速度、样本数或置信度。
