# 投稿一只鹈鹕

**纯娱乐，不构成任何购买建议。** [交给本地 Agent](SUBMISSION_PROMPT.md) 或按下面步骤手动编排。Windows 环境可将下文命令中的 `python3` 替换为 `python`。

1. 从 [submissions](https://github.com/klarkxy/pelicans-per-month/tree/submissions) 分支开始（`main` 的更新会自动同步回 `submissions`）。在独立目录给施工 Agent 提供 [题目](prompt.txt)、[施工图](TASK.md)、[验收器](acceptance.py) 和 [ppm.py](ppm.py)。计量边界见 [SPEC.md](SPEC.md)。开卷，允许自主返工。
2. 执行 `python3 acceptance.py pelican.html` 查看逐项结果。退出码 0 为全过，1 时查看原因。运动测试未全过仍可进入展览馆。格式错误、危险内容、重复投稿或作弊不能收录。
3. 一个 PR 仅新增一个目录，例如 `submissions/alice_20261226T091703Z/`。名称为小写 GitHub 登录名、下划线、施工开始 UTC 时间。只放最终 `pelican.html` 和 `metadata.json`，不附生成器、日志或测试截图。
4. 在根目录运行 `python3 ppm.py`，收录检查必须通过。执行 `python3 check_submission.py --draft submissions/alice_20261226T091703Z`，换成自己的目录。首行是标题，其余是正文。
5. 从个人 fork 提 PR 到 **klarkxy/pelicans-per-month:submissions**。保留模板标签，Spec、Version、Duration-ms 与文件一致。Method 和 Usage 分别写一行，说明调用和计时范围、用量换算与缺项，并替换模板中的尖括号占位符。勾选原创与真实计量声明（`[x]` 或 `[X]` 均可）。标题严格为 `Pelican: <model> / <harness> / <effort>`。
6. Submission CI 始终基于 **main** 的最新可信规则校验投稿，非草稿 PR 通过后自动合入。CI 摘要列出验收信息，正式统计在每日发布时重算。开发 PR 单独投 **main**，不动 `submissions/`，不使用 `Pelican:` 标题；维护者如需移除抄袭或无效投稿，可向 **main** 提交不带 `Pelican:` 前缀的 PR，对 `submissions/` 内目标投稿执行整目录完整删除（不可残留单文件或删除 `.gitkeep`，可同时包含其他非 `submissions/` 改动，合并后会自动同步回 `submissions`）。

## metadata.json 示例

```json
{
  "spec": "v1",
  "model": "example-model",
  "harness": "example-cli",
  "version": "1.0.0",
  "effort": "high",
  "duration_ms": 48231,
  "usage": {"input": 1250, "cache_read": 800, "cache_write": 0, "output": null}
}
```

示例缺输出用量，只展出。其中 `spec` 为 PPM 规范版本（固定填 `"v1"`），`version` 为实际使用的客户端 / harness 版本。标识符用小写英文、数字、点、加号、连字符或下划线。`model` 请务必对齐 [Fei-Craft/real-api-pricing](https://github.com/Fei-Craft/real-api-pricing/blob/main/data/adopted.csv) 中 `data/adopted.csv` 的 `served_model` 列（例如 `claude-opus-5.5`、`gemini-4-neon`、`gpt-5.6-luna`、`deepseek-v4-pro`），避免同一模型因 ID 变体分裂而无法聚合；上游尚未收录时再用服务实际返回的小写规范 ID。无推理档填 `default`。耗时或用量未知用 JSON `null`（无法拆分的其他缓存写时长如 Anthropic 1 小时写亦填 `null`）。真实零值才填 `0`。计量不全无需放弃投稿。

投稿将公开，确认有权分享。不要在带账号或凭据的浏览器直接打开陌生 HTML。举报抄袭、伪造、隐藏替身或错误计量时请附作品路径及可复核证据。
