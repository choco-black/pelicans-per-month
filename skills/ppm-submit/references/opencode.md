# OpenCode（`opencode`）纯净运行配方

## 概览

| 项目 | 说明 |
| --- | --- |
| 建议 `harness` ID | `opencode` |
| 版本查看命令 | `opencode --version`（输出形如 `1.19.6`，直接写入 `metadata.json` 的 `version`） |
| 纯净隔离等级 | **原生支持 `setup: "clean"`**（配置目录与凭据目录完全解耦，可在不破坏登录态的前提下彻底屏蔽用户全局配置、规则、插件、技能与外部 MCP） |
| 推荐原始输出 | `opencode run --format json`（stdout 输出 JSONL 事件流，或事后 `opencode export <sessionID>`） |
| 凭据与登录态 | `auth.json` 位于 `XDG_DATA_HOME/opencode/auth.json`（默认 `~/.local/share/opencode/auth.json`）；仅重定向 `XDG_CONFIG_HOME` 与 `OPENCODE_CONFIG_DIR` 即可 100% 保留已有登录态 |

## 纯净沙箱启动命令

复用 `SKILL.md` 第 1 步创建的独立临时目录 `$RUN_DIR`（Windows 为 `$RunDir`，内含 `sandbox/`、`config/`、`logs/` 子目录，位于 Git 仓库外部；`sandbox/` 仅放入 `prompt.txt`、`TASK.md`、`svg_v1.py`、`render_probe.py`、`acceptance.py`、`ppm.py`）。

OpenCode 会分别读取 `XDG_CONFIG_HOME/opencode`（全局 `opencode.json` / `config.json` / `AGENTS.md`）、`OPENCODE_CONFIG_DIR`、父目录项目配置、Claude Code 兼容路径（`~/.claude/CLAUDE.md` 与 skills）以及外部技能目录（`~/.agents/skills`）。通过以下环境变量与 CLI 参数组合，可在**不修改 `XDG_DATA_HOME`**（完整保留 `auth.json` 凭据）的前提下实现完全纯净隔离：

- `XDG_CONFIG_HOME=<empty_cfg_dir>` 与 `OPENCODE_CONFIG_DIR=<empty_cfg_dir>`：同时将全局配置与指令目录重定向到本次新建的专用空目录（**注意**：只设 `OPENCODE_CONFIG_DIR` 不会跳过 `~/.config/opencode/opencode.json`，必须同时设 `XDG_CONFIG_HOME`！）。
- 清除 `OPENCODE_CONFIG`：防止宿主机继承的自定义配置文件路径环境变量泄漏进本次运行。
- `OPENCODE_DISABLE_CLAUDE_CODE=1`：禁用 `~/.claude/CLAUDE.md`、`CLAUDE.md` 与 `~/.claude/skills` 自动读取。
- `OPENCODE_DISABLE_EXTERNAL_SKILLS=1`：禁用 `~/.agents/skills` 等外部技能扫描。
- `OPENCODE_DISABLE_DEFAULT_PLUGINS=1`：关闭默认内置外部插件。
- `OPENCODE_DISABLE_PROJECT_CONFIG=1`：禁止向上递归查找项目配置与规则文件。
- `OPENCODE_CONFIG_CONTENT='{"mcp":{},"instructions":[],"permission":{"task":"deny"}}'`：显式清空 MCP 与附加指令，并拒绝 `task` 子 Agent 委派工具。
- `--pure`：不加载任何外部插件。
- `--format json`：向 stdout 输出结构化 JSONL 事件流。
- `--dir <sandbox_dir>`：指定独立空沙箱目录。
- `--auto`：自动放行未被 `permission` 拒绝的本地文件读写与自测命令。

### Linux / macOS（bash）

```bash
: "${RUN_DIR:?请先按 SKILL.md 第 1 步创建 RUN_DIR 并复制六个题目文件到 \$RUN_DIR/sandbox}"
RUN_DIR="$(cd "$RUN_DIR" && pwd -P)" || exit 1
SANDBOX="$RUN_DIR/sandbox"
EMPTY_CFG="$RUN_DIR/config/opencode-empty"
RAW_LOG="$RUN_DIR/logs/opencode-raw.jsonl"
mkdir -p "$EMPTY_CFG" "$RUN_DIR/logs" || exit 1
for f in prompt.txt TASK.md svg_v1.py render_probe.py acceptance.py ppm.py; do
  [ -f "$SANDBOX/$f" ] || { echo "缺少 $SANDBOX/$f" >&2; exit 1; }
done

PROMPT_TEXT="$(cat "$SANDBOX/prompt.txt")"

(
  cd "$RUN_DIR" || exit 1
  unset OLDPWD OPENCODE_CONFIG
  XDG_CONFIG_HOME="$EMPTY_CFG" \
  OPENCODE_CONFIG_DIR="$EMPTY_CFG" \
  OPENCODE_DISABLE_CLAUDE_CODE=1 \
  OPENCODE_DISABLE_EXTERNAL_SKILLS=1 \
  OPENCODE_DISABLE_DEFAULT_PLUGINS=1 \
  OPENCODE_DISABLE_PROJECT_CONFIG=1 \
  OPENCODE_CONFIG_CONTENT='{"mcp":{},"instructions":[],"permission":{"task":"deny"}}' \
    opencode run \
      --pure \
      --format json \
      --dir "$SANDBOX" \
      --auto \
      -m anthropic/claude-opus-4-6 \
      --variant high \
      "$PROMPT_TEXT" \
      > "$RAW_LOG"
)
```

### Windows（PowerShell）

```powershell
if (-not $RunDir) { throw "请先按 SKILL.md 第 1 步创建 `$RunDir 并复制六个题目文件到 `$RunDir\sandbox" }
$RunDir   = (Resolve-Path -LiteralPath $RunDir).Path
$Sandbox  = Join-Path $RunDir "sandbox"
$EmptyCfg = Join-Path (Join-Path $RunDir "config") "opencode-empty"
$LogsDir  = Join-Path $RunDir "logs"
$RawLog   = Join-Path $LogsDir "opencode-raw.jsonl"
New-Item -ItemType Directory -Force -Path $EmptyCfg, $LogsDir | Out-Null
foreach ($f in @("prompt.txt", "TASK.md", "svg_v1.py", "render_probe.py", "acceptance.py", "ppm.py")) {
  $p = Join-Path $Sandbox $f
  if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { throw "缺少 $p" }
}

$PromptText        = Get-Content -LiteralPath (Join-Path $Sandbox "prompt.txt") -Raw -Encoding utf8
$pushed            = $false
$prevConsoleOutEnc = [Console]::OutputEncoding
$envBackup         = @{}
$overrides         = @{
  XDG_CONFIG_HOME                  = $EmptyCfg
  OPENCODE_CONFIG_DIR              = $EmptyCfg
  OPENCODE_CONFIG                  = $null
  OPENCODE_DISABLE_CLAUDE_CODE     = "1"
  OPENCODE_DISABLE_EXTERNAL_SKILLS = "1"
  OPENCODE_DISABLE_DEFAULT_PLUGINS = "1"
  OPENCODE_DISABLE_PROJECT_CONFIG  = "1"
  OPENCODE_CONFIG_CONTENT          = '{"mcp":{},"instructions":[],"permission":{"task":"deny"}}'
}

try {
  [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
  foreach ($k in $overrides.Keys) {
    $envBackup[$k] = [Environment]::GetEnvironmentVariable($k, "Process")
    [Environment]::SetEnvironmentVariable($k, $overrides[$k], "Process")
  }
  Push-Location -LiteralPath $RunDir -ErrorAction Stop
  $pushed = $true
  opencode run `
    --pure `
    --format json `
    --dir $Sandbox `
    --auto `
    -m anthropic/claude-opus-4-6 `
    --variant high `
    $PromptText `
    | Out-File -LiteralPath $RawLog -Encoding utf8
} finally {
  if ($pushed) { Pop-Location }
  [Console]::OutputEncoding = $prevConsoleOutEnc
  foreach ($k in $envBackup.Keys) {
    [Environment]::SetEnvironmentVariable($k, $envBackup[$k], "Process")
  }
}
```

## 模型与思考档参数

- **模型**：`-m <provider/model>`（例如 `anthropic/claude-opus-4-6`、`openai/gpt-5.4`），可运行 `opencode models` 查询可用列表。写入 `metadata.json` 的 `model` 时请**去掉 `provider/` 前缀**，并严格对齐上游 [Fei-Craft/real-api-pricing](https://github.com/Fei-Craft/real-api-pricing/blob/main/data/adopted.csv) 的 `served_model` 列。
- **思考档**：`--variant <level>`（按后端提供商而定，如 `minimal`、`low`、`medium`、`high`、`max`），将实际生效档位写入 `metadata.json` 的 `effort`；模型无思考变体时填 `default`。

## 原始 Usage 输出结构与 SPEC.md 四栏映射

`opencode run --format json` 在每个 LLM 调用步骤结束时会输出一条 `type: "step_finish"` JSONL 事件：

```json
{
  "type": "step_finish",
  "timestamp": 1735200000000,
  "sessionID": "ses_...",
  "part": {
    "id": "prt_01...",
    "sessionID": "ses_...",
    "messageID": "msg_01...",
    "type": "step-finish",
    "reason": "stop",
    "cost": 0.0124,
    "tokens": {
      "total": 12450,
      "input": 1200,
      "output": 450,
      "reasoning": 800,
      "cache": {
        "read": 10000,
        "write": 0
      }
    }
  }
}
```

### 归一化映射规则（严格遵循 `SPEC.md`）

OpenCode 内部在生成 `part.tokens` 时已经跨 Provider 做了统一拆分：先算 `input = max(0, inputTokens - cacheRead - cacheWrite)`，再把思考量从输出中拆为 `output = max(0, outputTokens - reasoning)` 与 `reasoning`。因此映射规则如下：

| PPM 字段 | 原始字段来源（各 `step_finish` 的 `part.tokens`） | 处理规则 |
| --- | --- | --- |
| `input` | `part.tokens.input` | **已经扣除了 `cache.read` 与 `cache.write`**，直接按步骤累加，**切勿再次扣减** |
| `cache_read` | `part.tokens.cache.read` | 按步骤累加 |
| `cache_write` | `part.tokens.cache.write` | 若各步累计显式为 `0`（如 OpenAI / Gemini 后端）则保持 **`0`**；**一旦累计 `cache.write > 0`**，因 OpenCode 未在 `part.tokens.cache` 中区分 5m 与 1h TTL，缺少 5m 专属证明，`parse_usage.py` 默认置为 **`null`** 并在 `notes` 保留原始写量 |
| `output` | `part.tokens.output + part.tokens.reasoning` | **`part.tokens.output` 不含推理 token**，**必须把 `part.tokens.reasoning` 加回 `output`** 后按步骤累加 |

多步去重与 `export` 注意事项：

1. 每个 `step_finish` 事件对应单个 LLM 步的增量消耗；若同一 `part.id` 在流中重复出现，仅保留最后一条，随后对全部不同 `part.id` 求和。
2. 如使用事后导出的 `opencode export <sessionID>` JSON，**切勿直接读取 `messages[].info.tokens`**（该字段在每步结束时被最新一步覆盖，不是整条消息的累加值！），而应遍历所有 `messages[].parts[]` 中 `type == "step-finish"` 的对象并按 `part.id` 去重累加。

### 使用 `parse_usage.py` 解析示例

Linux / macOS（bash）：

```bash
python3 skills/ppm-submit/scripts/parse_usage.py --harness opencode "$RAW_LOG"
```

Windows（PowerShell）：

```powershell
python skills/ppm-submit/scripts/parse_usage.py --harness opencode $RawLog
```

## 注意事项与常见坑

- **必须同时覆盖 `XDG_CONFIG_HOME` 与 `OPENCODE_CONFIG_DIR`**：OpenCode 全局配置读取器使用 `XDG_CONFIG_HOME/opencode`，仅设 `OPENCODE_CONFIG_DIR` 仍会合并读取 `~/.config/opencode/opencode.json` 中的个人 MCP 与配置；同时设两个变量并保持 `XDG_DATA_HOME` 不变，才能既彻底清空全局配置又保留 `auth.json` 登录态。
- **不要误减 `cache.read` 或漏加 `reasoning`**：与 Codex / AGY 相反，OpenCode 的 `part.tokens.input` 已经排除缓存，而 `part.tokens.output` 已经排除 `reasoning`。
- **Anthropic 正值 `cache_write` 默认记 `null`**：因 OpenCode 的 `part.tokens.cache.write` 合并报告写量且无 5m/1h TTL 细分字段，正值写量在 `parse_usage.py` 中会安全置为 `null`（并在 `notes` 保留原值），避免将 1h 缓存写误按 5m 费率换算。
- **企业远端配置提醒**：若当前账号绑定了自动下发远端配置的组织（org config）或 well-known 远端配置且注入了自定义 MCP / 规则，请核查后如实标注 `setup: "custom"`。
- **禁止切回默认非 JSON 输出**：`--format default` 仅输出人类可读文本，不包含每步 `tokens` 统计；务必保持 `--format json`。
