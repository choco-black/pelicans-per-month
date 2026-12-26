# 投稿一只鹈鹕

可以直接把 [Agent 提示词](SUBMISSION_PROMPT.md) 交给本地客户端。手动操作如下。

1. Fork 本仓库，从最新 submissions 新建分支。按 [v1 规范](SPEC.md) 在仓库外独立生成，原样保存，离线检查画面。
2. 在 submissions 下新建目录，名称为小写 GitHub 登录名、下划线和生成开始的 UTC 时间，例如 alice_20261226T091703Z。只放 pelican.html 和 metadata.json。
3. 按下方示例替换所有值。model 对齐 [served_model](https://github.com/Fei-Craft/real-api-pricing/blob/main/data/adopted.csv)，未收录时用确切模型 ID。harness 使用稳定客户端名，版本单列。没有可选推理档时 effort 写 default。标识符小写，允许数字及 . + - _。
4. 在根目录执行 `python3 ppm.py`。只暂存自己的两个文件，检查 diff，推到自己的分支，向 klarkxy/pelicans-per-month 的 submissions 提 PR。一只一 PR。注明实际调用方式、用量字段归一化和离线目检结果。不得提交日志、密钥、设备路径、个人信息或截图。
5. 非草稿投稿通过 Submission CI 后自动 squash 到 submissions，每天北京时间 00:00 启动同步至 main 和 Pages 发布。不要为通过校验修改作品。

```json
{
  "spec": "v1",
  "model": "gpt-6.2-astra",
  "harness": "codex-cli",
  "version": "1.0.0",
  "effort": "high",
  "duration_ms": 48231,
  "usage": {"input": 1250, "cache_read": 800, "cache_write": 0, "output": 8600}
}
```

## PR 标题和正文

运行 `python3 check_submission.py --draft submissions/alice_20261226T091703Z`，将路径替换成自己的目录。输出首行是标题，其余是正文。标题严格使用 `Pelican: <model> / <harness> / <effort>`，与 JSON 大小写一致。

使用 [PR 模板](.github/pull_request_template.md)。保留英文标签，说明可用中文。Spec、Version 和 Duration-ms 必须与 JSON 一致。Method 写实际调用方式及计时起止，Usage 写缓存与推理的拆分方法。替换所有占位符，每项独占一行。隔离目检通过后将方框改为 `[x]`。

**Submission CI** 在以 submissions 或 main 为目标的 PR 开启、重开、推送、编辑或转为待审时运行。凡涉及 submissions/ 的改动一律按投稿检查。只能新增一个本人目录下的两个普通文件。修改历史投稿、夹带其他改动、目录与 PR 作者不符时会失败。开发 PR 请投 main，不碰 submissions/ 且不用 Pelican: 标题前缀即可删除模板，走原有开发检查。请对画面和计量真实性负责，CI 无法验证目检是否真实。

上面的 JSON 仅为格式示例。请仅提交有权公开分享的作品。
