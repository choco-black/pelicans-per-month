# 投稿一只鹈鹕

**纯娱乐，不构成任何购买建议。** [交给本地 Agent](SUBMISSION_PROMPT.md) 或按下面步骤手动编排。

1. 从 [submissions](https://github.com/klarkxy/pelicans-per-month/tree/submissions) 分支开始。在独立目录给施工 Agent 提供 [题目](prompt.txt)、[施工图](TASK.md)、[验收器](acceptance.py) 和 [ppm.py](ppm.py)。计量边界见 [SPEC.md](SPEC.md)。开卷，允许自主返工。
2. 执行 `python3 acceptance.py pelican.html` 查看逐项结果。退出码 0 为全过，1 时查看原因。运动测试未全过仍可进入展览馆。格式错误、危险内容、重复投稿或作弊不能收录。
3. 一个 PR 仅新增一个目录，例如 `submissions/alice_20261226T091703Z/`。名称为小写 GitHub 登录名、下划线、施工开始 UTC 时间。只放最终 pelican.html 和 metadata.json，不附生成器、日志或测试截图。
4. 在根目录运行 `python3 ppm.py`，收录检查必须通过。执行 `python3 check_submission.py --draft submissions/alice_20261226T091703Z`，换成自己的目录。首行是标题，其余是正文。
5. 从个人 fork 提 PR 到 **klarkxy/pelicans-per-month:submissions**。保留模板标签，Spec、Version、Duration-ms 与文件一致。Method 和 Usage 分别写一行，说明调用和计时范围、用量换算与缺项。勾选原创与真实计量声明。标题严格为 `Pelican: <model> / <harness> / <effort>`。
6. 非草稿 PR 通过收录检查后自动合入。CI 摘要列出验收信息，正式统计在每日发布时重算。开发 PR 单独投 main，不动 submissions/，不使用 Pelican: 标题。

## metadata.json 示例

```json
{
  "spec": "v2",
  "model": "example-model",
  "harness": "example-cli",
  "version": "1.0.0",
  "effort": "high",
  "duration_ms": 48231,
  "usage": {"input": 1250, "cache_read": 800, "cache_write": 0, "output": null}
}
```

示例缺输出用量，只展出。标识符用小写英文、数字、点、加号、连字符或下划线。model 对齐上游 served_model，没有时用服务实际返回的 ID。无推理档填 default。耗时或用量未知用 JSON null。真实零值才填 0。计量不全无需放弃投稿。

投稿将公开，确认有权分享。不要在带账号或凭据的浏览器直接打开陌生 HTML。举报抄袭、伪造、隐藏替身或错误计量时请附作品路径及可复核证据。
