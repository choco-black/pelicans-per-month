# Kimi Code CLI（`kimi-code`）纯净运行配方

> **仓库说明**：Moonshot AI 已归档早期 Python 版 `MoonshotAI/kimi-cli`，当前官方主力版本为 **Kimi Code CLI**（[MoonshotAI/kimi-code](https://github.com/MoonshotAI/kimi-code)，命令行入口仍为 `kimi`）。本配方全部基于 `MoonshotAI/kimi-code` 官方文档与源码核实。

## 概览

| 项目 | 说明 |
| --- | --- |
| 建议 `harness` ID | `kimi-code` |
| 版本查看命令 | `kimi --version`（或 `kimi -V`，取纯版本号写入 `metadata.json` 的 `version`） |
| 纯净隔离等级 | **条件纯净 `setup: "clean"`**（`KIMI_CODE_HOME` 可隔离 `config.toml`、`AGENTS.md`、`mcp.json`、`skills/`、`plugins/`、`sessions/`，搭配 `--skills-dir <空目录>` 替换自动发现的 `~/.agents/skills/`、`KIMI_CODE_TOOLS_DISABLED="Agent,AgentSwarm,mcp__*"` 与 `KIMI_CODE_BUILTIN_PRODUCT_SKILLS=0`；**但**切走 `KIMI_CODE_HOME` 会同时切走 OAuth `credentials/`，且 OS 主目录下的 `~/.agents/AGENTS.md` 仍需确认不存在；未完整隔离时如实标 `"custom"`） |
| 推荐原始输出 | **`kimi -p --output-format stream-json` 的 stdout 不含 Token 用量**（仅在末行输出 `session.resume_hint` 给出 `session_id`）；真实精确四栏 Token 保存在 `$KIMI_CODE_HOME/sessions/<workspaceId>/<sessionId>/agents/main/wire.jsonl` |
| 凭据与登录态 | 支持 OAuth（`kimi login`，保存在 `$KIMI_CODE_HOME/credentials/`）或 `KIMI_MODEL_*` 环境变量（纯 API Key 临时模型，不写配置文件） |

## 纯净/非交互启动命令

复用 `SKILL.md` 第 1 步在仓库外部创建的唯一临时根目录 `$RUN_DIR` / `$RunDir`，在其下使用互不嵌套的目录：
1. `sandbox/`：已仅复制 `prompt.txt`、`TASK.md`、`acceptance.py`、`ppm.py`；
2. `empty-skills/`：空目录（传给 `--skills-dir`，用于彻底替换自动发现的个人/项目/`~/.agents/skills/` 技能目录）；
3. `kimi-home/`：独立 `KIMI_CODE_HOME` 目录：
   - **订阅 / OAuth 登录**：先在独立目录执行一次 `KIMI_CODE_HOME="<kimi_home>" kimi login`（不安装任何插件、MCP 或 `AGENTS.md`）；
   - **API Key 模式**：无需提前登录，直接通过 `KIMI_MODEL_NAME`、`KIMI_MODEL_API_KEY`（及可选 `KIMI_MODEL_BASE_URL`、`KIMI_MODEL_PROVIDER_TYPE`、`KIMI_MODEL_THINKING_EFFORT`）在内存中注入临时 Provider；
4. `logs/`：保存 stdout JSONL。

关键参数与环境变量说明（均来自 `MoonshotAI/kimi-code` 官方文档与 `apps/kimi-code/src/cli/options.ts` 源码）：

- `-p` / `--prompt` + `--file <path>`：非交互单次执行并直接从文件读取提示词。**注意参数冲突规则（源码实锤）**：`-p` **严禁**与 `--yolo`、`--auto` 或 `--plan` 同时传入（会直接报错退出！`-p` 模式本身已默认按 `auto` 权限放行常规文件与 Shell 操作）。
- `--output-format stream-json`：仅与 `-p` 同用，按行输出 JSONL，并在结束行输出 `{"role":"meta","type":"session.resume_hint","session_id":"..."}`，便于脚本精确定位会话的 `wire.jsonl`。
- `--skills-dir <empty_skills_dir>`：本次启动**替换**所有自动发现的技能目录（包括 `~/.agents/skills/`）。
- `KIMI_CODE_TOOLS_DISABLED="Agent,AgentSwarm,mcp__*"`：禁用子 Agent、Swarm 与全部 MCP 工具。
- `KIMI_CODE_BUILTIN_PRODUCT_SKILLS=0`、`KIMI_DISABLE_TELEMETRY=1`、`KIMI_CODE_NO_AUTO_UPDATE=1`、`KIMI_CODE_TRUST_WORKSPACE=1`：关闭内置产品说明技能、遥测、自动更新检查，并为当前进程临时信任空沙箱目录。

### Linux / macOS（bash）

```bash
: "${RUN_DIR:?请先按 SKILL.md 第 1 步创建 RUN_DIR 并复制四个题目文件到 \$RUN_DIR/sandbox}"
RUN_DIR="$(cd "$RUN_DIR" && pwd -P)" || exit 1
SANDBOX="$RUN_DIR/sandbox"
KIMI_HOME="$RUN_DIR/kimi-home"
EMPTY_SKILLS="$RUN_DIR/empty-skills"
STDOUT_LOG="$RUN_DIR/logs/kimi-stdout.jsonl"
mkdir -p "$KIMI_HOME" "$EMPTY_SKILLS" "$RUN_DIR/logs" || exit 1
for f in prompt.txt TASK.md acceptance.py ppm.py; do
  [ -f "$SANDBOX/$f" ] || { echo "缺少 $SANDBOX/$f" >&2; exit 1; }
done

# 若使用 OAuth 订阅，先一次性登录该纯净目录：
# KIMI_CODE_HOME="$KIMI_HOME" kimi login

(
  cd "$SANDBOX" || exit 1
  unset OLDPWD
  KIMI_CODE_HOME="$KIMI_HOME" \
  KIMI_CODE_TOOLS_DISABLED="Agent,AgentSwarm,mcp__*" \
  KIMI_CODE_BUILTIN_PRODUCT_SKILLS=0 \
  KIMI_DISABLE_TELEMETRY=1 \
  KIMI_CODE_NO_AUTO_UPDATE=1 \
  KIMI_CODE_TRUST_WORKSPACE=1 \
  KIMI_MODEL_THINKING_EFFORT=high \
  kimi -p \
    --file "$SANDBOX/prompt.txt" \
    --model kimi-code/k3 \
    --skills-dir "$EMPTY_SKILLS" \
    --output-format stream-json \
    > "$STDOUT_LOG"
)
KIMI_EXIT=$?
if [ "$KIMI_EXIT" -ne 0 ]; then
  echo "kimi -p 退出失败 (exit=$KIMI_EXIT)" >&2
  exit "$KIMI_EXIT"
fi

# 严格校验 session_id 非空且仅匹配唯一 sessions/<workspaceId>/<sessionId>/agents/main/wire.jsonl
SID="$(python3 -c 'import json,sys
sid = ""
for line in open(sys.argv[1], encoding="utf-8"):
    obj = json.loads(line)
    if obj.get("type") == "session.resume_hint" and obj.get("session_id"):
        sid = str(obj["session_id"]).strip()
if not sid:
    raise SystemExit("Missing session_id in session.resume_hint")
print(sid)
' "$STDOUT_LOG")" || exit 1

WIRE_LOG="$(python3 -c 'import pathlib,sys
root, sid = pathlib.Path(sys.argv[1]) / "sessions", sys.argv[2]
matches = [p for p in root.glob(f"*/{sid}/agents/main/wire.jsonl") if p.is_file()]
if len(matches) != 1:
    raise SystemExit(f"Expected exactly 1 wire.jsonl for {sid}, found {len(matches)}")
print(matches[0])
' "$KIMI_HOME" "$SID")" || exit 1
echo "Wire log: $WIRE_LOG"
```

### Windows（PowerShell）

```powershell
if (-not $RunDir) { throw "请先按 SKILL.md 第 1 步创建 `$RunDir 并复制四个题目文件到 `$RunDir\sandbox" }
$RunDir      = (Resolve-Path -LiteralPath $RunDir -ErrorAction Stop).Path
$Sandbox     = Join-Path $RunDir "sandbox"
$KimiHome    = Join-Path $RunDir "kimi-home"
$EmptySkills = Join-Path $RunDir "empty-skills"
$LogDir      = Join-Path $RunDir "logs"
$StdoutLog   = Join-Path $LogDir "kimi-stdout.jsonl"
New-Item -ItemType Directory -Force -Path $KimiHome, $EmptySkills, $LogDir | Out-Null
foreach ($f in @("prompt.txt", "TASK.md", "acceptance.py", "ppm.py")) {
  $p = Join-Path $Sandbox $f
  if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { throw "缺少 $p" }
}

$Overrides = @{
  KIMI_CODE_HOME                   = $KimiHome
  KIMI_CODE_TOOLS_DISABLED         = "Agent,AgentSwarm,mcp__*"
  KIMI_CODE_BUILTIN_PRODUCT_SKILLS = "0"
  KIMI_DISABLE_TELEMETRY           = "1"
  KIMI_CODE_NO_AUTO_UPDATE         = "1"
  KIMI_CODE_TRUST_WORKSPACE        = "1"
  KIMI_MODEL_THINKING_EFFORT       = "high"
}
$PrevEnv = @{}
foreach ($k in $Overrides.Keys) {
  $PrevEnv[$k] = [Environment]::GetEnvironmentVariable($k, "Process")
}
$PrevConsoleEncoding = [Console]::OutputEncoding
$pushed = $false
try {
  foreach ($k in $Overrides.Keys) {
    [Environment]::SetEnvironmentVariable($k, $Overrides[$k], "Process")
  }
  [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
  # 若使用 OAuth 订阅，先在已隔离的 $env:KIMI_CODE_HOME 下取消下一行注释完成一次登录（finally 会自动恢复原环境变量）：
  # kimi login
  Push-Location -LiteralPath $Sandbox -ErrorAction Stop
  $pushed = $true
  kimi -p `
    --file (Join-Path $Sandbox "prompt.txt") `
    --model kimi-code/k3 `
    --skills-dir $EmptySkills `
    --output-format stream-json `
    | Out-File -LiteralPath $StdoutLog -Encoding utf8
  $KimiExit = $LASTEXITCODE
  if ($KimiExit -ne 0) { throw "kimi -p 退出失败 (exit=$KimiExit)" }
} finally {
  if ($pushed) { Pop-Location }
  [Console]::OutputEncoding = $PrevConsoleEncoding
  foreach ($k in $PrevEnv.Keys) {
    [Environment]::SetEnvironmentVariable($k, $PrevEnv[$k], "Process")
  }
}

# 严格校验 $Sid 非空且精确匹配唯一 sessions/<workspaceId>/<sessionId>/agents/main/wire.jsonl
$Sid = (Get-Content -LiteralPath $StdoutLog -Encoding utf8 | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { $_.type -eq "session.resume_hint" -and $_.session_id } | Select-Object -Last 1).session_id
if ([string]::IsNullOrWhiteSpace($Sid)) { throw "Missing session_id in session.resume_hint" }
$WireMatches = @(Get-ChildItem -LiteralPath (Join-Path $KimiHome "sessions") -Directory | ForEach-Object {
  $candidate = Join-Path $_.FullName (Join-Path $Sid "agents\main\wire.jsonl")
  if (Test-Path -LiteralPath $candidate -PathType Leaf) { $candidate }
})
if ($WireMatches.Count -ne 1) { throw "Expected exactly 1 wire.jsonl for $Sid, found $($WireMatches.Count)" }
$WireLog = $WireMatches[0]
Write-Output "Wire log: $WireLog"
```

## 模型与思考档参数

- **模型**：`-m` / `--model <alias>`（引用 `$KIMI_CODE_HOME/config.toml` 中 `[models.<alias>]` 的别名，如 `kimi-code/k3`、`kimi-code/kimi-for-coding`），或通过 `KIMI_MODEL_NAME` + `KIMI_MODEL_API_KEY` 临时定义。写入 `metadata.json` 的 `model` 时请对齐上游 [Fei-Craft/real-api-pricing](https://github.com/Fei-Craft/real-api-pricing/blob/main/data/adopted.csv) 的 `served_model` 列（如 `kimi-k3`、`kimi-k3.1-pro`、`kimi-k2.7-code`）。
- **思考档**：通过环境变量 `KIMI_MODEL_THINKING_EFFORT`（支持 `low`、`medium`、`high`、`xhigh`、`max`，作用于 `kimi` 提供方）或 `config.toml` 的 `[thinking] enabled` / `effort` 设置；未显式设置时沿用模型默认档，如实写入 `metadata.json` 的 `effort`。

## 原始 Usage 输出结构与 SPEC.md 四栏映射

**重要源码核实**：
1. `apps/kimi-code/src/cli/prompt-render.ts` 中的 `PromptJsonWriter` 仅向 `--output-format stream-json` stdout 输出 `assistant`、`tool`、`turn.step.retrying`、`system.version` 与 `session.resume_hint`，**不包含任何 Token 计数**。
2. 真实 Token 用量持久化在会话目录的 **`agents/main/wire.jsonl`**（若启用了子 Agent，还会有 `agents/agent-*/wire.jsonl`）的 `type == "usage.record"` 记录中（Schema 来自 `packages/core/src/llm/usage.ts` 与 `apps/vis/server/src/lib/context-projector.ts`）：

```json
{
  "type": "usage.record",
  "usageScope": "session",
  "model": "k3",
  "usage": {
    "inputOther": 4200,
    "output": 1850,
    "inputCacheRead": 36800,
    "inputCacheCreation": 0,
    "source": "remote",
    "cacheReported": true
  }
}
```

### 归一化映射规则（严格遵循 `SPEC.md`）

在 `packages/core/src/llm/usage.ts` 中，`inputTotal(usage) = usage.inputOther + (usage.inputCacheRead ?? 0) + usage.inputCacheCreation`，说明 Kimi Code 内部四栏**天然互斥**！

| PPM 字段 | 原始字段来源（`wire.jsonl` 中 `type == "usage.record"`） | 处理规则 |
| --- | --- | --- |
| `input` | `sum(usage.inputOther)` | 已排除缓存读与缓存写，**直接累加，不要扣减** |
| `cache_read` | `sum(usage.inputCacheRead)` | 仅当每条记录均上报了 `inputCacheRead`（且 `cacheReported !== false`）时累加；若任一轮缺失 `inputCacheRead`，记 `null` |
| `cache_write` | `sum(usage.inputCacheCreation)` | 显式 `0` 记 `0`（Kimi / OpenAI 等无单独付费写渠道通常为 `0`）；因 `wire.jsonl` 未区分 5 分钟与 1 小时缓存写，**当 `sum(inputCacheCreation) > 0` 且缺乏明确 5 分钟写证明时，`parse_usage.py` 默认将 `cache_write` 置为 `null` 并在 `notes` 保留原始写总量** |
| `output` | `sum(usage.output)` | 直接累加（含思考输出） |

去重与过滤规则：

1. **逐条累加 `type == "usage.record"`**：跳过 `usageScope == "prediction"`（下一句预测提示，不属于正式作画推理）。
2. **切勿同时累加 `step.end` 里的 `ev.usage`**：`step.end` 仅用于计算上下文窗口占用，与 `usage.record` 属于同一批请求，避免重复计数。
3. **核查 `source`**：若任一记录出现 `source == "estimated"` 或 `"partial"`（服务端未返回实测值、由本地估算），对应估算项不得冒充实测计数，应记 `null`。

### 使用 `parse_usage.py` 解析示例

Linux / macOS（bash）：

```bash
python3 skills/ppm-submit/scripts/parse_usage.py --harness kimi-code "$WIRE_LOG"
```

Windows（PowerShell）：

```powershell
python skills/ppm-submit/scripts/parse_usage.py --harness kimi-code $WireLog
```

## 官方文档与注意事项

- 官方仓库：[MoonshotAI/kimi-code](https://github.com/MoonshotAI/kimi-code)
- 命令参数参考：[`kimi` Command](https://www.kimi.com/code/docs/en/reference/kimi-command)
- 配置文件与环境变量：[Configuration files](https://www.kimi.com/code/docs/en/configuration/config-files) · [Environment variables](https://www.kimi.com/code/docs/en/configuration/env-vars)
- 数据与会话目录：[Data locations](https://www.kimi.com/code/docs/en/configuration/data-locations)
- **不要把 `-p` 和 `--yolo` / `--auto` / `--plan` 混写**：官方 `options.ts` 明确将其视为冲突参数并直接报错；非交互打印模式 `-p` 已内置自动放行权限。
- **核查 `~/.agents/AGENTS.md`**：官方 `data-locations.md` 提醒跨工具通用的 `~/.agents/AGENTS.md` 不会随 `KIMI_CODE_HOME` 迁移；标记 `"clean"` 前请确认本机主目录下无 `~/.agents/AGENTS.md` 注入全局提示词，否则请标 `"custom"`。
- **单模型约束**：不要在纯净 `config.toml` 中配置 `[secondary_model]` 子代理模型池，确保全程单模型。
