# Devin CLI（`devin-cli`）纯净运行配方

## 概览

| 项目 | 说明 |
| --- | --- |
| 建议 `harness` ID | `devin-cli` |
| 版本查看命令 | `devin --version`（输出形如 `devin 3000.16.16 (37875ab7ce1e)`，取主版本号 `3000.16.16` 写入 `metadata.json` 的 `version`） |
| 纯净隔离等级 | **有条件支持 `setup: "clean"`**（`--config <clean.json>` + `DEVIN_PLUGIN_DISCOVERY=0` + `--process-model in-process` 可阻断跨工具配置导入、MCP、Hooks、插件与子 Agent；运行前仍须确认原生全局 rules/skills 目录无额外内容；Windows 原生不支持 `--sandbox`） |
| 推荐原始输出 | `--export <path.json>`（每轮结束后自动写出 ATIF-v1.7 标准 JSON 轨迹文件） |
| 凭据与登录态 | `--config <clean.json>` 仅覆盖用户 `config.json`，完整保留 `devin auth login` 账号登录态 |

## 纯净沙箱启动命令

先在沙箱目录之外创建临时纯净配置文件 `clean-devin.json`（务必显式将全部 `read_config_from` 来源置为 `false`，否则 Devin 默认会自动导入 Claude Code / Cursor / Windsurf / Codex / Copilot / OpenCode / Zed / Devin Cloud 的规则、技能、Hooks 与 MCP！）：

```json
{
  "read_config_from": {
    "agents_standard": false,
    "cursor": false,
    "windsurf": false,
    "claude": false,
    "copilot": false,
    "codex": false,
    "kiro": false,
    "opencode": false,
    "zed": false,
    "cloud": false
  },
  "mcpServers": {},
  "hooks": {},
  "subagents_enabled": false,
  "permission_mode": "dangerous"
}
```

关键隔离参数说明：

- `--config <clean-devin.json>`：替代默认 `~/.config/devin/config.json`（Windows 为 `%APPDATA%\devin\config.json`），关闭跨工具配置自动导入、MCP、Hooks 与子 Agent。
- `DEVIN_PLUGIN_DISCOVERY=0`：关闭本机插件发现。
- `--process-model in-process`：在当前进程独立运行，不附着共享后台 daemon。
- `--respect-workspace-trust false`：非交互 `-p` 模式无法弹出工作区信任交互提示，在新建空沙箱目录运行必须传入此项，否则会直接报错退出。
- `--permission-mode dangerous`：在独立空沙箱内自动放行文件编辑与 `acceptance.py` 本地执行（在 Linux / macOS 且满足 `devin sandbox setup` 条件时，可改用 `--sandbox --permission-mode autonomous`）。
- `--export <export_file.json>`：将完整会话轨迹与 token 指标以 ATIF-v1.7 JSON 格式导出到**沙箱目录之外**的路径。
- `--prompt-file <sandbox>/prompt.txt -p`：从题目包读取原始 prompt 并以非交互模式运行后退出（将 `-p` 放末尾或用 `--prompt-file`，避免 `-p` 的可选参数误吞后续 flag）。

### Linux / macOS（bash）

```bash
SANDBOX="/tmp/ppm-sandbox"
CLEAN_CFG="/tmp/ppm-devin-clean.json"
EXPORT_FILE="/tmp/ppm-devin-export.json"

cat > "$CLEAN_CFG" <<'EOF'
{
  "read_config_from": {
    "agents_standard": false,
    "cursor": false,
    "windsurf": false,
    "claude": false,
    "copilot": false,
    "codex": false,
    "kiro": false,
    "opencode": false,
    "zed": false,
    "cloud": false
  },
  "mcpServers": {},
  "hooks": {},
  "subagents_enabled": false,
  "permission_mode": "dangerous"
}
EOF

(
  cd "$SANDBOX"
  DEVIN_PLUGIN_DISCOVERY=0 \
    devin \
      --config "$CLEAN_CFG" \
      --process-model in-process \
      --respect-workspace-trust false \
      --permission-mode dangerous \
      --model <model-uid> \
      --export "$EXPORT_FILE" \
      --prompt-file "$SANDBOX/prompt.txt" \
      -p
)
```

> Linux / macOS 如已配置好进程沙箱（先运行 `devin sandbox setup` 确认），可将上面 `--permission-mode dangerous` 替换为 `--sandbox --permission-mode autonomous`（并同步把 `clean-devin.json` 的 `permission_mode` 改为 `"autonomous"`）。

### Windows（PowerShell）

> **Windows 沙箱提示**：`devin sandbox setup` 明确提示 Windows 上 `--sandbox` 仅支持在 WSL 2 内运行，Windows 原生终端传入 `--sandbox` 或 `--permission-mode autonomous` 会直接拒绝启动。因此在原生 Windows 上请使用 `--permission-mode dangerous` 配合独立空沙箱目录，或改在 WSL 2 中执行上述 Linux 命令。

```powershell
$Sandbox    = Join-Path $env:TEMP "ppm-sandbox"
$CleanCfg   = Join-Path $env:TEMP "ppm-devin-clean.json"
$ExportFile = Join-Path $env:TEMP "ppm-devin-export.json"

@'
{
  "read_config_from": {
    "agents_standard": false,
    "cursor": false,
    "windsurf": false,
    "claude": false,
    "copilot": false,
    "codex": false,
    "kiro": false,
    "opencode": false,
    "zed": false,
    "cloud": false
  },
  "mcpServers": {},
  "hooks": {},
  "subagents_enabled": false,
  "permission_mode": "dangerous"
}
'@ | Set-Content -Path $CleanCfg -Encoding utf8

$prevPluginDisc = $env:DEVIN_PLUGIN_DISCOVERY
$env:DEVIN_PLUGIN_DISCOVERY = "0"
Push-Location $Sandbox
try {
  devin `
    --config $CleanCfg `
    --process-model in-process `
    --respect-workspace-trust false `
    --permission-mode dangerous `
    --model <model-uid> `
    --export $ExportFile `
    --prompt-file (Join-Path $Sandbox "prompt.txt") `
    -p
} finally {
  Pop-Location
  $env:DEVIN_PLUGIN_DISCOVERY = $prevPluginDisc
}
```

## 模型与思考档参数

- **模型**：`--model <model-uid>`，运行 `devin models` 查看账号可用的模型 UID 或 family name。写入 `metadata.json` 的 `model` 时请对齐上游 [Fei-Craft/real-api-pricing](https://github.com/Fei-Craft/real-api-pricing/blob/main/data/adopted.csv) 的 `served_model` 列。
- **思考档**：Devin CLI 没有单独的 `--effort` 命令行参数，推理强度通常由所选 model UID 或模型默认配置决定；无显式分档时 `effort` 填 `default`，若所选 UID 对应明确档位（如 high）则按实际档位填写。

## 原始 Usage 输出结构与 SPEC.md 四栏映射

`--export <path.json>` 输出标准 **ATIF-v1.7** JSON 文件，顶层包含 `steps[]` 与汇总 `final_metrics`：

```json
{
  "schema_version": "ATIF-v1.7",
  "session_id": "ses_...",
  "agent": {
    "name": "devin",
    "version": "3000.16.16",
    "model_name": "claude-opus-4-6"
  },
  "steps": [
    {
      "step_id": 1,
      "source": "agent",
      "model_name": "claude-opus-4-6",
      "metrics": {
        "prompt_tokens": 12000,
        "completion_tokens": 850,
        "cached_tokens": 9500,
        "cost_usd": 0.015,
        "extra": {
          "cache_creation_input_tokens": 1500
        }
      }
    }
  ],
  "final_metrics": {
    "total_prompt_tokens": 24000,
    "total_completion_tokens": 1700,
    "total_cached_tokens": 19000,
    "total_cost_usd": 0.03,
    "total_steps": 4
  }
}
```

### 归一化映射规则（严格遵循 `SPEC.md`）

| PPM 字段 | 原始字段来源（ATIF-v1.7） | 处理规则 |
| --- | --- | --- |
| `input` | `final_metrics.total_prompt_tokens`、`final_metrics.total_cached_tokens`（及可选 `cache_creation_input_tokens`） | 按 ATIF 规范，`prompt_tokens` / `total_prompt_tokens` **已包含** `cached_tokens`（以及若并入其中的缓存写），**必须扣减**：常规无独立写费模型取 `max(0, total_prompt_tokens - total_cached_tokens)`；若有 `cache_creation_input_tokens` 并确认已计入 `prompt_tokens` 则同时扣减，若无法确认是否含 1 小时缓存写或无法拆分则按 `SPEC.md` 标 `null` |
| `cache_read` | `final_metrics.total_cached_tokens`（缺失时累加 `steps[].metrics.cached_tokens`） | 直接取值；缺失时记 `null` |
| `cache_write` | `steps[].metrics.extra.cache_creation_input_tokens` 累加（或 `final_metrics.extra.cache_creation_input_tokens`） | 若存在且确认为 5 分钟缓存写则累加；若同时出现 `cache_creation_1h_tokens > 0` 或无法确认 Anthropic 写入时长，必须置为 **`null`**；对 OpenAI / Gemini 等无独立缓存写费模型，字段缺失时填 **`0`**；对 Anthropic 模型若导出缺失该字段，按 `SPEC.md` 填 **`null`** |
| `output` | `final_metrics.total_completion_tokens`（缺失时累加 `steps[].metrics.completion_tokens`） | ATIF `completion_tokens` **已包含**思考 / 推理与工具调用输出，直接取值，不重复叠加 |

去重规则：

- `final_metrics` 已经是整场会话全部步骤的累计总计，**切勿将 `final_metrics` 与 `steps[].metrics` 相加**！仅在 `final_metrics` 缺失核心字段，或需要提取 `steps[].metrics.extra.cache_creation_input_tokens` 时才遍历 `steps[]` 累加。

### 使用 `parse_usage.py` 解析示例

```bash
python3 skills/ppm-submit/scripts/parse_usage.py --harness devin-cli /tmp/ppm-devin-export.json
```

Windows PowerShell 可将 `python3` 替换为 `python`。

## 注意事项与常见坑

- **务必全关 `read_config_from`**：Devin 默认会自动扫描并导入本机 Claude Code、Cursor、Windsurf、Codex、OpenCode 等其他工具的配置、规则与 MCP；未将其全部置为 `false` 极易造成隐形配置污染。
- **原生全局 rules / skills 目录核查**：即使关闭了 `read_config_from` 与 `DEVIN_PLUGIN_DISCOVERY=0`，运行前仍应检查 `devin --config <clean.json> rules list` 与 `devin --config <clean.json> skills list`（留意全局 `~/.config/devin/{rules,skills}`、Windows `%APPDATA%\devin\skills`、`%APPDATA%\cognition\skills` 与 `~/.agents/skills`）：确认无额外规则/技能生效方可填 `"setup": "clean"`，否则应如实填 `"setup": "custom"`。
- **Windows 原生不能加 `--sandbox`**：Windows 上 `--sandbox` 强制要求 WSL 2，原生 PowerShell 下传入会立即报错退出。
- **`-p` 的位置注意事项**：`-p/--print` 接受可选的内联 prompt 参数；若在其后直接跟其他非选项参数可能被误解析为 prompt。推荐使用 `--prompt-file "$SANDBOX/prompt.txt" -p` 将 `-p` 置于末尾。
- **ATIF 缓存写核对**：ATIF 核心 `final_metrics` 不含 `cache_write`，对 Anthropic 模型请检查导出文件中各 step 的 `metrics.extra` 是否记录了 `cache_creation_input_tokens`（以及是否混有 1h 写）；若缺失或无法拆分，请遵循 `SPEC.md` 填 `null` 而不要误填 `0`。
