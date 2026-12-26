#!/usr/bin/env python3
"""Parse and normalize raw CLI usage logs into PPM v1 four-column token counts.

Python 3.11+, standard library only. Strictly follows SPEC.md normalization:
- Four mutually exclusive non-negative integer columns: input, cache_read,
  cache_write (5-minute cache write only), output (including reasoning/thinking).
- Deduplicates streaming / repeated / cumulative events.
- Rejects multi-session logs and truncated/corrupt JSON lines.
- Subtracts cache tokens from input ONLY for inclusive providers/CLIs.
- Adds reasoning/thinking tokens into output ONLY where output excludes them.
- Defaults positive cache_write to null whenever 5m-only TTL is not explicitly
  proven (preserving raw count in notes); explicit 0 stays 0.
- Never fabricates 0 for missing or unknown fields (outputs null + notes).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

FIELDS = ("input", "cache_read", "cache_write", "output")

_ANTHROPIC_RE = re.compile(r"(?:^|[/._-])(?:claude|anthropic)(?:$|[/._-])")
_NO_CACHE_WRITE_RE = re.compile(
    r"^(?:o[134](?:$|[-.])|gpt-|gpt[456](?:$|[-.])|codex|gemini|qwen|"
    r"deepseek|kimi|moonshot|grok|glm|minimax|llama|mistral|doubao|seed)"
)
_NO_CACHE_WRITE_PROVIDERS = ("kimi-code/", "moonshot/", "openai/", "google/", "deepseek/", "qwen/")
_SESSION_KEYS = ("session_id", "sessionID", "conversation_id", "sessionId")


def _as_nonneg_int(val: Any) -> int | None:
    if type(val) is int and val >= 0:
        return val
    return None


def _is_anthropic_model(model: str | None) -> bool:
    if not model:
        return False
    low = model.strip().lower()
    return bool(_ANTHROPIC_RE.search(low))


def _is_no_cache_write_model(model: str | None) -> bool:
    if not model or _is_anthropic_model(model):
        return False
    low = model.strip().lower()
    base = low.rsplit("/", 1)[-1]
    if _NO_CACHE_WRITE_RE.match(base):
        return True
    return low.startswith(_NO_CACHE_WRITE_PROVIDERS)


def _decode_bytes(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")


def _read_text(path_arg: str) -> str:
    if path_arg == "-":
        buf = getattr(sys.stdin, "buffer", None)
        if buf is not None:
            return _decode_bytes(buf.read())
        return sys.stdin.read()
    path = Path(path_arg)
    if not path.is_file():
        raise FileNotFoundError(f"日志文件不存在: {path_arg}")
    return _decode_bytes(path.read_bytes())


def _resolve_model(
    log_model: str | None, model_hint: str | None, notes: list[str]
) -> str | None:
    if log_model:
        if model_hint and model_hint.strip() and model_hint.strip().lower() != log_model.strip().lower():
            notes.append(
                f"日志检测到模型 {log_model}，与 --model 参数 {model_hint} 不同，已优先采用日志模型。"
            )
        return log_model
    return model_hint


def _load_json_records(text: str) -> tuple[Any, list[dict[str, Any]], int]:
    """Parse single JSON document (object or array) or physical-LF JSONL stream.

    - Splits lines ONLY on physical LF (stripping trailing CR) so U+2028/U+2029
      inside JSON string literals never split records.
    - Supports banner lines preceding single or multi-line JSON objects/arrays.
    - Raises ValueError on truncated or corrupt JSON lines starting with '{'/'['.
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

    # Split strictly on physical LF, tracking exact character offsets in text
    raw_lines = text.split("\n")
    line_starts: list[int] = []
    pos = 0
    for ln in raw_lines:
        line_starts.append(pos)
        pos += len(ln) + 1

    decoder = json.JSONDecoder()
    records: list[dict[str, Any]] = []
    skipped = 0
    i = 0
    num_lines = len(raw_lines)

    while i < num_lines:
        line = raw_lines[i].rstrip("\r")
        s = line.strip()
        if not s:
            i += 1
            continue

        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            if s.startswith(("{", "[")):
                leading_ws = len(line) - len(line.lstrip())
                start_offset = line_starts[i] + leading_ws
                try:
                    obj, end_offset = decoder.raw_decode(text, start_offset)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"第 {i + 1} 行 JSON 损坏或截断，无法解析: {exc.msg}"
                    ) from exc
                # Find the physical line containing end_offset - 1
                end_line = i
                while end_line + 1 < num_lines and line_starts[end_line + 1] <= end_offset - 1:
                    end_line += 1
                end_line_text = raw_lines[end_line].rstrip("\r")
                trailing_offset = end_offset - line_starts[end_line]
                trailing = end_line_text[trailing_offset:].strip()
                if trailing:
                    raise ValueError(
                        f"第 {end_line + 1} 行 JSON 对象后存在非法尾部内容，无法安全解析"
                    )
                if isinstance(obj, dict):
                    records.append(obj)
                elif isinstance(obj, list):
                    records.extend(item for item in obj if isinstance(item, dict))
                else:
                    skipped += 1
                i = end_line + 1
                continue

            skipped += 1
            i += 1
            continue

        if isinstance(obj, dict):
            records.append(obj)
        elif isinstance(obj, list):
            records.extend(item for item in obj if isinstance(item, dict))
        else:
            skipped += 1
        i += 1

    if not records:
        raise ValueError("无法从日志中解析出任何有效 JSON 对象")

    top: Any = records[0] if len(records) == 1 else None
    return top, records, skipped


def _check_single_session(top: Any, records: list[dict[str, Any]]) -> None:
    """Raise ValueError if records contain >1 distinct explicit session ID."""
    session_ids: set[str] = set()

    def _collect(obj: Any) -> None:
        if not isinstance(obj, dict):
            return
        for key in _SESSION_KEYS:
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                session_ids.add(val.strip())

    for r in records:
        _collect(r)
        for subkey in ("data", "part", "result", "info", "metadata"):
            sub = r.get(subkey)
            if isinstance(sub, dict):
                _collect(sub)

    if isinstance(top, dict) and isinstance(top.get("messages"), list):
        for msg in top["messages"]:
            if not isinstance(msg, dict):
                continue
            _collect(msg)
            _collect(msg.get("info"))
            if isinstance(msg.get("parts"), list):
                for p in msg["parts"]:
                    _collect(p)

    if len(session_ids) > 1:
        ids_str = ", ".join(sorted(session_ids))
        raise ValueError(
            f"日志包含多个不同会话 ID ({ids_str})，请仅传入单次独立会话的日志"
        )


def _extract_anthropic_cache_write(
    usage: dict[str, Any], notes: list[str]
) -> tuple[int | None, int | None, bool]:
    """Extract verified 5-minute cache write from Anthropic-style usage dict.

    Returns (verified_5m_cw, raw_cw, has_unverified_or_1h).
    - Explicit 0 stays 0.
    - Positive cache_write stays numeric ONLY when explicit 5m breakdown confirms
      ephemeral_1h_input_tokens == 0 and matches cache_creation_input_tokens (if present).
    - Unverified positive cache_write or 1h cache_write returns (None, raw_cw, True)
      with raw count recorded in notes.
    """
    total_cw = _as_nonneg_int(usage.get("cache_creation_input_tokens"))
    c1h_flat = _as_nonneg_int(usage.get("cache_creation_1h_input_tokens"))
    if c1h_flat is not None and c1h_flat > 0:
        notes.append(
            f"检测到 Anthropic 1h 缓存写 (cache_creation_1h_input_tokens={c1h_flat}"
            + (f"，总写量={total_cw}" if total_cw is not None else "")
            + ")，PPM v1 仅建模 5m 缓存写，cache_write 已置为 null。"
        )
        return None, total_cw, True

    cc = usage.get("cache_creation")
    if isinstance(cc, dict):
        e1h = _as_nonneg_int(cc.get("ephemeral_1h_input_tokens"))
        e5m = _as_nonneg_int(cc.get("ephemeral_5m_input_tokens"))
        raw_from_cc = (
            total_cw
            if total_cw is not None
            else (
                (e5m + e1h)
                if (e5m is not None and e1h is not None)
                else e5m
            )
        )
        if e1h is not None and e1h > 0:
            notes.append(
                f"检测到 Anthropic 1h 缓存写 (ephemeral_1h_input_tokens={e1h}"
                + (f"，总写量={raw_from_cc}" if raw_from_cc is not None else "")
                + ")，PPM v1 仅建模 5m 缓存写，cache_write 已置为 null。"
            )
            return None, raw_from_cc, True

        if e5m is not None:
            if total_cw is not None and total_cw != e5m:
                notes.append(
                    f"cache_creation_input_tokens ({total_cw}) 与 ephemeral_5m_input_tokens ({e5m}) 不一致，"
                    "存在冲突或非 5m 缓存写，cache_write 已置为 null。"
                )
                return None, total_cw, True
            if e5m == 0:
                if e1h in (None, 0):
                    return 0, 0, False
            else:
                if e1h == 0:
                    return e5m, e5m, False
                notes.append(
                    f"检测到正缓存写 (ephemeral_5m_input_tokens={e5m}) 但缺少 ephemeral_1h_input_tokens=0 确认，"
                    "按 SPEC.md 保守原则已将 cache_write 置为 null。"
                )
                return None, raw_from_cc, True

    if total_cw is not None:
        if total_cw == 0:
            return 0, 0, False
        notes.append(
            f"检测到未区分 5m/1h TTL 的正缓存写 (cache_creation_input_tokens={total_cw})；"
            "按 SPEC.md 保守原则已将 cache_write 置为 null，避免 1h 缓存写混入 5m 统计。"
        )
        return None, total_cw, True

    return None, None, False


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

    # Extract log model BEFORE falling back to model_hint
    log_model: str | None = None
    if model_usage:
        models = list(model_usage.keys())
        if len(models) == 1:
            log_model = models[0]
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

            log_model = max(models, key=lambda m: _m_total(model_usage[m]))
            notes.append(
                f"modelUsage 包含多个模型 ({', '.join(models)})，已按 modelUsage 汇总；"
                "注意 SPEC.md 要求单次挑战固定单一实际模型。"
            )
    if log_model is None:
        if isinstance(res.get("model"), str) and res["model"]:
            log_model = res["model"]
        else:
            for r in reversed(records):
                msg = r.get("message")
                if isinstance(msg, dict) and isinstance(msg.get("model"), str) and msg["model"]:
                    log_model = msg["model"]
                    break
    model = _resolve_model(log_model, model_hint, notes)

    # Check ALL modelUsage entries for 1h writes BEFORE any single-model return path
    has_1h_in_model_usage = False
    if model_usage:
        for m_name, entry in model_usage.items():
            if not isinstance(entry, dict):
                continue
            if (
                _as_nonneg_int(entry.get("cacheCreation1hInputTokens")) not in (None, 0)
                or _as_nonneg_int(entry.get("ephemeral_1h_input_tokens")) not in (None, 0)
            ):
                has_1h_in_model_usage = True
                notes.append(f"modelUsage[{m_name}] 检测到 1h 缓存写，cache_write 已置为 null。")

    cw_verified_usage: int | None = None
    cw_unverified_or_1h = False
    if usage is not None:
        cw_verified_usage, _, cw_unverified_or_1h = _extract_anthropic_cache_write(usage, notes)

    if model_usage and len(model_usage) > 1:
        inp_sum = cr_sum = cw_sum = out_sum = 0
        inp_ok = cr_ok = cw_ok = out_ok = True
        for _, entry in model_usage.items():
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

        inp = inp_sum if inp_ok else None
        cr = cr_sum if cr_ok else None
        if has_1h_in_model_usage or cw_unverified_or_1h or not cw_ok:
            cw: int | None = None
        elif cw_sum == 0:
            cw = 0
        elif cw_verified_usage == cw_sum:
            cw = cw_sum
        else:
            cw = None
            notes.append(
                f"多模型汇总 cache_write 原始值={cw_sum}，缺少各模型 5m/1h 细分证明，"
                "按 SPEC.md 保守原则已将 cache_write 置为 null。"
            )
        out = out_sum if out_ok else None
        return _result("claude-code", model, inp, cr, cw, out, notes)

    if usage is not None:
        inp = _as_nonneg_int(usage.get("input_tokens"))
        cr = _as_nonneg_int(usage.get("cache_read_input_tokens"))
        cw = None if (has_1h_in_model_usage or cw_unverified_or_1h) else cw_verified_usage
        out = _as_nonneg_int(usage.get("output_tokens"))
        if inp is None:
            notes.append("result.usage 缺少 input_tokens，input 记 null。")
        if cr is None:
            notes.append("result.usage 缺少 cache_read_input_tokens，cache_read 记 null。")
        if cw is None and not has_1h_in_model_usage and not cw_unverified_or_1h:
            notes.append("result.usage 缺少 cache_creation_input_tokens，cache_write 记 null。")
        if out is None:
            notes.append("result.usage 缺少 output_tokens，output 记 null。")
        return _result("claude-code", model, inp, cr, cw, out, notes)

    if model_usage and len(model_usage) == 1:
        entry = next(iter(model_usage.values()))
        if isinstance(entry, dict):
            inp = _as_nonneg_int(entry.get("inputTokens"))
            cr = _as_nonneg_int(entry.get("cacheReadInputTokens"))
            raw_cw = _as_nonneg_int(entry.get("cacheCreationInputTokens"))
            out = _as_nonneg_int(entry.get("outputTokens"))
            if has_1h_in_model_usage or raw_cw is None:
                cw = None
            elif raw_cw == 0:
                cw = 0
            else:
                cw = None
                notes.append(
                    f"仅从 modelUsage 提取到正缓存写 (原始值={raw_cw})，缺少 5m/1h 细分证明，"
                    "按 SPEC.md 保守原则已将 cache_write 置为 null。"
                )
            return _result("claude-code", model, inp, cr, cw, out, notes)

    notes.append("result 事件缺少 usage 与 modelUsage 字段。")
    return _result("claude-code", model, None, None, None, None, notes)


def _parse_codex(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []
    log_model: str | None = None
    for r in records:
        if isinstance(r.get("model"), str) and r["model"]:
            log_model = r["model"]
    model = _resolve_model(log_model, model_hint, notes)

    raw_turns = [r for r in records if r.get("type") == "turn.completed"]
    if not raw_turns:
        raise ValueError("未找到 Codex CLI type='turn.completed' 事件")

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
        if cw_sum == 0:
            cw = 0
        else:
            cw = None
            notes.append(
                f"检测到未区分 5m/1h TTL 的正缓存写 (cache_write_input_tokens={cw_sum})；"
                "已从 input 中扣减该数值，按 SPEC.md 保守原则 cache_write 置为 null。"
            )
    else:
        # cache_write_input_tokens absent on all turns
        if model is None or _is_no_cache_write_model(model):
            cw = 0
        elif _is_anthropic_model(model):
            cw = None
            inp_ok = False
            notes.append(
                "Anthropic 模型日志缺少 cache_write_input_tokens，无法从折叠输入中分离缓存写，"
                "cache_write 与 input 均记 null。"
            )
        else:
            cw = None
            notes.append(
                f"未知模型 {model} 缺少 cache_write_input_tokens，无法确认无缓存写费，cache_write 记 null。"
            )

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


def _safe_bucket_total(models_dict: dict[str, Any], name: str) -> int:
    bucket = models_dict.get(name)
    if not isinstance(bucket, dict):
        return 0
    tokens = bucket.get("tokens")
    if not isinstance(tokens, dict):
        return 0
    return _as_nonneg_int(tokens.get("total")) or 0


def _parse_gemini(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []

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
            log_model = model_names[0]
        else:
            log_model = max(model_names, key=lambda m: _safe_bucket_total(models_dict, m))
            notes.append(
                f"stats.models 包含多个模型 ({', '.join(model_names)})，已合并统计；"
                "注意 SPEC.md 要求单次挑战固定单一模型，切勿使用 auto 路由。"
            )
        model = _resolve_model(log_model, model_hint, notes)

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

    has_event_stream = any("event" in r for r in records)
    if has_event_stream:
        stream_results = [r for r in records if r.get("event") == "result"]
        if not stream_results:
            raise ValueError(
                "检测到 AGY stream-json 事件流但缺少末条 event='result' 汇总事件，禁止回退使用 step_update"
            )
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

    log_model = target.get("model") if isinstance(target.get("model"), str) and target["model"] else None
    model = _resolve_model(log_model, model_hint, notes)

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
    unseparated_anthropic_cw = False
    if has_cw:
        if "cache_creation" in usage or "cache_creation_1h_input_tokens" in usage or "cache_creation_input_tokens" in usage:
            norm_u = dict(usage)
            if "cache_creation_input_tokens" not in norm_u and "cache_write_tokens" in norm_u:
                norm_u["cache_creation_input_tokens"] = norm_u["cache_write_tokens"]
            cw, cw_raw, _ = _extract_anthropic_cache_write(norm_u, notes)
        else:
            cw_raw = _as_nonneg_int(usage.get("cache_write_tokens"))
            if cw_raw == 0:
                cw = 0
            elif cw_raw is not None and cw_raw > 0:
                cw = None
                notes.append(
                    f"检测到未区分 5m/1h TTL 的正缓存写 (cache_write_tokens={cw_raw})；"
                    "已从 input 中扣减该数值，按 SPEC.md 保守原则 cache_write 置为 null。"
                )
            else:
                cw = None
    else:
        if _is_no_cache_write_model(model):
            cw = 0
        elif _is_anthropic_model(model):
            cw = None
            unseparated_anthropic_cw = True
            notes.append(
                "AGY 输出未披露 Anthropic 缓存写，无法从折叠输入中分离缓存写，"
                "cache_write 与 input 均置为 null。"
            )
        else:
            cw = None
            notes.append(
                "AGY 输出未包含 model 与 cache_write 字段；若所测为 Gemini 等无独立写费模型，"
                "可追加 --model <模型ID> 令 cache_write 置 0；若为 Anthropic 模型须保持 null。"
            )

    inp: int | None
    if unseparated_anthropic_cw:
        inp = None
    elif v_in is None or v_cr is None or (has_cw and cw_raw is None):
        inp = None
        notes.append("usage 缺少 input_tokens、cache_read_tokens 或有效缓存写字段，无法安全拆分 input，记 null。")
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
    saw_step_event = False
    invalid_part = False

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
                        saw_step_event = True
                        _collect_part(p)
    else:
        for r in records:
            if isinstance(r.get("model"), str):
                _add_model(r["model"])
            if r.get("type") in ("step_finish", "step-finish"):
                saw_step_event = True
                p = r.get("part")
                if isinstance(p, dict):
                    _add_model(p.get("modelID"))
                    _collect_part(p)
                else:
                    invalid_part = True
                    notes.append("存在缺失或非对象 part 的 step_finish 事件，用量置为 null。")
            elif isinstance(r.get("messages"), list):
                for msg in r["messages"]:
                    if isinstance(msg, dict) and isinstance(msg.get("parts"), list):
                        for p in msg["parts"]:
                            if isinstance(p, dict) and p.get("type") in ("step-finish", "step_finish"):
                                saw_step_event = True
                                _collect_part(p)

    if not saw_step_event:
        raise ValueError(
            "未找到 OpenCode step_finish / step-finish 事件（请使用 opencode run --format json 或 opencode export）"
        )

    log_model = detected_models[-1] if detected_models else None
    model = _resolve_model(log_model, model_hint, notes)
    if len(detected_models) > 1:
        notes.append(f"会话中检测到多个模型 ({', '.join(detected_models)})，注意单次挑战须固定单一模型。")

    if invalid_part:
        return _result("opencode", model, None, None, None, None, notes)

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

    if not cw_ok:
        cw: int | None = None
    elif cw_sum == 0:
        cw = 0
    else:
        cw = None
        notes.append(
            f"检测到 OpenCode 正缓存写 (part.tokens.cache.write={cw_sum})，"
            "但 OpenCode 不区分 Anthropic 5m 与 1h TTL；按 SPEC.md 保守原则 cache_write 已置为 null。"
        )

    if reasoning_sum > 0:
        notes.append(f"已将 reasoning ({reasoning_sum}) 并入 output。")
    notes.append(f"已按 part.id 去重并累加 {len(parts)} 步 step_finish 用量（input 已排除缓存，未重复扣减）。")

    return _result(
        "opencode",
        model,
        inp_sum if inp_ok else None,
        cr_sum if cr_ok else None,
        cw,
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

    log_model: str | None = (
        agent.get("model_name")
        if isinstance(agent.get("model_name"), str) and agent["model_name"]
        else None
    )
    step_models: list[str] = []
    for st in steps:
        if isinstance(st, dict) and isinstance(st.get("model_name"), str) and st["model_name"]:
            if st["model_name"] not in step_models:
                step_models.append(st["model_name"])
    if log_model is None and step_models:
        log_model = step_models[-1]
    model = _resolve_model(log_model, model_hint, notes)
    if len(step_models) > 1:
        notes.append(f"steps 中出现多个模型 ({', '.join(step_models)})，注意单次挑战须固定单一模型。")

    # Include ALL source=="agent" steps (even if metrics missing!) plus any step carrying metrics
    agent_steps = [
        st for st in steps
        if isinstance(st, dict) and (st.get("source") == "agent" or "metrics" in st)
    ]

    def _sum_step_field(key: str) -> int | None:
        if not agent_steps:
            return None
        total = 0
        for st in agent_steps:
            m = st.get("metrics")
            if not isinstance(m, dict):
                return None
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

    # Validate per-step underflow BEFORE summing
    step_underflow = False
    for st in agent_steps:
        m = st.get("metrics")
        if not isinstance(m, dict):
            continue
        sp = _as_nonneg_int(m.get("prompt_tokens"))
        sc = _as_nonneg_int(m.get("cached_tokens"))
        ex = m.get("extra") if isinstance(m.get("extra"), dict) else {}
        scw = _as_nonneg_int(ex.get("cache_creation_input_tokens")) or 0
        if sp is not None and sc is not None and sp < sc + scw:
            step_underflow = True
            notes.append(
                f"step {st.get('step_id', '?')} prompt_tokens ({sp}) 小于 cached_tokens ({sc}) + cache_write ({scw})，input 置为 null。"
            )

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

    has_1h = False
    fm_extra = fm.get("extra") if isinstance(fm.get("extra"), dict) else {}
    if _check_extra_1h(fm_extra):
        has_1h = True
    for st in agent_steps:
        m = st.get("metrics")
        if isinstance(m, dict) and _check_extra_1h(m.get("extra")):
            has_1h = True

    # Extract cache_creation_input_tokens without double counting final_metrics and steps
    raw_cw: int | None = None
    verified_5m_cw: int | None = None
    partial_step_cw = False

    if "cache_creation_input_tokens" in fm_extra:
        verified_5m_cw, raw_cw, _ = _extract_anthropic_cache_write(fm_extra, notes)
    elif agent_steps:
        step_cws: list[int | None] = []
        step_verified_5m_all = True
        step_verified_sum = 0
        steps_with_key = 0
        for st in agent_steps:
            m = st.get("metrics")
            if not isinstance(m, dict):
                continue
            ex = m.get("extra") if isinstance(m.get("extra"), dict) else {}
            if "cache_creation_input_tokens" in ex:
                steps_with_key += 1
                v_cw = _as_nonneg_int(ex.get("cache_creation_input_tokens"))
                step_cws.append(v_cw)
                if v_cw == 0:
                    pass
                else:
                    cc = ex.get("cache_creation")
                    if (
                        isinstance(cc, dict)
                        and _as_nonneg_int(cc.get("ephemeral_1h_input_tokens")) == 0
                        and _as_nonneg_int(cc.get("ephemeral_5m_input_tokens")) == v_cw
                    ):
                        step_verified_sum += v_cw
                    else:
                        step_verified_5m_all = False

        if steps_with_key > 0:
            if steps_with_key < len(agent_steps) or any(v is None for v in step_cws):
                partial_step_cw = True
                raw_cw = None
                notes.append(
                    f"仅 {steps_with_key}/{len(agent_steps)} 个 agent step 记录了有效 cache_creation_input_tokens，"
                    "无法确认其余步骤写量，cache_write 置为 null。"
                )
            else:
                raw_cw = sum(v for v in step_cws if v is not None)
                if raw_cw == 0:
                    verified_5m_cw = 0
                elif step_verified_5m_all:
                    verified_5m_cw = step_verified_sum

    if has_1h:
        cache_write: int | None = None
        notes.append("ATIF 导出检测到 Anthropic 1h 缓存写，cache_write 已置为 null。")
    elif partial_step_cw:
        cache_write = None
    elif verified_5m_cw is not None:
        cache_write = verified_5m_cw
    elif raw_cw is not None:
        if raw_cw == 0:
            cache_write = 0
        else:
            cache_write = None
            notes.append(
                f"ATIF 检测到未区分 5m/1h TTL 的正缓存写 (cache_creation_input_tokens={raw_cw})；"
                "已从 input 中扣减该数值，按 SPEC.md 保守原则 cache_write 置为 null。"
            )
    elif _is_no_cache_write_model(model):
        cache_write = 0
    else:
        cache_write = None
        notes.append("ATIF 导出未包含 cache_creation_input_tokens，对 Anthropic 或未知模型 cache_write 记 null。")

    inp: int | None
    if step_underflow:
        inp = None
    elif total_prompt is None or total_cached is None:
        inp = None
        notes.append("ATIF 缺少 total_prompt_tokens 或 total_cached_tokens，无法扣减缓存读，input 记 null。")
    elif partial_step_cw or (_is_anthropic_model(model) and raw_cw is None):
        inp = None
        notes.append("Anthropic 模型或部分步骤缺少 cache_creation_input_tokens，无法从折叠输入中安全拆分 input，记 null。")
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
        if r.get("type") == "system" and isinstance(r.get("model"), str) and r["model"]:
            sys_model = r["model"]

    res_usage = res.get("usage") if isinstance(res.get("usage"), dict) else None
    has_1h_usage = False
    cw_verified_usage: int | None = None
    raw_cw_usage: int | None = None
    if res_usage is not None:
        cw_verified_usage, raw_cw_usage, has_1h_usage = _extract_anthropic_cache_write(res_usage, notes)

    stats = res.get("stats") if isinstance(res.get("stats"), dict) else None
    models_dict = (
        stats.get("models")
        if isinstance(stats, dict) and isinstance(stats.get("models"), dict)
        else None
    )

    if models_dict:
        model_names = list(models_dict.keys())
        if len(model_names) == 1:
            log_model = model_names[0]
        else:
            log_model = max(model_names, key=lambda m: _safe_bucket_total(models_dict, m))
            notes.append(
                f"stats.models 包含多个模型 ({', '.join(model_names)})，已合并统计；"
                "注意 SPEC.md 要求单次挑战固定单一模型（建议加 --advisor off）。"
            )
        model = _resolve_model(log_model, model_hint, notes)

        prompt_sum = cached_sum = cand_sum = thoughts_sum = 0
        prompt_ok = cached_ok = out_ok = True
        per_model_underflow = False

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
            if v_p is not None and v_c is not None and v_p < v_c:
                per_model_underflow = True
                notes.append(f"模型 {m_name} prompt ({v_p}) 小于 cached ({v_c})，input 置为 null。")
            if v_cand is None or v_th is None:
                out_ok = False
                notes.append(f"模型 {m_name} 缺少 candidates 或 thoughts 字段，output 置为 null。")
            else:
                cand_sum += v_cand
                thoughts_sum += v_th

        # Per-field fallback to result.usage.cache_read_input_tokens when stats.models omits cached
        if not cached_ok and res_usage is not None:
            fb_cr = _as_nonneg_int(res_usage.get("cache_read_input_tokens"))
            if fb_cr is not None:
                cached_sum = fb_cr
                cached_ok = True
                notes.append("stats.models 缺少 cached，已回退读取 result.usage.cache_read_input_tokens。")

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
        if per_model_underflow or not prompt_ok or not cached_ok:
            inp = None
            if not per_model_underflow:
                notes.append("stats.models 缺少 prompt 或 cached 字段，无法安全扣除缓存读，input 记 null。")
        elif prompt_sum < cached_sum:
            inp = None
            notes.append(f"prompt ({prompt_sum}) 小于 cached ({cached_sum})，input 置为 null。")
        else:
            inp = prompt_sum - cached_sum

        if has_1h_usage:
            cw: int | None = None
        elif all(_is_no_cache_write_model(m) for m in model_names):
            cw = 0
        else:
            cw = None
            notes.append("存在非已知零缓存写模型，无法确认无缓存写费，cache_write 记 null。")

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

    # Fallback: result.usage only (e.g., stream-json without stats.models)
    if res_usage is not None:
        model = _resolve_model(sys_model, model_hint, notes)
        v_in = _as_nonneg_int(res_usage.get("input_tokens"))
        v_cr = _as_nonneg_int(res_usage.get("cache_read_input_tokens"))

        has_cw_key = "cache_creation_input_tokens" in res_usage or "cache_creation" in res_usage
        if has_cw_key:
            cw = None if has_1h_usage else cw_verified_usage
        elif _is_no_cache_write_model(model):
            cw = 0
        else:
            cw = None

        inp = None
        if _is_anthropic_model(model) and raw_cw_usage is None:
            notes.append("Anthropic 模型回退日志缺少 cache_creation_input_tokens，无法拆分折叠输入，input 与 cache_write 记 null。")
        elif v_in is None or v_cr is None:
            notes.append("result.usage 缺少 input_tokens 或 cache_read_input_tokens，无法安全扣减缓存读，input 记 null。")
        elif has_cw_key and raw_cw_usage is None:
            notes.append("result.usage 含无效缓存写字段，无法安全拆分 input，记 null。")
        else:
            sub_cw = raw_cw_usage if (has_cw_key and raw_cw_usage is not None) else 0
            net = v_in - v_cr - sub_cw
            if net < 0:
                notes.append(f"input_tokens ({v_in}) 小于 cache_read ({v_cr}) + cache_write ({sub_cw})，input 置为 null。")
            else:
                inp = net

        notes.append(
            "日志不含 result.stats.models（疑似 stream-json 输出）：Qwen Code 的 result.usage.output_tokens "
            "在思考模型上会漏算 thoughts，无法证明 thoughts=0，已将 output 置为 null；请改用 --output-format json。"
        )
        return _result("qwen-code", model, inp, v_cr, cw, None, notes)

    raise ValueError("Qwen Code result 事件缺少 stats.models 与 usage 字段")


def _parse_droid(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []
    log_model: str | None = None
    for r in records:
        if isinstance(r.get("model"), str) and r["model"]:
            log_model = r["model"]
    model = _resolve_model(log_model, model_hint, notes)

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
    cw, _, has_unverified_or_1h = _extract_anthropic_cache_write(u, notes)
    out = _as_nonneg_int(u.get("output_tokens"))

    if cw is None and not has_unverified_or_1h:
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

    log_model = detected_models[-1] if detected_models else None
    model = _resolve_model(log_model, model_hint, notes)
    if len(detected_models) > 1:
        notes.append(f"会话中检测到多个模型 ({', '.join(detected_models)})，注意单次挑战须固定单一模型。")

    # Rule 1: if final type == "result" carries usage dict, use ONLY result.usage
    results = [r for r in records if r.get("type") == "result"]
    if results and isinstance(results[-1].get("usage"), dict) and results[-1]["usage"]:
        u = results[-1]["usage"]
        inp = _as_nonneg_int(u.get("input_tokens"))
        cr = _as_nonneg_int(u.get("cache_read_input_tokens"))
        cw, _, has_unverified_or_1h = _extract_anthropic_cache_write(u, notes)
        out = _as_nonneg_int(u.get("output_tokens"))
        if cw is None and not has_unverified_or_1h:
            notes.append("result.usage 缺少 cache_creation_input_tokens，cache_write 记 null。")
        return _result("amp-cli", model, inp, cr, cw, out, notes)

    # Rule 2: dedupe ALL assistant messages FIRST; missing message.usage invalidates total
    deduped_msgs: list[dict[str, Any] | None] = []
    seen_ids: dict[str, int] = {}
    for r in records:
        if r.get("type") != "assistant":
            continue
        msg = r.get("message")
        usage_dict = msg.get("usage") if isinstance(msg, dict) and isinstance(msg.get("usage"), dict) else None
        mid = msg.get("id") if isinstance(msg, dict) else None
        if isinstance(mid, str) and mid:
            if mid in seen_ids:
                deduped_msgs[seen_ids[mid]] = usage_dict
            else:
                seen_ids[mid] = len(deduped_msgs)
                deduped_msgs.append(usage_dict)
        else:
            deduped_msgs.append(usage_dict)

    if not deduped_msgs:
        raise ValueError("未找到 Amp CLI result.usage 或 assistant 事件")

    if any(u is None for u in deduped_msgs):
        notes.append("存在缺少 message.usage 的 assistant 消息，无法保证多轮累加完整，用量记 null。")
        return _result("amp-cli", model, None, None, None, None, notes)

    inp_sum = cr_sum = cw_sum = raw_cw_sum = out_sum = 0
    inp_ok = cr_ok = cw_ok = out_ok = True
    has_unverified_or_1h = False
    for u in deduped_msgs:
        assert u is not None
        v_in = _as_nonneg_int(u.get("input_tokens"))
        v_cr = _as_nonneg_int(u.get("cache_read_input_tokens"))
        v_cw, v_raw_cw, turn_unverified = _extract_anthropic_cache_write(u, notes)
        v_out = _as_nonneg_int(u.get("output_tokens"))
        if turn_unverified:
            has_unverified_or_1h = True
        if v_raw_cw is not None:
            raw_cw_sum += v_raw_cw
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

    if has_unverified_or_1h and len(deduped_msgs) > 1 and raw_cw_sum > 0:
        notes.append(f"多轮累计未证实 5m TTL 或含 1h 的原始缓存写总计={raw_cw_sum}，cache_write 已置为 null。")
    if len(deduped_msgs) > 1:
        notes.append(f"result 未携带 usage，已按 assistant 消息去重累加 {len(deduped_msgs)} 轮用量。")

    return _result(
        "amp-cli",
        model,
        inp_sum if inp_ok else None,
        cr_sum if cr_ok else None,
        None if (has_unverified_or_1h or not cw_ok) else cw_sum,
        out_sum if out_ok else None,
        notes,
    )


def _parse_copilot(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []

    # Inspect ONLY the LAST session.shutdown (never fall back to earlier shutdown!)
    all_shutdowns = [r for r in records if r.get("type") == "session.shutdown"]
    entries: list[tuple[str | None, dict[str, Any] | None]] = []
    preferred_model: str | None = None

    if all_shutdowns:
        last_sd = all_shutdowns[-1]
        data = last_sd.get("data") if isinstance(last_sd.get("data"), dict) else None
        metrics = data.get("modelMetrics") if isinstance(data, dict) else None
        if isinstance(data, dict) and isinstance(data.get("currentModel"), str) and data["currentModel"]:
            preferred_model = data["currentModel"]

        if not isinstance(metrics, dict) or not metrics:
            notes.append("末条 session.shutdown 缺少有效的 data.modelMetrics，未回退历史事件，用量记 null。")
            return _result(
                "copilot-cli",
                _resolve_model(preferred_model, model_hint, notes),
                None,
                None,
                None,
                None,
                notes,
            )

        for m_name, m_obj in metrics.items():
            u = m_obj.get("usage") if isinstance(m_obj, dict) and isinstance(m_obj.get("usage"), dict) else None
            entries.append((m_name, u))
        if len(metrics) > 1:
            notes.append(
                f"session.shutdown.data.modelMetrics 包含多个模型 ({', '.join(metrics.keys())})，"
                "注意 SPEC.md 要求单次挑战固定单一模型。"
            )
    else:
        seen_calls: dict[str, int] = {}
        for r in records:
            if r.get("type") != "assistant.usage":
                continue
            d = r.get("data")
            if not isinstance(d, dict):
                entries.append((None, None))
                continue
            m_name = d.get("model") if isinstance(d.get("model"), str) and d["model"] else None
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
    log_model = preferred_model or (models_seen[-1] if models_seen else None)
    model = _resolve_model(log_model, model_hint, notes)
    if not all_shutdowns and len(models_seen) > 1:
        notes.append(f"assistant.usage 包含多个模型 ({', '.join(models_seen)})，注意单次挑战须固定单一模型。")

    inp_sum = cr_sum = cw_sum = out_sum = reasoning_sum = 0
    inp_ok = cr_ok = cw_ok = out_ok = True
    has_1h = False

    for entry_model, u in entries:
        if u is None:
            inp_ok = cr_ok = cw_ok = out_ok = False
            notes.append(f"模型 {entry_model or 'unknown'} 的 usage 桶缺失或为空，用量记 null。")
            continue

        eff_model = entry_model or model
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

        # Compute net input per entry with per-entry model & underflow check BEFORE summing
        if v_in is None or v_cr is None:
            inp_ok = False
        elif v_cw is None:
            if _is_no_cache_write_model(eff_model):
                net = v_in - v_cr
                if net < 0:
                    inp_ok = False
                    notes.append(f"模型 {eff_model} inputTokens ({v_in}) 小于 cacheReadTokens ({v_cr})，input 置为 null。")
                else:
                    inp_sum += net
            else:
                inp_ok = False
                notes.append(f"模型 {eff_model or 'unknown'} inputTokens 包含 cacheWriteTokens 但后者缺失，无法拆分 input，记 null。")
        else:
            net = v_in - v_cr - v_cw
            if net < 0:
                inp_ok = False
                notes.append(
                    f"模型 {eff_model or 'unknown'} inputTokens ({v_in}) 小于 cacheReadTokens ({v_cr}) + cacheWriteTokens ({v_cw})，input 置为 null。"
                )
            else:
                inp_sum += net

    if not cr_ok:
        notes.append("存在缺失 cacheReadTokens 的记录（未上报缓存读），cache_read 与 input 均记 null。")
    if not cw_ok:
        notes.append("存在缺失 cacheWriteTokens 的记录，cache_write 记 null。")

    if has_1h or not cw_ok:
        cw: int | None = None
    elif cw_sum == 0:
        cw = 0
    else:
        cw = None
        notes.append(
            f"检测到 Copilot 未区分 5m/1h TTL 的正缓存写 (cacheWriteTokens={cw_sum})；"
            "已从 input 中扣减该数值，按 SPEC.md 保守原则 cache_write 置为 null。"
        )

    if reasoning_sum > 0:
        notes.append(f"outputTokens 已包含 reasoningTokens ({reasoning_sum})，未重复相加。")

    return _result(
        "copilot-cli",
        model,
        inp_sum if inp_ok else None,
        cr_sum if cr_ok else None,
        cw,
        out_sum if out_ok else None,
        notes,
    )


def _parse_goose(
    top: Any, records: list[dict[str, Any]], model_hint: str | None
) -> dict[str, Any]:
    notes: list[str] = []
    src: dict[str, Any] | None = None
    log_model: str | None = None

    if isinstance(top, dict) and isinstance(top.get("metadata"), dict):
        src = top["metadata"]
        if isinstance(src.get("model"), str) and src["model"]:
            log_model = src["model"]
    else:
        completes = [r for r in records if r.get("type") == "complete"]
        if completes:
            src = completes[-1]
            if isinstance(src.get("model"), str) and src["model"]:
                log_model = src["model"]
        else:
            for r in reversed(records):
                if isinstance(r.get("metadata"), dict):
                    src = r["metadata"]
                    if isinstance(src.get("model"), str) and src["model"]:
                        log_model = src["model"]
                    break

    model = _resolve_model(log_model, model_hint, notes)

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
            notes.append("无头 goose run 固定使用 Anthropic 5 分钟缓存写 TTL，cache_write 已保留为精确 5m 写量。")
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

    log_model = models_seen[-1] if models_seen else None
    model = _resolve_model(log_model, model_hint, notes)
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
        cw: int | None = None
        notes.append("部分或全部 usage.record 缺少 inputCacheCreation，cache_write 记 null。")
    elif cw_sum == 0:
        cw = 0
    else:
        cw = None
        notes.append(
            f"检测到 Kimi wire.jsonl 正缓存写 (inputCacheCreation={cw_sum})，"
            "但未提供 5m/1h TTL 细分证明；按 SPEC.md 保守原则 cache_write 已置为 null。"
        )

    notes.append(f"已累加 {len(usage_recs)} 条非 prediction 的 usage.record（Kimi 四栏天然互斥）。")
    return _result(
        "kimi-code",
        model,
        inp_sum if inp_ok else None,
        cr_sum if cr_ok else None,
        cw,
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
    _check_single_session(top, records)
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
