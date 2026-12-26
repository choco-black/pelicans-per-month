# Amp CLI（`amp-cli`）纯净运行配方

## 概览

| 项目 | 说明 |
| --- | --- |
| 建议 `harness` ID | `amp-cli` |
| 版本查看命令 | `amp version`（取纯版本号写入 `metadata.json` 的 `version`） |
| 纯净隔离等级 | **条件纯净 / 需人工确认**（`AMP_IGNORE_GUIDANCE_FILES='*'` 与 `--settings-file` 可屏蔽本地 `AGENTS.md`、MCP、Claude/全局 `.agents` skills 与指定工具，但 `~/.config/amp/skills/`、`~/.config/amp/plugins/` 以及网页端 Settings 的 Global `AGENTS.md` / Global Plugins 无一键 CLI 禁用开关；确认这些位置均为空后才标 `"clean"`，否则标 `"custom"`） |
| 推荐原始输出 | `amp -x --stream-json`（Claude Code 兼容 JSONL，含精确 `cache_creation.ephemeral_5m_input_tokens` 与 `ephemeral_1h_input_tokens` 拆分） |
| 凭据与登录态 | 本地支持 `amp login` 保存的账号态；非交互/CI 环境支持 `AMP_API_KEY`（需使用 Settings 中以 `sgamp_` 开头的长期 Access Token） |

## 纯净/非交互启动命令

在仓库外部创建独立空沙箱目录 `<sandbox_dir>`（仅含 `prompt.txt`、`TASK.md`、`acceptance.py`、`ppm.py`），在**沙箱外部**准备一份临时设置文件 `<clean-settings.json>`，用于拒绝全部 MCP server、关闭跨工具全局 skills 扫描，并禁用 `Task` 子代理与 `painter` 生图工具（守住不调用外挂生图/外部模型红线）：

```json
{
  "amp.dangerouslyAllowAll": true,
  "amp.mcpPermissions": [
    { "matches": { "command": "*" }, "action": "reject" },
    { "matches": { "url": "*" }, "action": "reject" }
  ],
  "amp.skills.disableClaudeCodeSkills": true,
  "amp.skills.disableGlobalAgentsSkills": true,
  "amp.tools.disable": ["Task", "painter"],
  "amp.updates.mode": "disabled"
}
```

关键参数与环境变量说明（均来自 `ampcode.com/docs` 官方文档）：

- `-x` / `--execute`：本地一次性非交互执行模式，完成后打印结果并退出（切勿用 `-ox`，`-ox` 会把任务发往云端 Orb 沙箱）。
- `--stream-json`：仅与 `-x` / `--execute` 配合使用，按行输出 JSON 事件流（含每轮 `assistant.message.usage` 与结束 `result` 事件）。
- `--settings-file <path>`：指向本次专用的用户设置文件，替代默认 `~/.config/amp/settings.json`。
- `AMP_IGNORE_GUIDANCE_FILES='*'`：官方环境变量，彻底忽略所有自动加载的 `AGENTS.md` / `AGENT.md` / `CLAUDE.md` 指导文件。
- `AMP_SKIP_UPDATE_CHECK=1`：跳过 CLI 自动更新检查。
- `--model <provider/name>` 与 `--effort <level>`：显式固定底层模型与思考强度（在 `-x` 模式下传 `--effort` 时必须同时传 `--model`）。

### Linux / macOS（bash）

```bash
SANDBOX="/tmp/ppm-sandbox"
CLEAN_CFG="/tmp/ppm-amp-settings.json"
RAW_LOG="/tmp/ppm-amp-raw.jsonl"

cat > "$CLEAN_CFG" <<'EOF'
{
  "amp.dangerouslyAllowAll": true,
  "amp.mcpPermissions": [
    { "matches": { "command": "*" }, "action": "reject" },
    { "matches": { "url": "*" }, "action": "reject" }
  ],
  "amp.skills.disableClaudeCodeSkills": true,
  "amp.skills.disableGlobalAgentsSkills": true,
  "amp.tools.disable": ["Task", "painter"],
  "amp.updates.mode": "disabled"
}
EOF

(
  cd "$SANDBOX"
  AMP_IGNORE_GUIDANCE_FILES='*' \
  AMP_SKIP_UPDATE_CHECK=1 \
  amp -x \
    --settings-file "$CLEAN_CFG" \
    --model openai/gpt-6-astra \
    --effort high \
    --stream-json \
    < "$SANDBOX/prompt.txt" \
    > "$RAW_LOG"
)
```

### Windows（PowerShell）

```powershell
$Sandbox  = Join-Path $env:TEMP "ppm-sandbox"
$CleanCfg = Join-Path $env:TEMP "ppm-amp-settings.json"
$RawLog   = Join-Path $env:TEMP "ppm-amp-raw.jsonl"

@'
{
  "amp.dangerouslyAllowAll": true,
  "amp.mcpPermissions": [
    { "matches": { "command": "*" }, "action": "reject" },
    { "matches": { "url": "*" }, "action": "reject" }
  ],
  "amp.skills.disableClaudeCodeSkills": true,
  "amp.skills.disableGlobalAgentsSkills": true,
  "amp.tools.disable": ["Task", "painter"],
  "amp.updates.mode": "disabled"
}
'@ | Out-File -FilePath $CleanCfg -Encoding utf8

$env:AMP_IGNORE_GUIDANCE_FILES = '*'
$env:AMP_SKIP_UPDATE_CHECK = '1'
Push-Location $Sandbox
try {
  Get-Content -Raw -Encoding utf8 (Join-Path $Sandbox "prompt.txt") |
    amp -x `
      --settings-file $CleanCfg `
      --model openai/gpt-6-astra `
      --effort high `
      --stream-json `
    | Out-File -FilePath $RawLog -Encoding utf8
} finally {
  Pop-Location
  Remove-Item Env:AMP_IGNORE_GUIDANCE_FILES, Env:AMP_SKIP_UPDATE_CHECK -ErrorAction SilentlyContinue
}
```

## 模型与思考档参数

- **模型**：`--model <provider/name>`（例如 `openai/gpt-6-astra`、`anthropic/claude-opus-5-5`；`--mode` 也接受同样模型 ID）。写入 `metadata.json` 的 `model` 时，请去掉 `provider/` 前缀并对齐上游 [Fei-Craft/real-api-pricing](https://github.com/Fei-Craft/real-api-pricing/blob/main/data/adopted.csv) 的 `served_model` 列（如 `gpt-6-astra`、`claude-opus-5.5`）。
- **思考档**：`--effort <level>`（如 `medium`、`high`、`xhigh` 等，仅接受所选模型支持的档位；在 `-x` 模式下必须与 `--model` 同传）。未指定时按模型默认档位运行，如实写入 `metadata.json` 的 `effort`。

## 原始 Usage 输出结构与 SPEC.md 四栏映射

`amp -x --stream-json` 按行输出 JSON 事件：开头为 `type: "system"`（`subtype: "init"`），中间每轮模型回复为 `type: "assistant"`（携带 `message.usage`），末尾为 `type: "result"`（官方 TypeScript Schema 中 `result.usage` 为可选字段；部分版本示例仅在每条 `assistant` 消息中输出 `message.usage`）：

```json
{"type":"assistant","message":{"type":"message","role":"assistant","content":[{"type":"text","text":"..."}],"stop_reason":"end_turn","usage":{"input_tokens":7,"cache_creation_input_tokens":133,"cache_read_input_tokens":13150,"cache_creation":{"ephemeral_5m_input_tokens":133,"ephemeral_1h_input_tokens":0},"output_tokens":99,"max_tokens":968000,"service_tier":"standard"}},"parent_tool_use_id":null,"session_id":"T-..."}
{"type":"result","subtype":"success","duration_ms":7363,"is_error":false,"num_turns":2,"result":"...","session_id":"T-..."}
```

### 归一化映射规则（严格遵循 `SPEC.md`）

| PPM 字段 | 原始字段来源 | 处理规则 |
| --- | --- | --- |
| `input` | `usage.input_tokens` | 官方多轮示例明确显示为 Anthropic 互斥口径（**不含**缓存读与缓存写），**直接取值，不要扣减** |
| `cache_read` | `usage.cache_read_input_tokens` | 直接取值（缺省为 `0` 仅当 `cache_read_input_tokens` 显式为 `0`，缺失时按未知处理） |
| `cache_write` | `usage.cache_creation.ephemeral_5m_input_tokens` / `usage.cache_creation_input_tokens` | **仅允许 5 分钟缓存写**；若检测到 `ephemeral_1h_input_tokens > 0`，必须置为 `null`；若无 `cache_creation` 细项但 `cache_creation_input_tokens > 0` 且确认仅用 5 分钟写则取值，否则置 `null` |
| `output` | `usage.output_tokens` | 直接取值（已含思考输出） |

多轮累加与去重规则：

1. 若末尾 `type == "result"` 事件携带了 `usage`（汇总口径），**只取该 `result.usage`**，不要再把前面 `assistant` 事件累加进去。
2. 若末尾 `type == "result"` 未携带 `usage`（如官方多轮示例所示），则对每条 `type == "assistant"` 的 `message.usage` 按轮次累加（若存在重复 `message.id` 则以最后一条为准去重）。

### 使用 `parse_usage.py` 解析示例

```bash
python3 skills/ppm-submit/scripts/parse_usage.py --harness amp-cli /tmp/ppm-amp-raw.jsonl
```

Windows PowerShell 可将 `python3` 替换为 `python`。

## 官方文档与注意事项

- CLI 入门与版本：[Amp CLI Getting Started](https://ampcode.com/docs/cli)
- Execute Mode 文档：[Execute Mode](https://ampcode.com/docs/cli/execute-mode)
- Streaming JSON Schema：[Streaming JSON](https://ampcode.com/docs/cli/streaming-json)
- 设置项参考：[CLI Configuration](https://ampcode.com/docs/cli/settings)
- 模型与思考档：[Model Selector](https://ampcode.com/docs/model-selector)
- 忽略 `AGENTS.md`：[AGENTS.md](https://ampcode.com/docs/customize/agents-md)
- **务必禁用 `painter` 与 `Task`**：Amp 默认工具集可能含 `painter`（外部生图模型）与 `Task`（可能调用不同模型或后台子代理），在 `<clean-settings.json>` 中禁用 `["Task", "painter"]` 可避免触碰公平红线。
- **诚实标注 `setup`**：运行前请检查 `~/.config/amp/skills/`、`~/.config/amp/plugins/` 以及网页端 Settings 中的个人/团队 Global `AGENTS.md` 与 Global Plugins；如有任何未关闭的全局指令、插件或企业 Managed Settings，请如实填 `"setup": "custom"`。
- **单次会话不要切模型**：Amp 支持线程中途切换模型，但 PPM 要求单次挑战全程固定同一底层模型。
