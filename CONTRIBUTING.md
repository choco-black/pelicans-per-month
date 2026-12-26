# 投稿一只鹈鹕

可以直接把 [Agent 提示词](SUBMISSION_PROMPT.md) 交给本地客户端。手动操作如下。

1. Fork 本仓库，从最新 main 新建分支。按 [v1 规范](SPEC.md) 在仓库外独立生成，原样保存，离线检查画面。
2. 在 submissions 下新建目录，名称为小写 GitHub 登录名、下划线和生成开始的 UTC 时间，例如 alice_20261226T091703Z。只放 pelican.html 和 metadata.json。
3. 按下方示例替换所有值。model 对齐 [served_model](https://github.com/Fei-Craft/real-api-pricing/blob/main/data/adopted.csv)，未收录时用确切模型 ID。harness 使用稳定客户端名，版本单列。没有可选推理档时 effort 写 default。标识符小写，允许数字及 . + - _。
4. 在根目录执行 `python3 ppm.py`。只暂存自己的两个文件，检查 diff，推到自己的分支，向 klarkxy/pelicans-per-month 的 main 提 PR。一只一 PR。注明实际调用方式、用量字段归一化和离线目检结果。不得提交日志、密钥、设备路径、个人信息或截图。
5. 维护者检查 PR 作者和目录、来源、画面及计量边界。只合入通过检查的两份文件，合入即计为成功。不要为通过校验修改作品。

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

以上为格式示例，不是测试数据。请仅提交有权公开分享的作品。
