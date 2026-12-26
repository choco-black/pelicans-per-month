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

在仓库外部创建独立空沙箱目录 `<sandbox_dir>`（仅含 `prompt.txt`、`TASK.md`、`acceptance.py`、`ppm.py`），另在**沙箱外部**准备：
1. 一个空目录 `<empty_skills_dir>`（传给 `--skills-dir`，用于彻底替换自动发现的个人/项目/`~/.agents/skills/` 技能目录）；
2. 一个独立的 `<kimi_home>` 目录作为 `KIMI_CODE_HOME`：
   - **订阅 / OAuth 登录**：先在独立目录执行一次 `KIMI_CODE_HOME="<kimi_home>" kimi login`（不安装任何插件、MCP 或 `AGENTS.md`）；
   - **API Key 模式**：无需提前登录，直接通过 `KIMI_MODEL_NAME`、`KIMI_MODEL_API_KEY`（及可选 `KIMI_MODEL_BASE_URL`、`KIMI_MODEL_PROVIDER_TYPE`、`KIMI_MODEL_THINKING_EFFORT`）在内存中注入临时 Provider。

关键参数与环境变量说明（均来自 `MoonshotAI/kimi-code` 官方文档与 `apps/kimi-code/src/cli/options.ts` 源码）：

- `-p` / `--prompt` + `--file <path>`：非交互单次执行并直接从文件读取提示词。**注意参数冲突规则（源码实锤）**：`-p` **严禁**与 `--yolo`、`--auto` 或 `--plan` 同时传入（会直接报错退出！`-p` 模式本身已默认按 `auto` 权限放行常规文件与 Shell 操作）。
- `--output-format stream-json`：仅与 `-p` 同用，按行输出 JSONL，并在结束行输出 `{"role":"meta","type":"session.resume_hint","session_id":"..."}`，便于脚本精确定位会话的 `wire.jsonl`。
- `--skills-dir <empty_skills_dir>`：本次启动**替换**所有自动发现的技能目录（包括 `~/.agents/skills/`）。
- `KIMI_CODE_TOOLS_DISABLED="Agent,AgentSwarm,mcp__*"`：禁用子 Agent、Swarm 与全部 MCP 工具。
- `KIMI_CODE_BUILTIN_PRODUCT_SKILLS=0`、`KIMI_DISABLE_TELEMETRY=1`、`KIMI_CODE_NO_AUTO_UPDATE=1`、`KIMI_CODE_TRUST_WORKSPACE=1`：关闭内置产品说明技能、遥测、自动更新检查，并为当前进程临时信任空沙箱目录。

### Linux / macOS（bash）

```bash
SANDBOX="/tmp/ppm-sandbox"
KIMI_HOME="/tmp/ppm-kimi-home"
EMPTY_SKILLS="/tmp/ppm-empty-skills"
STDOUT_LOG="/tmp/ppm-kimi-stdout.jsonl"
mkdir -p "$KIMI_HOME" "$EMPTY_SKILLS"

# 若使用 OAuth 订阅，先一次性登录该纯净目录：
# KIMI_CODE_HOME="$KIMI_HOME" kimi login

(
  cd "$SANDBOX"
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

# 从 stdout 末尾读取 session_id，定位精确用量所在的 wire.jsonl
SID=$(python3 -c 'import json,sys
for line in open(sys.argv[1], encoding="utf-8"):
    obj = json.loads(line)
    if obj.get("type") == "session.resume_hint":
        print(obj["session_id"])
' "$STDOUT_LOG")
WIRE_LOG=$(find "$KIMI_HOME/sessions" -path "*/$SID/agents/main/wire.jsonl" | head -n 1)
echo "Wire log: $WIRE_LOG"
```

### Windows（PowerShell）

```powershell
$Sandbox     = Join-Path $env:TEMP "ppm-sandbox"
$KimiHome    = Join-Path $env:TEMP "ppm-kimi-home"
$EmptySkills = Join-Path $env:TEMP "ppm-empty-skills"
$StdoutLog   = Join-Path $env:TEMP "ppm-kimi-stdout.jsonl"
New-Item -ItemType Directory -Force -Path $KimiHome, $EmptySkills | Out-Null

# 若使用 OAuth 订阅，先一次性登录该纯净目录：
# $env:KIMI_CODE_HOME = $KimiHome; kimi login

$env:KIMI_CODE_HOME = $KimiHome
$env:KIMI_CODE_TOOLS_DISABLED = "Agent,AgentSwarm,mcp__*"
$env:KIMI_CODE_BUILTIN_PRODUCT_SKILLS = "0"
$env:KIMI_DISABLE_TELEMETRY = "1"
$env:KIMI_CODE_NO_AUTO_UPDATE = "1"
$env:KIMI_CODE_TRUST_WORKSPACE = "1"
$env:KIMI_MODEL_THINKING_EFFORT = "high"
Push-Location $Sandbox
try {
  kimi -p `
    --file (Join-Path $Sandbox "prompt.txt") `
    --model kimi-code/k3 `
    --skills-dir $EmptySkills `
    --output-format stream-json `
    | Out-File -FilePath $StdoutLog -Encoding utf8
} finally {
  Pop-Location
  Remove-Item Env:KIMI_CODE_HOME, Env:KIMI_CODE_TOOLS_DISABLED, Env:KIMI_CODE_BUILTIN_PRODUCT_SKILLS, Env:KIMI_DISABLE_TELEMETRY, Env:KIMI_CODE_NO_AUTO_UPDATE, Env:KIMI_CODE_TRUST_WORKSPACE, Env:KIMI_MODEL_THINKING_EFFORT -ErrorAction SilentlyContinue
}

# 定位会话 wire.jsonl
$Sid = (Get-Content $StdoutLog | ForEach-Object { $_ | ConvertFrom-Json } | Where-Object { $_.type -eq "session.resume_hint" } | Select-Object -Last 1).session_id
$WireLog = (Get-ChildItem -Path (Join-Path $KimiHome "sessions") -Recurse -Filter "wire.jsonl" | Where-Object { $_.FullName -like "*$Sid*agents*main*wire.jsonl" } | Select-Object -First 1).FullName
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
| `cache_write` | `sum(usage.inputCacheCreation)` | Kimi / OpenAI 等无单独付费写渠道通常为 `0`；若通过 Anthropic 协议调用且无法确认全为 5 分钟缓存写，记 `null` |
| `output` | `sum(usage.output)` | 直接累加（含思考输出） |

去重与过滤规则：

1. **逐条累加 `type == "usage.record"`**：跳过 `usageScope == "prediction"`（下一句预测提示，不属于正式作画推理）。
2. **切勿同时累加 `step.end` 里的 `ev.usage`**：`step.end` 仅用于计算上下文窗口占用，与 `usage.record` 属于同一批请求，避免重复计数。
3. **核查 `source`**：若任一记录出现 `source == "estimated"` 或 `"partial"`（服务端未返回实测值、由本地估算），对应估算项不得冒充实测计数，应记 `null`。

### 使用 `parse_usage.py` 解析示例

```bash
python3 skills/ppm-submit/scripts/parse_usage.py --harness kimi-code "$WIRE_LOG"
```

Windows PowerShell 可将 `python3` 替换为 `python`。

## 官方文档与注意事项

- 官方仓库：[MoonshotAI/kimi-code](https://github.com/MoonshotAI/kimi-code)
- 命令参数参考：[`kimi` Command](https://www.kimi.com/code/docs/en/reference/kimi-command)
- 配置文件与环境变量：[Configuration files](https://www.kimi.com/code/docs/en/configuration/config-files) · [Environment variables](https://www.kimi.com/code/docs/en/configuration/env-vars)
- 数据与会话目录：[Data locations](https://www.kimi.com/code/docs/en/configuration/data-locations)
- **不要把 `-p` 和 `--yolo` / `--auto` / `--plan` 混写**：官方 `options.ts` 明确将其视为冲突参数并直接报错；非交互打印模式 `-p` 已内置自动放行权限。
- **核查 `~/.agents/AGENTS.md`**：官方 `data-locations.md` 提醒跨工具通用的 `~/.agents/AGENTS.md` 不会随 `KIMI_CODE_HOME` 迁移；标记 `"clean"` 前请确认本机主目录下无 `~/.agents/AGENTS.md` 注入全局提示词，否则请标 `"custom"`。
- **单模型约束**：不要在纯净 `config.toml` 中配置 `[secondary_model]` 子代理模型池，确保全程单模型。
