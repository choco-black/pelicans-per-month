# 投稿一只鹈鹕

**纯娱乐，不构成任何购买建议。** 推荐直接 [复制提示词给任意本地 Agent](SUBMISSION_PROMPT.md)，让它按内置的 [ppm-submit Skill](skills/ppm-submit/SKILL.md) 纯净隔离拉起底层 CLI 开跑并自动核算；也可按下面步骤手动编排。Windows 环境可将下文命令中的 `python3` 替换为 `python`。

1. **先安装本机浏览器验收依赖**（在开始作画计时前完成）：
   ```sh
   pip install -r requirements.txt
   python3 -m playwright install chromium
   ```
2. **准备隔离沙箱**：从 [submissions](https://github.com/klarkxy/pelicans-per-month/tree/submissions) 分支开始。在仓库和既有 `submissions/` 之外的独立空目录给底层 CLI 仅提供六个文件：[prompt.txt](prompt.txt)、[TASK.md](TASK.md)、[svg_v1.py](svg_v1.py)、[render_probe.py](render_probe.py)、[acceptance.py](acceptance.py) 和 [ppm.py](ppm.py)。想参与正式排名时，请按 [ppm-submit Skill](skills/ppm-submit/SKILL.md) 中的纯净配置拉起会话并标 `"setup": "clean"`；若在日常工作区、GUI 或个人插件环境下作画，请如实标 `"setup": "custom"`（9/9 达标后照常进入默认图鉴）。计量边界、环境隔离与公平红线见 [SPEC.md](SPEC.md)。开卷挑战，允许自主修改。
3. **本地运行 9 项完整验收**：执行 `python3 acceptance.py pelican.html` 查看逐项结果。
   - 退出码 `0`：Layer A + Layer B（Chromium 渲染）9/9 全部通过（可进入默认图鉴，满足纯净/计量/上游条件可上榜）。
   - 退出码 `1`：存在未通过项（若仅部分运动门禁未通过且文件安全合规，仍可合入「实验记录（未达标归档）」，但不会进入默认图鉴或任何榜单）。
   - 退出码 `2`：仅预检通过、缺少匹配 Chromium，**不是通过**，请先安装依赖后再复测！
   - 退出码 `3`：渲染超时或基础设施错误。
   - 原始 CLI 用量日志可用 [parse_usage.py](skills/ppm-submit/scripts/parse_usage.py) 归一化为四栏 Token。
4. **组织投稿目录**：一个 PR 仅新增一个目录，例如 `submissions/alice_20261226T091703Z/`。名称为小写 GitHub 登录名、下划线、开始作画的 UTC 时间。只放最终 `pelican.html` 和 `metadata.json`，不附生成器、日志或测试截图。
5. **根目录复测并生成 PR 草稿**：在根目录运行 `python3 ppm.py --require-browser`，收录检查与浏览器终审必须正常完成。执行 `python3 check_submission.py --draft submissions/alice_20261226T091703Z`，换成自己的目录。首行是标题，其余是正文。
6. **提 PR 至 `submissions` 分支**：从个人 fork 提 PR 到 **klarkxy/pelicans-per-month:submissions**。保留模板标签，`Spec`、`Version`、`Setup`、`Duration-ms` 与文件一致。`Method` 和 `Usage` 分别写一行，说明实际调用方式/纯净隔离情况/是否视觉自查/计时范围、用量换算方式与缺项，并替换模板中的尖括号占位符。勾选原创与真实计量声明（`[x]` 或 `[X]` 均可）。标题严格为 `Pelican: <model> / <harness> / <effort>`。
7. **自动终审与每日发榜**：非草稿投稿 PR 经 Submission CI 完成完整的 Layer A + Layer B Chromium 验收后会自动合入，CI 摘要会明确标注「9/9 通过（进入图鉴/榜单）」或「k/9 未通过（仅入实验归档，不进图鉴与榜单）」。正式统计、默认图鉴、白名单重建 SVG 预览与 CI 6 帧总览图在每日发布时自动重算（1 份纯净、9/9 全过、计量完整且上游有可用换算依据的达标样本即可按 `low` 档上榜；欢迎社区继续补样校准中位数，提升本地样本档位至 `medium` / `high`，最终档位同时受离散度与上游置信度约束）。

## metadata.json 示例

```json
{
  "spec": "v1",
  "model": "example-model",
  "harness": "example-cli",
  "version": "1.0.0",
  "setup": "clean",
  "effort": "high",
  "duration_ms": 48231,
  "usage": {"input": 1250, "cache_read": 800, "cache_write": 0, "output": null}
}
```

示例缺输出用量，9/9 通过后仅进默认图鉴、不进正式榜。其中 `spec` 为 PPM 规范版本（固定填 `"v1"`），`version` 为实际使用的客户端 / harness 版本，`setup` 必填且仅支持 `"clean"`（独立空沙箱 + 纯净客户端配置，可参与正式排名）或 `"custom"`（日常/GUI/自定义插件环境，达标后进默认图鉴）。标识符用小写英文、数字、点、加号、连字符或下划线。`model` 请务必对齐 [Fei-Craft/real-api-pricing](https://github.com/Fei-Craft/real-api-pricing/blob/main/data/adopted.csv) 中 `data/adopted.csv` 的 `served_model` 列（例如 `claude-opus-5.5`、`gemini-4-neon`、`gpt-5.6-luna`、`deepseek-v4-pro`），避免同一模型因 ID 变体分裂而无法聚合；上游尚未收录时再用服务实际返回的小写规范 ID。无推理档填 `default`。耗时或用量未知用 JSON `null`（无法拆分的其他缓存写时长如 Anthropic 1 小时写亦填 `null`）。真实零值才填 `0`。计量不全无需放弃投稿。

投稿将公开，确认有权分享。不要在带账号或凭据的浏览器直接打开陌生 HTML。举报抄袭、伪造、隐藏替身或错误计量时请附作品路径及可复核证据。
