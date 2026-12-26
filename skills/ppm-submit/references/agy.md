# Antigravity CLI（`agy-cli`）纯净运行配方

## 概览

| 项目 | 说明 |
| --- | --- |
| 建议 `harness` ID | `agy-cli` |
| 版本查看命令 | `agy --version`（输出形如 `1.6.4`，直接写入 `metadata.json` 的 `version`） |
| 纯净隔离等级 | **有条件支持 `setup: "clean"`**（CLI 参数 + `--settings` 可隔离共享 server、斜杠技能展开与 MCP 调用，运行前仍须确认全局 `~/.gemini/config/` 无生效的自定义规则/插件/Hooks） |
| 推荐原始输出 | `--output-format json`（单条最终 JSON；`--output-format stream-json` 末条 `event == "result"` 同构） |
| 凭据与登录态 | `-p` 无头模式直接复用已登录的 Antigravity 账号凭据（需先完成一次交互式 `agy login`） |

## 纯净沙箱启动命令

复用 `SKILL.md` 第 1 步创建的独立临时目录 `$RUN_DIR`（Windows 为 `$RunDir`，内含 `sandbox/`、`config/`、`logs/` 子目录，位于 Git 仓库外部；`sandbox/` 仅放入 `prompt.txt`、`TASK.md`、`acceptance.py`、`ppm.py`）。先在 `config/` 目录准备临时设置覆盖文件 `agy-clean.json`（`--settings` 仅对本次会话生效，不会写回 `~/.gemini/antigravity-cli/settings.json`）：

```json
{
  "disableSlashCommands": true,
  "enableTerminalSandbox": true,
  "toolPermission": "proceed-in-sandbox",
  "allowNonWorkspaceAccess": false,
  "permissions": {
    "allow": ["command(*)"],
    "deny": ["mcp(*)"]
  }
}
```

关键隔离参数说明：

- `--disable-slash-commands`：在 `-p` 无头模式下禁止斜杠命令与技能自动展开。
- `--no-server`：启动独立的内置 language server，不附着本机共享常驻 CLI server，避免串会话状态。
- `--sandbox`：启用 OS 原生终端沙箱（Linux namespaces / macOS seatbelt / Windows 11 24H2+ AppContainer；如宿主机不支持则自动回退无效果）。
- `--settings <agy-clean.json>`：通过 `permissions.deny: ["mcp(*)"]` 利用 `Deny > Ask > Allow` 最高优先级封锁全部本地与远程 MCP 工具调用（即使使用 `--dangerously-skip-permissions`，`deny` 规则依然生效）。
- `--dangerously-skip-permissions`：当宿主机未具备终端沙箱或需要全自动完成沙箱内读写与 `acceptance.py` 自测时可附加此参数；在空沙箱目录下同时保留 `permissions.deny: ["mcp(*)"]`。
- `--output-format json`：输出结构化单条 JSON（含完整 `usage` 统计）。

### Linux / macOS（bash）

```bash
: "${RUN_DIR:?请先按 SKILL.md 第 1 步创建 RUN_DIR 并复制四个题目文件到 \$RUN_DIR/sandbox}"
RUN_DIR="$(cd "$RUN_DIR" && pwd -P)" || exit 1
SANDBOX="$RUN_DIR/sandbox"
CLEAN_CFG="$RUN_DIR/config/agy-clean.json"
RAW_LOG="$RUN_DIR/logs/agy-raw.json"
mkdir -p "$RUN_DIR/config" "$RUN_DIR/logs" || exit 1
for f in prompt.txt TASK.md acceptance.py ppm.py; do
  [ -f "$SANDBOX/$f" ] || { echo "缺少 $SANDBOX/$f" >&2; exit 1; }
done

cat > "$CLEAN_CFG" <<'EOF'
{
  "disableSlashCommands": true,
  "enableTerminalSandbox": true,
  "toolPermission": "proceed-in-sandbox",
  "allowNonWorkspaceAccess": false,
  "permissions": {
    "allow": ["command(*)"],
    "deny": ["mcp(*)"]
  }
}
EOF

PROMPT_TEXT="$(cat "$SANDBOX/prompt.txt")"
(
  cd "$SANDBOX" || exit 1
  unset OLDPWD
  agy -p "$PROMPT_TEXT" \
    --disable-slash-commands \
    --no-server \
    --sandbox \
    --settings "$CLEAN_CFG" \
    --dangerously-skip-permissions \
    --model gemini-4-neon \
    --effort high \
    --output-format json \
    > "$RAW_LOG"
)
```

### Windows（PowerShell）

```powershell
if (-not $RunDir) { throw "请先按 SKILL.md 第 1 步创建 `$RunDir 并复制四个题目文件到 `$RunDir\sandbox" }
$RunDir   = (Resolve-Path -LiteralPath $RunDir).Path
$Sandbox  = Join-Path $RunDir "sandbox"
$CfgDir   = Join-Path $RunDir "config"
$LogsDir  = Join-Path $RunDir "logs"
$CleanCfg = Join-Path $CfgDir "agy-clean.json"
$RawLog   = Join-Path $LogsDir "agy-raw.json"
New-Item -ItemType Directory -Force -Path $CfgDir, $LogsDir | Out-Null
foreach ($f in @("prompt.txt", "TASK.md", "acceptance.py", "ppm.py")) {
  $p = Join-Path $Sandbox $f
  if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { throw "缺少 $p" }
}

@'
{
  "disableSlashCommands": true,
  "enableTerminalSandbox": true,
  "toolPermission": "proceed-in-sandbox",
  "allowNonWorkspaceAccess": false,
  "permissions": {
    "allow": ["command(*)"],
    "deny": ["mcp(*)"]
  }
}
'@ | Set-Content -LiteralPath $CleanCfg -Encoding utf8

$PromptText        = Get-Content -LiteralPath (Join-Path $Sandbox "prompt.txt") -Raw -Encoding utf8
$pushed            = $false
$prevConsoleOutEnc = [Console]::OutputEncoding
try {
  [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
  Push-Location -LiteralPath $Sandbox -ErrorAction Stop
  $pushed = $true
  agy -p $PromptText `
    --disable-slash-commands `
    --no-server `
    --sandbox `
    --settings $CleanCfg `
    --dangerously-skip-permissions `
    --model gemini-4-neon `
    --effort high `
    --output-format json `
    | Out-File -LiteralPath $RawLog -Encoding utf8
} finally {
  if ($pushed) { Pop-Location }
  [Console]::OutputEncoding = $prevConsoleOutEnc
}
```

## 模型与思考档参数

- **模型**：`--model <model>`，先运行 `agy models` 查看可用模型 slug（例如 `gemini-4-neon`、`gemini-4-carbon`、`gemini-4-hydrogen`）。**切勿选择多模型协作的 `Orchestrator`**，因为 `SPEC.md` 要求单次挑战固定单一实际模型。`metadata.json` 的 `model` 必须对齐上游 [Fei-Craft/real-api-pricing](https://github.com/Fei-Craft/real-api-pricing/blob/main/data/adopted.csv) 的 `served_model` 列。
- **思考档**：`--effort <level>`，CLI 支持 `none`、`low`、`medium`、`high`、`xhigh`、`max`（不同模型支持的档位子集不同），将实际生效档位写入 `metadata.json` 的 `effort`。

## 原始 Usage 输出结构与 SPEC.md 四栏映射

`--output-format json` 会在会话结束时输出单行 JSON：

```json
{
  "conversation_id": "055a398f-db14-4c5f-abbb-1bf03f8120a7",
  "status": "SUCCESS",
  "response": "...",
  "duration_seconds": 48.23,
  "num_turns": 1,
  "usage": {
    "input_tokens": 10415,
    "output_tokens": 657,
    "thinking_tokens": 616,
    "cache_read_tokens": 8113,
    "total_tokens": 11072
  }
}
```

若使用 `--output-format stream-json`，过程会输出多条 `event: "step_update"`，并在最后输出一条 `event: "result"`，其 `result.usage` 与上述 `json` 模式完全同构（已是整场会话全部步骤的累计总和）。

### 归一化映射规则（严格遵循 `SPEC.md`）

实测官方无头文档的恒等式：`input_tokens + output_tokens == total_tokens`、`cache_read_tokens <= input_tokens`、`thinking_tokens <= output_tokens`。据此映射如下：

| PPM 字段 | 原始字段来源 | 处理规则 |
| --- | --- | --- |
| `input` | `usage.input_tokens - usage.cache_read_tokens` | `input_tokens` **已包含** `cache_read_tokens`，**必须扣减**：`max(0, input_tokens - cache_read_tokens)`；若调用的是 Anthropic 模型且日志缺失 `cache_write_tokens`，因无法从 `input_tokens` 中拆分缓存写，**`input` 与 `cache_write` 均须置为 `null`** |
| `cache_read` | `usage.cache_read_tokens` | 直接取值 |
| `cache_write` | 无该字段 | Gemini 模型无独立缓存写费，传入 `--model <gemini-model>` 时填 **`0`**；若通过 `agy` 调用了带独立缓存写计费的 Anthropic 模型（或未传 `--model` 无法确认后端），因输出未披露写量必须填 **`null`** |
| `output` | `usage.output_tokens` | `output_tokens` **已包含** `thinking_tokens`，**直接取 `output_tokens`，切勿再加 `thinking_tokens`** |

去重规则：

- 解析 `stream-json` 时，**只取末条 `event == "result"` 的 `result.usage`**；切勿把前面 `step_update` 里的分步 `usage` 与 `result.usage` 叠加（若流中缺少 `event == "result"`，解析器会直接报错而不会回退到不完整的 `step_update`）。
- 若运行未正常完成（`status != "SUCCESS"`），需结合 `error` 字段排查原因。

### 使用 `parse_usage.py` 解析示例

由于 `agy --output-format json` 的顶层 JSON 不包含实际模型名，调用 `parse_usage.py` 时请**务必传入 `--model <id>`**（例如 `--model gemini-4-neon`），以便准确判断 `cache_write` 口径（Gemini 为 `0`，Anthropic 缺缓存写明细时 `cache_write` 与未拆分 `input` 均为 `null`）。

Linux / macOS（bash）：

```bash
python3 skills/ppm-submit/scripts/parse_usage.py --harness agy-cli --model gemini-4-neon "$RAW_LOG"
```

Windows（PowerShell）：

```powershell
python skills/ppm-submit/scripts/parse_usage.py --harness agy-cli --model gemini-4-neon $RawLog
```

## 注意事项与常见坑

- **全局 `~/.gemini/config/` 隔离边界（重要）**：`agy` 目前没有单个命令行开关能临时屏蔽全局 `~/.gemini/config/` 下的用户规则（全局 `GEMINI.md` / `AGENTS.md` / `always_on` rules）、全局已启用的 plugins 与 hooks。运行前务必检查 `agy plugin list`、`agy mcp list` 以及 `~/.gemini/config/`：
  - 若全局无自定义规则/插件/Hooks（或已事先禁用），配合上述命令与空沙箱目录可填 `"setup": "clean"`；
  - 若宿主机存在生效中的全局自定义规则/插件/Hooks 且未清理，必须如实填 `"setup": "custom"`（作品仍可进入展览馆，但不参与正式榜单统计）。
- **Windows 行内 JSON 传参坑**：在 Windows PowerShell 中不要把大段 JSON 直接内联传给 `--settings '{...}'`，务必先写入临时 `.json` 文件再传文件路径，避免引号被 shell 剥离。
- **不要误用 `duration_seconds` 替代自计时**：`duration_seconds` 可作核对参考，但请仍以编排侧单调时钟起止差记录 `duration_ms`。
- **检查 `status` 字段**：无头模式下如果工具被权限拦截可能会软拒绝但退出码仍为 `0`，请检查返回 JSON 的 `status` 与产物 `pelican.html` 验收结果。
