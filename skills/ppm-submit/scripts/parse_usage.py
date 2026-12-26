#!/usr/bin/env python3
"""Parse and normalize raw CLI usage logs into PPM v1 four-column token counts.

Python 3.11+, standard library only. Strictly follows SPEC.md normalization:
- Four mutually exclusive non-negative integer columns: input, cache_read,
  cache_write (5-minute cache write only), output (including reasoning/thinking).
- Deduplicates streaming / repeated / cumulative events.
- Subtracts cache tokens from input ONLY for inclusive providers/CLIs.
- Adds reasoning/thinking tokens into output ONLY where output excludes them.
- Sets cache_write to null when Anthropic 1h (or non-5m) writes are detected.
- Never fabricates 0 for missing or unknown fields (outputs null + notes).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

FIELDS = ("input", "cache_read", "cache_write", "output")

_ANTHROPIC_HINTS = ("claude", "anthropic")
_NO_CACHE_WRITE_HINTS = (
    "gemini",
    "gpt-",
    "gpt4",
    "gpt5",
    "gpt6",
    "o1",
    "o3",
    "o4",
    "codex",
    "qwen",
    "deepseek",
    "kimi",
    "moonshot",
    "grok",
    "glm",
    "minimax",
    "llama",
    "mistral",
    "doubao",
    "seed",
)


def _as_nonneg_int(val: Any) -> int | None:
    if type(val) is int and val >= 0:
        return val
    return None


def _is_anthropic_model(model: str | None) -> bool:
    if not model:
        return False
    low = model.lower()
    return any(h in low for h in _ANTHROPIC_HINTS)


def _is_no_cache_write_model(model: str | None) -> bool:
    if not model or _is_anthropic_model(model):
        return False
    low = model.lower()
    return any(h in low for h in _NO_CACHE_WRITE_HINTS)


def _read_text(path_arg: str) -> str:
    if path_arg == "-":
        return sys.stdin.read()
    path = Path(path_arg)
    if not path.is_file():
        raise FileNotFoundError(f"日志文件不存在: {path_arg}")
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")


def _load_json_records(text: str) -> tuple[Any, list[dict[str, Any]], int]:
    """Parse single JSON document (object or array) or JSONL stream.

    Returns (top_level_obj_or_None, list_of_dict_records, skipped_non_json_lines).
    """
    stripped = text.strip()
    if not stripped:
        raise ValueError("日志内容为空")

    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        parsed = None

    if isinstance(parsed, dict):
        return parsed, [parsed], 0
    if isinstance(parsed, list):
        dicts = [item for item in parsed if isinstance(item, dict)]
        if not dicts:
            raise ValueError("JSON 数组中不包含任何对象记录")
        return parsed, dicts, 0

    records: list[dict[str, Any]] = []
    skipped = 0
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            skipped += 1
            continue
        if isinstance(obj, dict):
            records.append(obj)
        elif isinstance(obj, list):
            records.extend(item for item in obj if isinstance(item, dict))

    if records:
        return None, records, skipped

    # Fallback: concatenated multi-line JSON objects
    decoder = json.JSONDecoder()
    idx = 0
    n = len(text)
    while idx < n:
        while idx < n and text[idx].isspace():
            idx += 1
        if idx >= n:
            break
        try:
            obj, end = decoder.raw_decode(text, idx)
        except json.JSONDecodeError:
            next_nl = text.find("\n", idx)
            if next_nl == -1:
                break
            idx = next_nl + 1
            continue
        if isinstance(obj, dict):
            records.append(obj)
        elif isinstance(obj, list):
            records.extend(item for item in obj if isinstance(item, dict))
        idx = end

    if not records:
        raise ValueError("无法从日志中解析出任何有效 JSON 对象")
    return None, records, skipped


def _extract_anthropic_cache_write(
    usage: dict[str, Any], notes: list[str]
) -> tuple[int | None, bool]:
    """Extract 5-minute cache write from Anthropic-style usage dict.

    Returns (cache_write_or_None, detected_non_5m_write).
    """
    total_cw = _as_nonneg_int(usage.get("cache_creation_input_tokens"))
    c1h_flat = _as_nonneg_int(usage.get("cache_creation_1h_input_tokens"))
    if c1h_flat is not None and c1h_flat > 0:
        notes.append(
            f"检测到 Anthropic 1h 缓存写 (cache_creation_1h_input_tokens={c1h_flat})，"
            "PPM v1 不单独建模 1h 写，cache_write 已置为 null。"
        )
        return None, True

    cc = usage.get("cache_creation")
    if isinstance(cc, dict):
        e1h = _as_nonneg_int(cc.get("ephemeral_1h_input_tokens"))
        e5m = _as_nonneg_int(cc.get("ephemeral_5m_input_tokens"))
        if e1h is not None and e1h > 0:
            notes.append(
                f"检测到 Anthropic 1h 缓存写 (ephemeral_1h_input_tokens={e1h})，"
                "PPM v1 仅建模 5m 缓存写，cache_write 已置为 null。"
            )
            return None, True
        if e5m is not None:
            if total_cw is not None and total_cw > e5m:
                notes.append(
                    f"cache_creation_input_tokens ({total_cw}) 大于 ephemeral_5m_input_tokens ({e5m})，"
                    "存在无法分离的非 5m 缓存写，cache_write 已置为 null。"
                )
                return None, True
            return e5m, False

    if total_cw is not None:
        if total_cw > 0 and not isinstance(cc, dict):
            notes.append(
                "日志未提供 cache_creation 5m/1h 细分字段；如底层启用了 Anthropic 1h 缓存写，请手动将 cache_write 改为 null。"
            )
        return total_cw, False

    return None, False


def _result(
    harness: str,
    model: str | None,
    inp: int | None,
    cache_read: int | None,
    cache_write: int | None,
    output: int | None,
    notes: list[str],
) -> dict[str, Any]:
    dedup_notes: list[str] = []
    for n in notes:
        if n not in dedup_notes:
            dedup_notes.append(n)
    return {
        "harness": harness,
        "model": model,
        "usage": {
            "input": inp,
            "cache_read": cache_read,
            "cache_write": cache_write,
            "output": output,
        },
        "notes": dedup_notes,
    }


def _parse_claude(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []
    results = [r for r in records if r.get("type") == "result"]
    if not results:
        raise ValueError("未找到 Claude Code type='result' 结束事件（请勿仅提供中途流式片段）")
    res = results[-1]
    if len(results) > 1:
        notes.append(f"日志包含 {len(results)} 条 result 事件，已仅取最后一条累计汇总。")

    usage = res.get("usage") if isinstance(res.get("usage"), dict) else None
    model_usage = res.get("modelUsage") if isinstance(res.get("modelUsage"), dict) else None

    model: str | None = model_hint
    if model_usage:
        models = list(model_usage.keys())
        if len(models) == 1:
            model = models[0]
        elif len(models) > 1:
            def _m_total(entry: Any) -> int:
                if not isinstance(entry, dict):
                    return 0
                return sum(
                    _as_nonneg_int(entry.get(k)) or 0
                    for k in (
                        "inputTokens",
                        "outputTokens",
                        "cacheReadInputTokens",
                        "cacheCreationInputTokens",
                    )
                )

            model = max(models, key=lambda m: _m_total(model_usage[m]))
            notes.append(
                f"modelUsage 包含多个模型 ({', '.join(models)})，已按 modelUsage 汇总；"
                "注意 SPEC.md 要求单次挑战固定单一实际模型。"
            )
    if model is None:
        if isinstance(res.get("model"), str):
            model = res["model"]
        else:
            for r in reversed(records):
                msg = r.get("message")
                if isinstance(msg, dict) and isinstance(msg.get("model"), str):
                    model = msg["model"]
                    break

    # Detect 1h writes from result.usage (and any modelUsage sub-entry)
    has_1h = False
    cw_from_usage: int | None = None
    if usage is not None:
        cw_from_usage, has_1h = _extract_anthropic_cache_write(usage, notes)

    if model_usage and len(model_usage) > 1:
        inp_sum = cr_sum = cw_sum = out_sum = 0
        inp_ok = cr_ok = cw_ok = out_ok = True
        for m_name, entry in model_usage.items():
            if not isinstance(entry, dict):
                inp_ok = cr_ok = cw_ok = out_ok = False
                continue
            v_in = _as_nonneg_int(entry.get("inputTokens"))
            v_cr = _as_nonneg_int(entry.get("cacheReadInputTokens"))
            v_cw = _as_nonneg_int(entry.get("cacheCreationInputTokens"))
            v_out = _as_nonneg_int(entry.get("outputTokens"))
            if v_in is None:
                inp_ok = False
            else:
                inp_sum += v_in
            if v_cr is None:
                cr_ok = False
            else:
                cr_sum += v_cr
            if v_cw is None:
                cw_ok = False
            else:
                cw_sum += v_cw
            if v_out is None:
                out_ok = False
            else:
                out_sum += v_out
            if _as_nonneg_int(entry.get("cacheCreation1hInputTokens")) not in (None, 0):
                has_1h = True
                notes.append(f"模型 {m_name} 检测到 1h 缓存写，cache_write 已置为 null。")

        inp = inp_sum if inp_ok else None
        cr = cr_sum if cr_ok else None
        cw = None if (has_1h or not cw_ok) else cw_sum
        if cw is not None and cw > 0 and (usage is None or not isinstance(usage.get("cache_creation"), dict)):
            notes.append("多模型汇总未含 5m/1h 细分字段，请确认无 Anthropic 1h 缓存写。")
        out = out_sum if out_ok else None
        return _result("claude-code", model, inp, cr, cw, out, notes)

    if usage is not None:
        inp = _as_nonneg_int(usage.get("input_tokens"))
        cr = _as_nonneg_int(usage.get("cache_read_input_tokens"))
        cw = None if has_1h else cw_from_usage
        out = _as_nonneg_int(usage.get("output_tokens"))
        if inp is None:
            notes.append("result.usage 缺少 input_tokens，input 记 null。")
        if cr is None:
            notes.append("result.usage 缺少 cache_read_input_tokens，cache_read 记 null。")
        if cw is None and not has_1h:
            notes.append("result.usage 缺少 cache_creation_input_tokens，cache_write 记 null。")
        if out is None:
            notes.append("result.usage 缺少 output_tokens，output 记 null。")
        return _result("claude-code", model, inp, cr, cw, out, notes)

    if model_usage and len(model_usage) == 1:
        entry = next(iter(model_usage.values()))
        if isinstance(entry, dict):
            inp = _as_nonneg_int(entry.get("inputTokens"))
            cr = _as_nonneg_int(entry.get("cacheReadInputTokens"))
            cw = _as_nonneg_int(entry.get("cacheCreationInputTokens"))
            out = _as_nonneg_int(entry.get("outputTokens"))
            if cw is not None and cw > 0:
                notes.append("仅从 modelUsage 提取缓存写，未见 5m/1h 细分字段，请确认无 1h 缓存写。")
            return _result("claude-code", model, inp, cr, cw, out, notes)

    notes.append("result 事件缺少 usage 与 modelUsage 字段。")
    return _result("claude-code", model, None, None, None, None, notes)


def _parse_codex(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []
    model = model_hint
    for r in records:
        if isinstance(r.get("model"), str) and r["model"]:
            model = r["model"]

    raw_turns = [r for r in records if r.get("type") == "turn.completed"]
    if not raw_turns:
        raise ValueError("未找到 Codex CLI type='turn.completed' 事件")

    # Dedupe if turn_id is ever repeated
    turns: list[dict[str, Any]] = []
    seen_ids: dict[str, int] = {}
    for ev in raw_turns:
        tid = ev.get("turn_id") or ev.get("id")
        if isinstance(tid, str) and tid:
            if tid in seen_ids:
                turns[seen_ids[tid]] = ev
            else:
                seen_ids[tid] = len(turns)
                turns.append(ev)
        else:
            turns.append(ev)

    inp_sum = cr_sum = cw_sum = out_sum = 0
    inp_ok = cr_ok = out_ok = True
    cw_present_count = 0
    cw_missing = False
    reasoning_sum = 0

    for ev in turns:
        u = ev.get("usage")
        if not isinstance(u, dict):
            inp_ok = cr_ok = out_ok = False
            notes.append("存在缺少 usage 对象的 turn.completed 事件。")
            continue
        v_in = _as_nonneg_int(u.get("input_tokens"))
        v_cr = _as_nonneg_int(u.get("cached_input_tokens"))
        v_out = _as_nonneg_int(u.get("output_tokens"))
        v_reas = _as_nonneg_int(u.get("reasoning_output_tokens"))
        if v_reas is not None:
            reasoning_sum += v_reas

        has_cw = "cache_write_input_tokens" in u
        v_cw = _as_nonneg_int(u.get("cache_write_input_tokens")) if has_cw else None
        if has_cw:
            cw_present_count += 1
            if v_cw is None:
                cw_missing = True
            else:
                cw_sum += v_cw

        if v_cr is None:
            cr_ok = False
        else:
            cr_sum += v_cr

        if v_out is None:
            out_ok = False
        else:
            out_sum += v_out

        if v_in is None or v_cr is None or (has_cw and v_cw is None):
            inp_ok = False
        else:
            net = v_in - v_cr - (v_cw or 0)
            if net < 0:
                inp_ok = False
                notes.append(
                    f"单轮 input_tokens ({v_in}) 小于 cached_input_tokens ({v_cr}) + cache_write ({v_cw or 0})，input 置为 null。"
                )
            else:
                inp_sum += net

    if not cr_ok:
        notes.append("部分或全部 turn.completed 缺少 cached_input_tokens，无法安全拆分 input 与 cache_read。")
    if not out_ok:
        notes.append("部分或全部 turn.completed 缺少 output_tokens，output 记 null。")

    if cw_missing or (0 < cw_present_count < len(turns)):
        cw: int | None = None
        if 0 < cw_present_count < len(turns):
            inp_ok = False
        notes.append("部分或全部 turn.completed 的 cache_write_input_tokens 缺失或非法，cache_write 记 null。")
    elif cw_present_count == len(turns):
        cw = cw_sum
        if cw_sum > 0:
            notes.append("检测到 cache_write_input_tokens > 0，请确认为 5 分钟缓存写，否则改填 null。")
    else:
        cw = 0

    if reasoning_sum > 0:
        notes.append(
            f"output_tokens 已包含 reasoning_output_tokens ({reasoning_sum})，未重复相加。"
        )
    if len(turns) > 1:
        notes.append(f"已累加 {len(turns)} 条 turn.completed 事件。")

    return _result(
        "codex-cli",
        model,
        inp_sum if inp_ok else None,
        cr_sum if cr_ok else None,
        cw,
        out_sum if out_ok else None,
        notes,
    )


def _parse_gemini(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []

    # Primary: -o json single object with stats.models
    target: dict[str, Any] | None = None
    if isinstance(top, dict) and isinstance(top.get("stats"), dict):
        target = top
    else:
        for r in reversed(records):
            if isinstance(r.get("stats"), dict) and isinstance(r["stats"].get("models"), dict):
                target = r
                break

    if target is not None and isinstance(target["stats"].get("models"), dict):
        models_dict = target["stats"]["models"]
        if not models_dict:
            notes.append("stats.models 为空，无法提取 Token 用量。")
            return _result("gemini-cli", model_hint, None, None, 0, None, notes)

        model_names = list(models_dict.keys())
        if len(model_names) == 1:
            model = model_names[0]
        else:
            model = max(
                model_names,
                key=lambda m: _as_nonneg_int(
                    ((models_dict.get(m) or {}).get("tokens") or {}).get("total")
                )
                or 0,
            )
            notes.append(
                f"stats.models 包含多个模型 ({', '.join(model_names)})，已合并统计；"
                "注意 SPEC.md 要求单次挑战固定单一模型，切勿使用 auto 路由。"
            )

        inp_sum = cr_sum = out_sum = tool_sum = 0
        inp_ok = cr_ok = out_ok = True
        for m_name, m_obj in models_dict.items():
            tokens = m_obj.get("tokens") if isinstance(m_obj, dict) else None
            if not isinstance(tokens, dict):
                inp_ok = cr_ok = out_ok = False
                notes.append(f"模型 {m_name} 缺少 tokens 对象。")
                continue
            v_cr = _as_nonneg_int(tokens.get("cached"))
            v_inp = _as_nonneg_int(tokens.get("input"))
            if v_inp is None:
                v_prompt = _as_nonneg_int(tokens.get("prompt"))
                if v_prompt is not None and v_cr is not None:
                    diff = v_prompt - v_cr
                    if diff >= 0:
                        v_inp = diff
                    else:
                        notes.append(f"模型 {m_name} prompt ({v_prompt}) 小于 cached ({v_cr})，input 置为 null。")
            v_tool = _as_nonneg_int(tokens.get("tool"))
            if v_tool is not None and v_tool > 0:
                tool_sum += v_tool
                if v_inp is not None:
                    v_inp += v_tool

            v_cand = _as_nonneg_int(tokens.get("candidates"))
            v_thoughts = _as_nonneg_int(tokens.get("thoughts"))

            if v_inp is None:
                inp_ok = False
            else:
                inp_sum += v_inp
            if v_cr is None:
                cr_ok = False
            else:
                cr_sum += v_cr
            if v_cand is None or v_thoughts is None:
                out_ok = False
                notes.append(f"模型 {m_name} 缺少 candidates 或 thoughts 字段，output 置为 null。")
            else:
                out_sum += v_cand + v_thoughts

        if tool_sum > 0:
            notes.append(f"已将 tokens.tool ({tool_sum}) 计入 input。")
        notes.append("output 已合并 candidates + thoughts；Gemini 隐式缓存无独立写费，cache_write 记 0。")
        return _result(
            "gemini-cli",
            model,
            inp_sum if inp_ok else None,
            cr_sum if cr_ok else None,
            0,
            out_sum if out_ok else None,
            notes,
        )

    # Detect -o stream-json result event (missing thoughts!)
    stream_results = [
        r for r in records if r.get("type") == "result" and isinstance(r.get("stats"), dict)
    ]
    if stream_results:
        st = stream_results[-1]["stats"]
        cr = _as_nonneg_int(st.get("cached"))
        inp = _as_nonneg_int(st.get("input"))
        if inp is None:
            in_all = _as_nonneg_int(st.get("input_tokens"))
            if in_all is not None and cr is not None and in_all >= cr:
                inp = in_all - cr
        notes.append(
            "检测到 gemini -o stream-json 输出：result.stats 丢弃了 thoughts 思考 token，"
            "无法还原含推理的 output，已将 output 置为 null；请改用 gemini -o json 重新导出。"
        )
        return _result("gemini-cli", model_hint, inp, cr, 0, None, notes)

    raise ValueError("未找到 Gemini CLI stats.models（-o json）或 result.stats（-o stream-json）结构")


def _parse_agy(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []
    target: dict[str, Any] | None = None
    usage: dict[str, Any] | None = None

    # Prefer final stream-json event == "result"
    stream_results = [r for r in records if r.get("event") == "result"]
    if stream_results:
        target = stream_results[-1]
        inner = target.get("result")
        if isinstance(inner, dict) and isinstance(inner.get("usage"), dict):
            usage = inner["usage"]
            target = inner
        elif isinstance(target.get("usage"), dict):
            usage = target["usage"]
    elif isinstance(top, dict) and isinstance(top.get("usage"), dict):
        target = top
        usage = top["usage"]
    else:
        for r in reversed(records):
            if isinstance(r.get("usage"), dict) and (
                "input_tokens" in r["usage"] or "cache_read_tokens" in r["usage"]
            ):
                target = r
                usage = r["usage"]
                break

    if target is None or usage is None:
        raise ValueError("未找到 AGY CLI usage 对象（--output-format json 或 stream-json 末条 result）")

    model = target.get("model") if isinstance(target.get("model"), str) else model_hint
    status = target.get("status")
    if isinstance(status, str) and status.upper() != "SUCCESS":
        notes.append(f"AGY 会话状态为 {status}，请核对成品完整性。")

    v_in = _as_nonneg_int(usage.get("input_tokens"))
    v_cr = _as_nonneg_int(usage.get("cache_read_tokens"))
    v_out = _as_nonneg_int(usage.get("output_tokens"))
    v_think = _as_nonneg_int(usage.get("thinking_tokens"))

    has_cw = "cache_write_tokens" in usage or "cache_creation_input_tokens" in usage
    cw_raw: int | None = None
    cw: int | None = None
    if has_cw:
        if "cache_creation" in usage or "cache_creation_1h_input_tokens" in usage:
            cw, _ = _extract_anthropic_cache_write(usage, notes)
            cw_raw = _as_nonneg_int(
                usage.get("cache_write_tokens", usage.get("cache_creation_input_tokens"))
            )
        else:
            cw_raw = _as_nonneg_int(
                usage.get("cache_write_tokens", usage.get("cache_creation_input_tokens"))
            )
            cw = cw_raw
            if cw is not None and cw > 0:
                notes.append("检测到 cache_write 字段 > 0，请确认为 5 分钟缓存写，否则改填 null。")
    else:
        if _is_no_cache_write_model(model):
            cw = 0
        elif _is_anthropic_model(model):
            cw = None
            notes.append("AGY 输出未披露 Anthropic 缓存写，cache_write 已置为 null。")
        else:
            cw = None
            notes.append(
                "AGY 输出未包含 model 与 cache_write 字段；若所测为 Gemini 等无独立写费模型，"
                "可追加 --model <模型ID> 令 cache_write 置 0；若为 Anthropic 模型须保持 null。"
            )

    inp: int | None
    if v_in is None or v_cr is None:
        inp = None
        notes.append("usage 缺少 input_tokens 或 cache_read_tokens，无法扣减缓存读，input 记 null。")
    else:
        sub_cw = cw_raw if (has_cw and cw_raw is not None) else 0
        net = v_in - v_cr - sub_cw
        if net < 0:
            inp = None
            notes.append(
                f"input_tokens ({v_in}) 小于 cache_read_tokens ({v_cr}) + cache_write ({sub_cw})，input 置为 null。"
            )
        else:
            inp = net

    if v_think is not None and v_think > 0:
        notes.append(f"output_tokens 已包含 thinking_tokens ({v_think})，未重复相加。")

    return _result("agy-cli", model, inp, v_cr, cw, v_out, notes)


def _parse_opencode(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []
    parts: list[dict[str, Any]] = []
    seen_part_ids: dict[str, int] = {}
    detected_models: list[str] = []

    def _add_model(m: Any) -> None:
        if isinstance(m, str) and m and m not in detected_models:
            detected_models.append(m)

    def _collect_part(part: dict[str, Any]) -> None:
        pid = part.get("id")
        if isinstance(pid, str) and pid:
            if pid in seen_part_ids:
                parts[seen_part_ids[pid]] = part
            else:
                seen_part_ids[pid] = len(parts)
                parts.append(part)
        else:
            parts.append(part)

    # Format A: opencode export <sessionID> JSON (messages[].parts[])
    if isinstance(top, dict) and isinstance(top.get("messages"), list):
        for msg in top["messages"]:
            if not isinstance(msg, dict):
                continue
            info = msg.get("info")
            if isinstance(info, dict):
                _add_model(info.get("modelID"))
                if isinstance(info.get("model"), dict):
                    _add_model(info["model"].get("modelID"))
            msg_parts = msg.get("parts")
            if isinstance(msg_parts, list):
                for p in msg_parts:
                    if isinstance(p, dict) and p.get("type") in ("step-finish", "step_finish"):
                        _collect_part(p)
    else:
        # Format B: opencode run --format json JSONL (type == "step_finish")
        for r in records:
            if isinstance(r.get("model"), str):
                _add_model(r["model"])
            if r.get("type") in ("step_finish", "step-finish"):
                p = r.get("part")
                if isinstance(p, dict):
                    _add_model(p.get("modelID"))
                    _collect_part(p)
            elif isinstance(r.get("messages"), list):
                for msg in r["messages"]:
                    if isinstance(msg, dict) and isinstance(msg.get("parts"), list):
                        for p in msg["parts"]:
                            if isinstance(p, dict) and p.get("type") in ("step-finish", "step_finish"):
                                _collect_part(p)

    if not parts:
        raise ValueError(
            "未找到 OpenCode step_finish / step-finish 事件（请使用 opencode run --format json 或 opencode export）"
        )

    model = detected_models[-1] if detected_models else model_hint
    if len(detected_models) > 1:
        notes.append(f"会话中检测到多个模型 ({', '.join(detected_models)})，注意单次挑战须固定单一模型。")

    inp_sum = cr_sum = cw_sum = out_sum = reasoning_sum = 0
    inp_ok = cr_ok = cw_ok = out_ok = True

    for p in parts:
        t = p.get("tokens")
        if not isinstance(t, dict):
            inp_ok = cr_ok = cw_ok = out_ok = False
            notes.append("存在缺少 tokens 的 step_finish 记录。")
            continue
        v_in = _as_nonneg_int(t.get("input"))
        v_out = _as_nonneg_int(t.get("output"))
        v_reas = _as_nonneg_int(t.get("reasoning"))
        cache = t.get("cache") if isinstance(t.get("cache"), dict) else {}
        v_cr = _as_nonneg_int(cache.get("read"))
        v_cw = _as_nonneg_int(cache.get("write"))

        if v_in is None:
            inp_ok = False
        else:
            inp_sum += v_in
        if v_cr is None:
            cr_ok = False
        else:
            cr_sum += v_cr
        if v_cw is None:
            cw_ok = False
        else:
            cw_sum += v_cw
        if v_out is None or v_reas is None:
            out_ok = False
            notes.append("存在缺少 output 或 reasoning 的 step_finish 记录，output 置为 null。")
        else:
            out_sum += v_out + v_reas
            reasoning_sum += v_reas

    if cw_ok and cw_sum > 0:
        notes.append(
            "OpenCode part.tokens.cache.write 不区分 Anthropic 5m 与 1h TTL；"
            "若底层触发了 1h 缓存写，请手动将 cache_write 改为 null。"
        )
    if reasoning_sum > 0:
        notes.append(f"已将 reasoning ({reasoning_sum}) 并入 output。")
    notes.append(f"已按 part.id 去重并累加 {len(parts)} 步 step_finish 用量（input 已排除缓存，未重复扣减）。")

    return _result(
        "opencode",
        model,
        inp_sum if inp_ok else None,
        cr_sum if cr_ok else None,
        cw_sum if cw_ok else None,
        out_sum if out_ok else None,
        notes,
    )


def _parse_devin(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []
    if not isinstance(top, dict) or (
        "final_metrics" not in top and "steps" not in top
    ):
        raise ValueError("未找到 Devin CLI ATIF 导出结构（缺少 final_metrics 与 steps）")

    agent = top.get("agent") if isinstance(top.get("agent"), dict) else {}
    steps = top.get("steps") if isinstance(top.get("steps"), list) else []
    fm = top.get("final_metrics") if isinstance(top.get("final_metrics"), dict) else {}

    model: str | None = agent.get("model_name") if isinstance(agent.get("model_name"), str) else None
    step_models: list[str] = []
    for st in steps:
        if isinstance(st, dict) and isinstance(st.get("model_name"), str) and st["model_name"]:
            if st["model_name"] not in step_models:
                step_models.append(st["model_name"])
    if model is None and step_models:
        model = step_models[-1]
    if model is None:
        model = model_hint
    if len(step_models) > 1:
        notes.append(f"steps 中出现多个模型 ({', '.join(step_models)})，注意单次挑战须固定单一模型。")

    # Extract totals from final_metrics first, fallback per-field to steps[].metrics
    metric_steps = [
        st["metrics"]
        for st in steps
        if isinstance(st, dict) and isinstance(st.get("metrics"), dict)
    ]

    def _sum_step_field(key: str) -> int | None:
        if not metric_steps:
            return None
        total = 0
        for m in metric_steps:
            v = _as_nonneg_int(m.get(key))
            if v is None:
                return None
            total += v
        return total

    total_prompt = _as_nonneg_int(fm.get("total_prompt_tokens"))
    if total_prompt is None:
        total_prompt = _sum_step_field("prompt_tokens")

    total_completion = _as_nonneg_int(fm.get("total_completion_tokens"))
    if total_completion is None:
        total_completion = _sum_step_field("completion_tokens")

    total_cached = _as_nonneg_int(fm.get("total_cached_tokens"))
    if total_cached is None:
        total_cached = _sum_step_field("cached_tokens")

    # Detect 1h cache writes and extract cache_creation_input_tokens without double counting
    has_1h = False

    def _check_extra_1h(extra: Any) -> bool:
        if not isinstance(extra, dict):
            return False
        if _as_nonneg_int(extra.get("cache_creation_1h_tokens")) not in (None, 0):
            return True
        if _as_nonneg_int(extra.get("ephemeral_1h_input_tokens")) not in (None, 0):
            return True
        cc = extra.get("cache_creation")
        if isinstance(cc, dict) and _as_nonneg_int(cc.get("ephemeral_1h_input_tokens")) not in (None, 0):
            return True
        return False

    fm_extra = fm.get("extra") if isinstance(fm.get("extra"), dict) else {}
    if _check_extra_1h(fm_extra):
        has_1h = True
    for m in metric_steps:
        if _check_extra_1h(m.get("extra")):
            has_1h = True

    raw_cw: int | None = None
    if "cache_creation_input_tokens" in fm_extra:
        raw_cw = _as_nonneg_int(fm_extra.get("cache_creation_input_tokens"))
    else:
        step_cws = [
            _as_nonneg_int(m["extra"].get("cache_creation_input_tokens"))
            for m in metric_steps
            if isinstance(m.get("extra"), dict) and "cache_creation_input_tokens" in m["extra"]
        ]
        if step_cws:
            if any(v is None for v in step_cws):
                raw_cw = None
            else:
                raw_cw = sum(v for v in step_cws if v is not None)
                if len(step_cws) < len(metric_steps):
                    notes.append(
                        f"仅 {len(step_cws)}/{len(metric_steps)} 个含 metrics 的 step 记录了 cache_creation_input_tokens，请核实其余步骤确为 0。"
                    )

    if has_1h:
        cache_write: int | None = None
        notes.append("ATIF 导出检测到 Anthropic 1h 缓存写，cache_write 已置为 null。")
    elif raw_cw is not None:
        cache_write = raw_cw
        if raw_cw > 0:
            notes.append("ATIF cache_creation_input_tokens 未区分 5m/1h TTL，请确认仅使用了 5 分钟缓存写。")
    elif _is_no_cache_write_model(model):
        cache_write = 0
    else:
        cache_write = None
        notes.append("ATIF 导出未包含 cache_creation_input_tokens，对 Anthropic 或未知模型 cache_write 记 null。")

    inp: int | None
    if total_prompt is None or total_cached is None:
        inp = None
        notes.append("ATIF 缺少 total_prompt_tokens 或 total_cached_tokens，无法扣减缓存读，input 记 null。")
    else:
        sub_cw = raw_cw if raw_cw is not None else 0
        net = total_prompt - total_cached - sub_cw
        if net < 0:
            inp = None
            notes.append(
                f"total_prompt_tokens ({total_prompt}) 小于 total_cached_tokens ({total_cached}) + cache_write ({sub_cw})，input 置为 null。"
            )
        else:
            inp = net
            if _is_anthropic_model(model) and raw_cw is None:
                notes.append("Anthropic 模型缺少 cache_creation_input_tokens，input 可能包含未拆分的缓存写。")

    return _result("devin-cli", model, inp, total_cached, cache_write, total_completion, notes)


def _parse_qwen(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []
    results = [r for r in records if r.get("type") == "result"]
    if not results:
        raise ValueError("未找到 Qwen Code type='result' 事件")
    res = results[-1]

    sys_model: str | None = None
    for r in records:
        if r.get("type") == "system" and isinstance(r.get("model"), str):
            sys_model = r["model"]

    res_usage = res.get("usage") if isinstance(res.get("usage"), dict) else None
    has_1h = False
    if res_usage is not None:
        _, has_1h = _extract_anthropic_cache_write(res_usage, notes)

    stats = res.get("stats") if isinstance(res.get("stats"), dict) else None
    models_dict = stats.get("models") if isinstance(stats, dict) and isinstance(stats.get("models"), dict) else None

    if models_dict:
        model_names = list(models_dict.keys())
        if len(model_names) == 1:
            model = model_names[0]
        else:
            model = max(
                model_names,
                key=lambda m: _as_nonneg_int(
                    ((models_dict.get(m) or {}).get("tokens") or {}).get("total")
                )
                or 0,
            )
            notes.append(
                f"stats.models 包含多个模型 ({', '.join(model_names)})，已合并统计；"
                "注意 SPEC.md 要求单次挑战固定单一模型（建议加 --advisor off）。"
            )

        prompt_sum = cached_sum = cand_sum = thoughts_sum = 0
        prompt_ok = cached_ok = out_ok = True
        for m_name, m_obj in models_dict.items():
            t = m_obj.get("tokens") if isinstance(m_obj, dict) else None
            if not isinstance(t, dict):
                prompt_ok = cached_ok = out_ok = False
                notes.append(f"模型 {m_name} 缺少 tokens 对象。")
                continue
            v_p = _as_nonneg_int(t.get("prompt"))
            v_c = _as_nonneg_int(t.get("cached"))
            v_cand = _as_nonneg_int(t.get("candidates"))
            v_th = _as_nonneg_int(t.get("thoughts"))
            if v_p is None:
                prompt_ok = False
            else:
                prompt_sum += v_p
            if v_c is None:
                cached_ok = False
            else:
                cached_sum += v_c
            if v_cand is None or v_th is None:
                out_ok = False
                notes.append(f"模型 {m_name} 缺少 candidates 或 thoughts 字段，output 置为 null。")
            else:
                cand_sum += v_cand
                thoughts_sum += v_th

        any_anthropic = any(_is_anthropic_model(m) for m in model_names)
        if any_anthropic:
            notes.append(
                "检测到 Anthropic 模型：Qwen Code stats.models 未拆分 cache_creation_input_tokens（折叠在 prompt 中），"
                "input 与 cache_write 已置为 null。"
            )
            return _result(
                "qwen-code",
                model,
                None,
                cached_sum if cached_ok else None,
                None,
                (cand_sum + thoughts_sum) if out_ok else None,
                notes,
            )

        inp: int | None
        if not prompt_ok or not cached_ok:
            inp = None
            notes.append("stats.models 缺少 prompt 或 cached 字段，无法安全扣除缓存读，input 记 null。")
        elif prompt_sum < cached_sum:
            inp = None
            notes.append(f"prompt ({prompt_sum}) 小于 cached ({cached_sum})，input 置为 null。")
        else:
            inp = prompt_sum - cached_sum

        cw: int | None = None if has_1h else 0
        notes.append("已优先读取 result.stats.models 并将 thoughts 并入 output。")
        return _result(
            "qwen-code",
            model,
            inp,
            cached_sum if cached_ok else None,
            cw,
            (cand_sum + thoughts_sum) if out_ok else None,
            notes,
        )

    # Fallback: result.usage only (e.g., stream-json without stats)
    if res_usage is not None:
        model = sys_model or model_hint
        v_in = _as_nonneg_int(res_usage.get("input_tokens"))
        v_cr = _as_nonneg_int(res_usage.get("cache_read_input_tokens"))
        v_out = _as_nonneg_int(res_usage.get("output_tokens"))
        inp = None
        if v_in is not None and v_cr is not None and v_in >= v_cr:
            inp = v_in - v_cr
        elif v_in is not None and v_cr is None:
            notes.append("result.usage 缺少 cache_read_input_tokens，无法从 input_tokens 扣减缓存读，input 记 null。")
        elif v_in is not None and v_cr is not None:
            notes.append(f"input_tokens ({v_in}) 小于 cache_read_input_tokens ({v_cr})，input 置为 null。")

        if has_1h:
            cw = None
        elif "cache_creation_input_tokens" in res_usage:
            cw, _ = _extract_anthropic_cache_write(res_usage, notes)
        elif _is_no_cache_write_model(model):
            cw = 0
        else:
            cw = None

        notes.append(
            "警告：日志不含 result.stats.models（疑似 stream-json 输出），回退读取 result.usage；"
            "Qwen Code 的 result.usage.output_tokens 在思考模型上会漏算 thoughts，请改用 --output-format json。"
        )
        return _result("qwen-code", model, inp, v_cr, cw, v_out, notes)

    raise ValueError("Qwen Code result 事件缺少 stats.models 与 usage 字段")


def _parse_droid(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []
    model = model_hint
    for r in records:
        if isinstance(r.get("model"), str) and r["model"]:
            model = r["model"]

    candidates = [r for r in records if r.get("type") in ("completion", "result")]
    target: dict[str, Any] | None = None
    if candidates:
        target = candidates[-1]
    elif isinstance(top, dict) and isinstance(top.get("usage"), dict):
        target = top

    if target is None or not isinstance(target.get("usage"), dict):
        raise ValueError("未找到 Factory Droid usage 对象（droid exec -o json 或 -o stream-json 末条 completion/result）")

    u = target["usage"]
    inp = _as_nonneg_int(u.get("input_tokens"))
    cr = _as_nonneg_int(u.get("cache_read_input_tokens"))
    cw, has_1h = _extract_anthropic_cache_write(u, notes)
    out = _as_nonneg_int(u.get("output_tokens"))

    if cw is None and not has_1h:
        notes.append("usage 缺少 cache_creation_input_tokens，cache_write 记 null。")
    if inp is None:
        notes.append("usage 缺少 input_tokens，input 记 null。")
    if cr is None:
        notes.append("usage 缺少 cache_read_input_tokens，cache_read 记 null。")
    if out is None:
        notes.append("usage 缺少 output_tokens，output 记 null。")

    return _result("factory-droid", model, inp, cr, cw, out, notes)


def _parse_amp(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []
    detected_models: list[str] = []

    def _add_model(m: Any) -> None:
        if isinstance(m, str) and m and m not in detected_models:
            detected_models.append(m)

    for r in records:
        if r.get("type") == "system":
            _add_model(r.get("model"))
        elif r.get("type") == "assistant" and isinstance(r.get("message"), dict):
            _add_model(r["message"].get("model"))
        elif r.get("type") == "result":
            _add_model(r.get("model"))

    model = detected_models[-1] if detected_models else model_hint
    if len(detected_models) > 1:
        notes.append(f"会话中检测到多个模型 ({', '.join(detected_models)})，注意单次挑战须固定单一模型。")

    # Rule 1: if final type == "result" carries usage dict, use ONLY result.usage
    results = [r for r in records if r.get("type") == "result"]
    if results and isinstance(results[-1].get("usage"), dict) and results[-1]["usage"]:
        u = results[-1]["usage"]
        inp = _as_nonneg_int(u.get("input_tokens"))
        cr = _as_nonneg_int(u.get("cache_read_input_tokens"))
        cw, has_1h = _extract_anthropic_cache_write(u, notes)
        out = _as_nonneg_int(u.get("output_tokens"))
        if cw is None and not has_1h:
            notes.append("result.usage 缺少 cache_creation_input_tokens，cache_write 记 null。")
        return _result("amp-cli", model, inp, cr, cw, out, notes)

    # Rule 2: sum message.usage across type == "assistant" events (deduping by message.id)
    assistants: list[dict[str, Any]] = []
    seen_ids: dict[str, int] = {}
    for r in records:
        if r.get("type") != "assistant":
            continue
        msg = r.get("message")
        if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
            continue
        mid = msg.get("id")
        if isinstance(mid, str) and mid:
            if mid in seen_ids:
                assistants[seen_ids[mid]] = msg["usage"]
            else:
                seen_ids[mid] = len(assistants)
                assistants.append(msg["usage"])
        else:
            assistants.append(msg["usage"])

    if not assistants:
        raise ValueError("未找到 Amp CLI result.usage 或 assistant.message.usage 事件")

    inp_sum = cr_sum = cw_sum = out_sum = 0
    inp_ok = cr_ok = cw_ok = out_ok = True
    has_1h = False
    for u in assistants:
        v_in = _as_nonneg_int(u.get("input_tokens"))
        v_cr = _as_nonneg_int(u.get("cache_read_input_tokens"))
        v_cw, turn_1h = _extract_anthropic_cache_write(u, notes)
        v_out = _as_nonneg_int(u.get("output_tokens"))
        if turn_1h:
            has_1h = True
        if v_in is None:
            inp_ok = False
        else:
            inp_sum += v_in
        if v_cr is None:
            cr_ok = False
        else:
            cr_sum += v_cr
        if v_cw is None:
            cw_ok = False
        else:
            cw_sum += v_cw
        if v_out is None:
            out_ok = False
        else:
            out_sum += v_out

    if len(assistants) > 1:
        notes.append(f"result 未携带 usage，已按 assistant 消息去重累加 {len(assistants)} 轮用量。")

    return _result(
        "amp-cli",
        model,
        inp_sum if inp_ok else None,
        cr_sum if cr_ok else None,
        None if (has_1h or not cw_ok) else cw_sum,
        out_sum if out_ok else None,
        notes,
    )


def _parse_copilot(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []

    # Prefer LAST type == "session.shutdown" with non-empty data.modelMetrics
    shutdowns = [
        r
        for r in records
        if r.get("type") == "session.shutdown"
        and isinstance(r.get("data"), dict)
        and isinstance(r["data"].get("modelMetrics"), dict)
        and r["data"]["modelMetrics"]
    ]

    entries: list[tuple[str | None, dict[str, Any]]] = []
    if shutdowns:
        data = shutdowns[-1]["data"]
        metrics = data["modelMetrics"]
        for m_name, m_obj in metrics.items():
            if isinstance(m_obj, dict) and isinstance(m_obj.get("usage"), dict):
                entries.append((m_name, m_obj["usage"]))
        if len(metrics) > 1:
            notes.append(
                f"session.shutdown.data.modelMetrics 包含多个模型 ({', '.join(metrics.keys())})，"
                "注意 SPEC.md 要求单次挑战固定单一模型。"
            )
    else:
        # Fallback: type == "assistant.usage" events, deduped by apiCallId
        seen_calls: dict[str, int] = {}
        for r in records:
            if r.get("type") != "assistant.usage":
                continue
            d = r.get("data")
            if not isinstance(d, dict):
                continue
            m_name = d.get("model") if isinstance(d.get("model"), str) else None
            call_id = d.get("apiCallId")
            if isinstance(call_id, str) and call_id:
                if call_id in seen_calls:
                    entries[seen_calls[call_id]] = (m_name, d)
                else:
                    seen_calls[call_id] = len(entries)
                    entries.append((m_name, d))
            else:
                entries.append((m_name, d))
        if entries:
            notes.append(f"未见 session.shutdown，已回退累加 {len(entries)} 条 assistant.usage 事件。")

    if not entries:
        raise ValueError("未找到 Copilot CLI session.shutdown 或 assistant.usage 事件")

    models_seen: list[str] = []
    for m_name, _ in entries:
        if m_name and m_name not in models_seen:
            models_seen.append(m_name)
    model = models_seen[-1] if models_seen else model_hint
    if not shutdowns and len(models_seen) > 1:
        notes.append(f"assistant.usage 包含多个模型 ({', '.join(models_seen)})，注意单次挑战须固定单一模型。")

    in_raw_sum = cr_sum = cw_sum = out_sum = reasoning_sum = 0
    in_raw_ok = cr_ok = cw_ok = out_ok = True
    has_1h = False

    for _, u in entries:
        v_in = _as_nonneg_int(u.get("inputTokens"))
        v_cr = _as_nonneg_int(u.get("cacheReadTokens"))
        v_cw = _as_nonneg_int(u.get("cacheWriteTokens"))
        v_out = _as_nonneg_int(u.get("outputTokens"))
        v_reas = _as_nonneg_int(u.get("reasoningTokens"))
        if v_reas is not None:
            reasoning_sum += v_reas
        if _as_nonneg_int(u.get("cacheWrite1hTokens")) not in (None, 0):
            has_1h = True
            notes.append("检测到 1h 缓存写，cache_write 已置为 null。")

        if v_in is None:
            in_raw_ok = False
        else:
            in_raw_sum += v_in
        if v_cr is None:
            cr_ok = False
        else:
            cr_sum += v_cr
        if v_cw is None:
            cw_ok = False
        else:
            cw_sum += v_cw
        if v_out is None:
            out_ok = False
        else:
            out_sum += v_out

    if not cr_ok:
        notes.append("存在缺失 cacheReadTokens 的记录（未上报缓存读），cache_read 与 input 均记 null。")
    if not cw_ok:
        notes.append("存在缺失 cacheWriteTokens 的记录，cache_write 记 null。")
    elif not has_1h and cw_sum > 0:
        notes.append("检测到 cacheWriteTokens > 0，请确认为 5 分钟缓存写，否则手动改填 null。")

    inp: int | None
    if not in_raw_ok or not cr_ok:
        inp = None
    elif not cw_ok:
        if _is_no_cache_write_model(model):
            net = in_raw_sum - cr_sum
            inp = net if net >= 0 else None
            if inp is None:
                notes.append(f"inputTokens ({in_raw_sum}) 小于 cacheReadTokens ({cr_sum})，input 置为 null。")
        else:
            inp = None
            notes.append("inputTokens 包含 cacheWriteTokens 但后者缺失，无法准确拆分 input，已置为 null。")
    else:
        net = in_raw_sum - cr_sum - cw_sum
        if net < 0:
            inp = None
            notes.append(
                f"inputTokens ({in_raw_sum}) 小于 cacheReadTokens ({cr_sum}) + cacheWriteTokens ({cw_sum})，input 置为 null。"
            )
        else:
            inp = net

    if reasoning_sum > 0:
        notes.append(f"outputTokens 已包含 reasoningTokens ({reasoning_sum})，未重复相加。")

    return _result(
        "copilot-cli",
        model,
        inp,
        cr_sum if cr_ok else None,
        None if (has_1h or not cw_ok) else cw_sum,
        out_sum if out_ok else None,
        notes,
    )


def _parse_goose(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []
    src: dict[str, Any] | None = None
    model = model_hint

    # Format A: --output-format json (top-level metadata)
    if isinstance(top, dict) and isinstance(top.get("metadata"), dict):
        src = top["metadata"]
        if isinstance(src.get("model"), str):
            model = src["model"]
    else:
        # Format B: --output-format stream-json (final type == "complete")
        completes = [r for r in records if r.get("type") == "complete"]
        if completes:
            src = completes[-1]
            if isinstance(src.get("model"), str):
                model = src["model"]

    if src is None or ("input_tokens" not in src and "output_tokens" not in src):
        raise ValueError("未找到 Goose CLI metadata（--output-format json）或 complete 事件（--output-format stream-json）")

    v_in = _as_nonneg_int(src.get("input_tokens"))
    v_out = _as_nonneg_int(src.get("output_tokens"))
    v_cr = _as_nonneg_int(src.get("cache_read_input_tokens"))
    has_cw = "cache_write_input_tokens" in src
    v_cw = _as_nonneg_int(src.get("cache_write_input_tokens")) if has_cw else None

    if has_cw:
        cw = v_cw
        if cw is not None and cw > 0:
            notes.append("无头 goose run 固定使用 Anthropic 5 分钟缓存写 TTL。")
    elif _is_no_cache_write_model(model):
        cw = 0
    else:
        cw = None
        notes.append("日志缺少 cache_write_input_tokens，cache_write 记 null。")

    if v_cr is None:
        notes.append("日志缺少 cache_read_input_tokens，无法从折叠的 input_tokens 中拆分普通输入，cache_read 与 input 记 null。")

    inp: int | None
    if v_in is None or v_cr is None or cw is None:
        inp = None
        if v_in is not None and v_cr is not None and cw is None:
            notes.append("input_tokens 折叠了 cache_write_input_tokens 但后者缺失，input 记 null。")
    else:
        net = v_in - v_cr - cw
        if net < 0:
            inp = None
            notes.append(
                f"input_tokens ({v_in}) 小于 cache_read ({v_cr}) + cache_write ({cw})，input 置为 null。"
            )
        else:
            inp = net

    return _result("goose-cli", model, inp, v_cr, cw, v_out, notes)


def _parse_kimi(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []
    usage_recs = [
        r
        for r in records
        if r.get("type") == "usage.record" and r.get("usageScope") != "prediction"
    ]
    if not usage_recs:
        if any(r.get("type") == "session.resume_hint" for r in records):
            raise ValueError(
                "检测到 kimi -p --output-format stream-json stdout：其中不含 Token 用量，"
                "请改为传入会话目录下的 agents/main/wire.jsonl。"
            )
        raise ValueError("未找到 Kimi Code wire.jsonl 中的 type='usage.record' 记录")

    models_seen: list[str] = []
    inp_sum = cr_sum = cw_sum = out_sum = 0
    inp_ok = cr_ok = cw_ok = out_ok = True
    non_remote_sources: set[str] = set()

    for rec in usage_recs:
        if isinstance(rec.get("model"), str) and rec["model"] and rec["model"] not in models_seen:
            models_seen.append(rec["model"])
        u = rec.get("usage")
        if not isinstance(u, dict):
            inp_ok = cr_ok = cw_ok = out_ok = False
            notes.append("存在缺少 usage 对象的 usage.record。")
            continue

        src = u.get("source")
        if isinstance(src, str) and src in ("estimated", "partial"):
            non_remote_sources.add(src)

        v_in = _as_nonneg_int(u.get("inputOther"))
        v_out = _as_nonneg_int(u.get("output"))
        v_cr = _as_nonneg_int(u.get("inputCacheRead"))
        v_cw = _as_nonneg_int(u.get("inputCacheCreation"))

        if v_in is None:
            inp_ok = False
        else:
            inp_sum += v_in
        if v_out is None:
            out_ok = False
        else:
            out_sum += v_out
        if u.get("cacheReported") is False or v_cr is None:
            cr_ok = False
        else:
            cr_sum += v_cr
        if v_cw is None:
            cw_ok = False
        else:
            cw_sum += v_cw

    model = models_seen[-1] if models_seen else model_hint
    if len(models_seen) > 1:
        notes.append(f"wire.jsonl 包含多个模型 ({', '.join(models_seen)})，注意单次挑战须固定单一模型。")

    if non_remote_sources:
        notes.append(
            f"检测到非实测用量来源 source={sorted(non_remote_sources)}（本地估算/不完整），"
            "按 SPEC.md 要求不采信估算值，四栏已置为 null。"
        )
        return _result("kimi-code", model, None, None, None, None, notes)

    if not cr_ok:
        notes.append("部分或全部 usage.record 缺少 inputCacheRead 或 cacheReported=false，cache_read 记 null。")
    if not cw_ok:
        notes.append("部分或全部 usage.record 缺少 inputCacheCreation，cache_write 记 null。")
    elif cw_sum > 0:
        notes.append("检测到 inputCacheCreation > 0，若经由 Anthropic 渠道请确认为 5 分钟缓存写，否则改填 null。")

    notes.append(f"已累加 {len(usage_recs)} 条非 prediction 的 usage.record（Kimi 四栏天然互斥）。")
    return _result(
        "kimi-code",
        model,
        inp_sum if inp_ok else None,
        cr_sum if cr_ok else None,
        cw_sum if cw_ok else None,
        out_sum if out_ok else None,
        notes,
    )


SUPPORTED_HARNESSES: dict[str, dict[str, Any]] = {
    "claude-code": {
        "aliases": ("claude",),
        "parser": _parse_claude,
        "summary": "Claude Code (--output-format json / stream-json)",
    },
    "codex-cli": {
        "aliases": ("codex",),
        "parser": _parse_codex,
        "summary": "Codex CLI (codex exec --json JSONL)",
    },
    "gemini-cli": {
        "aliases": ("gemini",),
        "parser": _parse_gemini,
        "summary": "Gemini CLI (gemini -o json; flags stream-json missing thoughts)",
    },
    "agy-cli": {
        "aliases": ("agy", "antigravity"),
        "parser": _parse_agy,
        "summary": "Antigravity CLI (agy --output-format json / stream-json)",
    },
    "opencode": {
        "aliases": ("opencode-cli",),
        "parser": _parse_opencode,
        "summary": "OpenCode (opencode run --format json / opencode export)",
    },
    "devin-cli": {
        "aliases": ("devin",),
        "parser": _parse_devin,
        "summary": "Devin CLI (--export ATIF-v1.7 JSON)",
    },
    "qwen-code": {
        "aliases": ("qwen",),
        "parser": _parse_qwen,
        "summary": "Qwen Code (qwen --output-format json stats.models)",
    },
    "factory-droid": {
        "aliases": ("droid",),
        "parser": _parse_droid,
        "summary": "Factory Droid CLI (droid exec -o json / stream-json)",
    },
    "amp-cli": {
        "aliases": ("amp",),
        "parser": _parse_amp,
        "summary": "Amp CLI (amp -x --stream-json JSONL)",
    },
    "copilot-cli": {
        "aliases": ("copilot",),
        "parser": _parse_copilot,
        "summary": "GitHub Copilot CLI (--output-format=json / events.jsonl)",
    },
    "goose-cli": {
        "aliases": ("goose",),
        "parser": _parse_goose,
        "summary": "Goose CLI (goose run --output-format json / stream-json)",
    },
    "kimi-code": {
        "aliases": ("kimi", "kimi-cli"),
        "parser": _parse_kimi,
        "summary": "Kimi Code CLI (session agents/main/wire.jsonl usage.record)",
    },
}

_ALIAS_MAP: dict[str, str] = {}
for _canonical, _meta in SUPPORTED_HARNESSES.items():
    _ALIAS_MAP[_canonical] = _canonical
    for _alias in _meta["aliases"]:
        _ALIAS_MAP[_alias] = _canonical


def resolve_harness(name: str) -> str:
    key = name.strip().lower()
    if key not in _ALIAS_MAP:
        known = ", ".join(sorted(SUPPORTED_HARNESSES))
        raise ValueError(f"不支持的 harness: {name!r}。可选值: {known}（亦可使用 --list 查看别名）")
    return _ALIAS_MAP[key]


def parse_log(harness: str, text: str, model_hint: str | None = None) -> dict[str, Any]:
    canonical = resolve_harness(harness)
    top, records, skipped = _load_json_records(text)
    parser_fn = SUPPORTED_HARNESSES[canonical]["parser"]
    out = parser_fn(top, records, model_hint)
    if skipped > 0:
        out["notes"].append(f"已忽略 {skipped} 行非 JSON 日志输出。")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="按 PPM v1 SPEC.md 归一化 CLI 原始用量日志为四栏 Token JSON。"
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="列出所有支持的 harness 名称与别名并退出",
    )
    parser.add_argument(
        "--harness",
        help="目标 CLI 的 harness ID 或简称（见 --list）",
    )
    parser.add_argument(
        "--model",
        default=None,
        help="可选：当原始日志不含模型名时用于辅助判断缓存写口径的模型 ID",
    )
    parser.add_argument(
        "log_path",
        nargs="?",
        help="原始日志文件路径，传 '-' 表示从标准输入读取",
    )
    args = parser.parse_args(argv)

    if args.list:
        for canonical, meta in SUPPORTED_HARNESSES.items():
            aliases = ", ".join(meta["aliases"])
            print(f"{canonical:<15} (aliases: {aliases:<18})  {meta['summary']}")
        return 0

    if not args.harness or not args.log_path:
        parser.error("必须同时提供 --harness <name> 与 <log_path>（或使用 --list）")

    try:
        text = _read_text(args.log_path)
        result = parse_log(args.harness, text, model_hint=args.model)
    except (ValueError, FileNotFoundError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
