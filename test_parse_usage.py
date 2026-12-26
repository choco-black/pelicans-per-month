"""Unit tests for skills/ppm-submit/scripts/parse_usage.py."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parent / "skills" / "ppm-submit" / "scripts" / "parse_usage.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("parse_usage", SCRIPT_PATH)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


parse_usage = _load_module()


class ParseUsageTests(unittest.TestCase):
    # 1. Claude Code
    def test_claude_json_5m_cache_exclusive(self):
        payload = {
            "type": "result",
            "subtype": "success",
            "duration_ms": 58420,
            "usage": {
                "input_tokens": 1240,
                "cache_creation_input_tokens": 18500,
                "cache_read_input_tokens": 94200,
                "output_tokens": 6850,
                "cache_creation": {
                    "ephemeral_5m_input_tokens": 18500,
                    "ephemeral_1h_input_tokens": 0,
                },
            },
            "modelUsage": {
                "claude-opus-4-6": {
                    "inputTokens": 1240,
                    "outputTokens": 6850,
                    "cacheReadInputTokens": 94200,
                    "cacheCreationInputTokens": 18500,
                }
            },
        }
        out = parse_usage.parse_log("claude", json.dumps(payload), model_hint="claude-sonnet-4-6")
        self.assertEqual(out["harness"], "claude-code")
        # Log model takes precedence over --model hint, with a note when differing
        self.assertEqual(out["model"], "claude-opus-4-6")
        self.assertTrue(any("--model" in n for n in out["notes"]))
        self.assertEqual(
            out["usage"],
            {"input": 1240, "cache_read": 94200, "cache_write": 18500, "output": 6850},
        )

    def test_claude_stream_json_ignores_assistant_chunks(self):
        lines = [
            json.dumps({
                "type": "assistant",
                "session_id": "s1",
                "message": {
                    "id": "msg_1",
                    "model": "claude-opus-4-6",
                    "usage": {"input_tokens": 500, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 200, "output_tokens": 50},
                },
            }),
            json.dumps({
                "type": "assistant",
                "session_id": "s1",
                "message": {
                    "id": "msg_1",
                    "model": "claude-opus-4-6",
                    "usage": {"input_tokens": 500, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 200, "output_tokens": 120},
                },
            }),
            json.dumps({
                "type": "result",
                "session_id": "s1",
                "usage": {
                    "input_tokens": 500,
                    "cache_read_input_tokens": 1000,
                    "cache_creation_input_tokens": 200,
                    "output_tokens": 120,
                    "cache_creation": {"ephemeral_5m_input_tokens": 200, "ephemeral_1h_input_tokens": 0},
                },
            }),
        ]
        out = parse_usage.parse_log("claude-code", "\n".join(lines), model_hint="fallback-model")
        self.assertEqual(
            out["usage"],
            {"input": 500, "cache_read": 1000, "cache_write": 200, "output": 120},
        )
        # Assistant message model takes precedence over model_hint
        self.assertEqual(out["model"], "claude-opus-4-6")

    def test_claude_1h_unverified_and_bidirectional_mismatch_set_null(self):
        # 1h write > 0 -> null
        payload_1h = {
            "type": "result",
            "usage": {
                "input_tokens": 1000,
                "cache_read_input_tokens": 5000,
                "cache_creation_input_tokens": 8000,
                "output_tokens": 900,
                "cache_creation": {
                    "ephemeral_5m_input_tokens": 3000,
                    "ephemeral_1h_input_tokens": 5000,
                },
            },
        }
        out = parse_usage.parse_log("claude-code", json.dumps(payload_1h))
        self.assertIsNone(out["usage"]["cache_write"])
        self.assertEqual(out["usage"]["input"], 1000)
        self.assertTrue(any("1h" in n for n in out["notes"]))

        # Unverified positive cache_write without cache_creation breakdown -> null + raw value in notes
        payload_unverified = {
            "type": "result",
            "usage": {
                "input_tokens": 1000,
                "cache_read_input_tokens": 5000,
                "cache_creation_input_tokens": 4321,
                "output_tokens": 900,
            },
        }
        out2 = parse_usage.parse_log("claude-code", json.dumps(payload_unverified))
        self.assertIsNone(out2["usage"]["cache_write"])
        self.assertTrue(any("4321" in n for n in out2["notes"]))

        # Bidirectional consistency: total_cw < e5m -> null + conflict note
        payload_conflict = {
            "type": "result",
            "usage": {
                "input_tokens": 1000,
                "cache_read_input_tokens": 5000,
                "cache_creation_input_tokens": 2000,
                "output_tokens": 900,
                "cache_creation": {
                    "ephemeral_5m_input_tokens": 3000,
                    "ephemeral_1h_input_tokens": 0,
                },
            },
        }
        out3 = parse_usage.parse_log("claude-code", json.dumps(payload_conflict))
        self.assertIsNone(out3["usage"]["cache_write"])
        self.assertTrue(any("不一致" in n for n in out3["notes"]))

        # Single-model path checks modelUsage.cacheCreation1hInputTokens before returning
        payload_single_mu_1h = {
            "type": "result",
            "usage": {
                "input_tokens": 1000,
                "cache_read_input_tokens": 5000,
                "cache_creation_input_tokens": 2000,
                "output_tokens": 900,
                "cache_creation": {"ephemeral_5m_input_tokens": 2000, "ephemeral_1h_input_tokens": 0},
            },
            "modelUsage": {
                "claude-opus-4-6": {
                    "inputTokens": 1000,
                    "outputTokens": 900,
                    "cacheReadInputTokens": 5000,
                    "cacheCreationInputTokens": 2000,
                    "cacheCreation1hInputTokens": 500,
                }
            },
        }
        out4 = parse_usage.parse_log("claude-code", json.dumps(payload_single_mu_1h))
        self.assertIsNone(out4["usage"]["cache_write"])

    def test_claude_multimodel_and_explicit_zero_cache_write(self):
        payload = {
            "type": "result",
            "usage": {
                "input_tokens": 100,
                "cache_creation": {"ephemeral_5m_input_tokens": 50, "ephemeral_1h_input_tokens": 20},
            },
            "modelUsage": {
                "claude-opus-4-6": {
                    "inputTokens": 100,
                    "outputTokens": 200,
                    "cacheReadInputTokens": 300,
                    "cacheCreationInputTokens": 70,
                },
                "claude-haiku-4-5": {
                    "inputTokens": 10,
                    "outputTokens": 20,
                    "cacheReadInputTokens": 30,
                    "cacheCreationInputTokens": 0,
                },
            },
        }
        out = parse_usage.parse_log("claude-code", json.dumps(payload))
        self.assertEqual(out["model"], "claude-opus-4-6")
        self.assertEqual(out["usage"]["input"], 110)
        self.assertEqual(out["usage"]["cache_read"], 330)
        self.assertIsNone(out["usage"]["cache_write"])
        self.assertEqual(out["usage"]["output"], 220)
        self.assertTrue(any("多个模型" in n for n in out["notes"]))

        payload_zero = {
            "type": "result",
            "usage": {
                "input_tokens": 100,
                "cache_read_input_tokens": 200,
                "cache_creation_input_tokens": 0,
                "output_tokens": 50,
            },
        }
        out_z = parse_usage.parse_log("claude-code", json.dumps(payload_zero))
        self.assertEqual(out_z["usage"]["cache_write"], 0)

    # 2. Codex CLI
    def test_codex_multiturn_inclusive_subtract_and_no_reasoning_double_count(self):
        lines = [
            json.dumps({"type": "thread.started", "model": "gpt-5.4"}),
            json.dumps({"type": "item.completed", "usage": {"input_tokens": 99999}}),
            json.dumps({
                "type": "turn.completed",
                "turn_id": "t1",
                "usage": {
                    "input_tokens": 24763,
                    "cached_input_tokens": 24448,
                    "output_tokens": 122,
                    "reasoning_output_tokens": 80,
                },
            }),
            json.dumps({
                "type": "turn.completed",
                "turn_id": "t1",
                "usage": {
                    "input_tokens": 24763,
                    "cached_input_tokens": 24448,
                    "output_tokens": 122,
                    "reasoning_output_tokens": 80,
                },
            }),
            json.dumps({
                "type": "turn.completed",
                "turn_id": "t2",
                "usage": {
                    "input_tokens": 10000,
                    "cached_input_tokens": 8000,
                    "output_tokens": 500,
                    "reasoning_output_tokens": 300,
                },
            }),
        ]
        out = parse_usage.parse_log("codex", "\n".join(lines))
        self.assertEqual(out["harness"], "codex-cli")
        self.assertEqual(out["model"], "gpt-5.4")
        self.assertEqual(
            out["usage"],
            {"input": 315 + 2000, "cache_read": 24448 + 8000, "cache_write": 0, "output": 122 + 500},
        )
        self.assertTrue(any("reasoning_output_tokens" in n for n in out["notes"]))

    def test_codex_cache_write_policy_and_model_checks(self):
        # Missing cached_input_tokens -> input & cache_read null
        line = json.dumps({"type": "turn.completed", "usage": {"input_tokens": 5000, "output_tokens": 300}})
        out = parse_usage.parse_log("codex-cli", line)
        self.assertIsNone(out["usage"]["input"])
        self.assertIsNone(out["usage"]["cache_read"])
        self.assertEqual(out["usage"]["cache_write"], 0)
        self.assertEqual(out["usage"]["output"], 300)

        # Positive cache_write_input_tokens lacks 5m TTL proof -> subtracted from input, cache_write null + raw in notes
        line_pos_cw = json.dumps({
            "type": "turn.completed",
            "usage": {"input_tokens": 10000, "cached_input_tokens": 6000, "cache_write_input_tokens": 1500, "output_tokens": 400},
        })
        out_cw = parse_usage.parse_log("codex-cli", line_pos_cw)
        self.assertEqual(out_cw["usage"]["input"], 2500)
        self.assertEqual(out_cw["usage"]["cache_read"], 6000)
        self.assertIsNone(out_cw["usage"]["cache_write"])
        self.assertTrue(any("1500" in n for n in out_cw["notes"]))

        # Anthropic model without cache_write_input_tokens -> both cache_write and input null
        line_no_cw = json.dumps({
            "type": "turn.completed",
            "usage": {"input_tokens": 10000, "cached_input_tokens": 6000, "output_tokens": 400},
        })
        out_anth = parse_usage.parse_log("codex-cli", line_no_cw, model_hint="claude-opus-5.5")
        self.assertIsNone(out_anth["usage"]["cache_write"])
        self.assertIsNone(out_anth["usage"]["input"])

        # Unknown non-None model (and studio3-pro MUST NOT match 'o3'!) -> cache_write null
        out_unk = parse_usage.parse_log("codex-cli", line_no_cw, model_hint="studio3-pro")
        self.assertIsNone(out_unk["usage"]["cache_write"])
        self.assertEqual(out_unk["usage"]["input"], 4000)

    def test_codex_underflow_and_partial_cache_write(self):
        lines = [
            json.dumps({
                "type": "turn.completed",
                "usage": {"input_tokens": 500, "cached_input_tokens": 1000, "output_tokens": 50},
            }),
        ]
        out = parse_usage.parse_log("codex-cli", "\n".join(lines))
        self.assertIsNone(out["usage"]["input"])

        lines_partial_cw = [
            json.dumps({
                "type": "turn.completed",
                "usage": {"input_tokens": 1000, "cached_input_tokens": 400, "cache_write_input_tokens": 100, "output_tokens": 50},
            }),
            json.dumps({
                "type": "turn.completed",
                "usage": {"input_tokens": 1000, "cached_input_tokens": 400, "output_tokens": 50},
            }),
        ]
        out2 = parse_usage.parse_log("codex-cli", "\n".join(lines_partial_cw))
        self.assertIsNone(out2["usage"]["cache_write"])
        self.assertIsNone(out2["usage"]["input"])

    # 3. Gemini CLI
    def test_gemini_json_adds_thoughts_and_does_not_resubtract_input(self):
        payload = {
            "session_id": "abc",
            "stats": {
                "models": {
                    "gemini-3.1-pro-preview": {
                        "tokens": {
                            "input": 3200,
                            "prompt": 12000,
                            "candidates": 2100,
                            "total": 15640,
                            "cached": 8800,
                            "thoughts": 1500,
                            "tool": 40,
                        }
                    }
                }
            },
        }
        out = parse_usage.parse_log("gemini", json.dumps(payload))
        self.assertEqual(out["harness"], "gemini-cli")
        self.assertEqual(out["model"], "gemini-3.1-pro-preview")
        self.assertEqual(
            out["usage"],
            {"input": 3240, "cache_read": 8800, "cache_write": 0, "output": 3600},
        )
        self.assertTrue(any("tokens.tool" in n for n in out["notes"]))

    def test_gemini_non_dict_bucket_guarded_and_stream_json_flagged(self):
        payload_bad_bucket = {
            "stats": {
                "models": {
                    "gemini-4-neon": {"tokens": {"input": 1000, "cached": 2000, "candidates": 300, "thoughts": 100, "total": 3400}},
                    "broken-model": "not-a-dict",
                }
            }
        }
        out = parse_usage.parse_log("gemini-cli", json.dumps(payload_bad_bucket))
        self.assertEqual(out["model"], "gemini-4-neon")
        self.assertIsNone(out["usage"]["input"])

        lines = [
            json.dumps({"type": "message", "content": "hi"}),
            json.dumps({
                "type": "result",
                "stats": {"input_tokens": 12000, "input": 3200, "output_tokens": 2100, "cached": 8800, "total_tokens": 14100},
            }),
        ]
        out_s = parse_usage.parse_log("gemini-cli", "\n".join(lines))
        self.assertEqual(out_s["usage"]["input"], 3200)
        self.assertEqual(out_s["usage"]["cache_read"], 8800)
        self.assertEqual(out_s["usage"]["cache_write"], 0)
        self.assertIsNone(out_s["usage"]["output"])
        self.assertTrue(any("stream-json" in n for n in out_s["notes"]))

    def test_gemini_fallback_prompt_minus_cached_and_missing_thoughts(self):
        payload = {
            "stats": {
                "models": {
                    "gemini-4-neon": {
                        "tokens": {"prompt": 10000, "cached": 7500, "candidates": 900}
                    }
                }
            }
        }
        out = parse_usage.parse_log("gemini-cli", json.dumps(payload))
        self.assertEqual(out["usage"]["input"], 2500)
        self.assertEqual(out["usage"]["cache_read"], 7500)
        self.assertIsNone(out["usage"]["output"])

    # 4. AGY CLI
    def test_agy_json_inclusive_subtract_and_model_cache_write_policy(self):
        payload = {
            "conversation_id": "055a398f",
            "status": "SUCCESS",
            "usage": {
                "input_tokens": 10415,
                "output_tokens": 657,
                "thinking_tokens": 616,
                "cache_read_tokens": 8113,
                "total_tokens": 11072,
            },
        }
        out_gemini = parse_usage.parse_log("agy", json.dumps(payload), model_hint="gemini-4-neon")
        self.assertEqual(out_gemini["harness"], "agy-cli")
        self.assertEqual(
            out_gemini["usage"],
            {"input": 2302, "cache_read": 8113, "cache_write": 0, "output": 657},
        )

        out_no_model = parse_usage.parse_log("agy-cli", json.dumps(payload))
        self.assertIsNone(out_no_model["usage"]["cache_write"])
        self.assertEqual(out_no_model["usage"]["input"], 2302)

        # Anthropic model without cache_write field -> BOTH cache_write and input null
        out_claude = parse_usage.parse_log("agy-cli", json.dumps(payload), model_hint="claude-opus-5.5")
        self.assertIsNone(out_claude["usage"]["cache_write"])
        self.assertIsNone(out_claude["usage"]["input"])

    def test_agy_stream_json_requires_result_and_ignores_step_updates(self):
        lines = [
            json.dumps({"event": "step_update", "usage": {"input_tokens": 4000, "output_tokens": 200, "cache_read_tokens": 1000}}),
            json.dumps({
                "event": "result",
                "result": {
                    "status": "SUCCESS",
                    "model": "gemini-4-carbon",
                    "usage": {
                        "input_tokens": 9000,
                        "output_tokens": 500,
                        "thinking_tokens": 300,
                        "cache_read_tokens": 6000,
                        "total_tokens": 9500,
                    },
                },
            }),
        ]
        out = parse_usage.parse_log("agy", "\n".join(lines))
        self.assertEqual(
            out["usage"],
            {"input": 3000, "cache_read": 6000, "cache_write": 0, "output": 500},
        )

        # Stream-json with ONLY step_update (missing event=='result') must raise ValueError
        only_step = json.dumps({"event": "step_update", "usage": {"input_tokens": 4000, "output_tokens": 200, "cache_read_tokens": 1000}})
        with self.assertRaises(ValueError):
            parse_usage.parse_log("agy-cli", only_step)

    # 5. OpenCode
    def test_opencode_jsonl_dedup_unverified_positive_cw_and_invalid_part(self):
        lines = [
            json.dumps({
                "type": "step_finish",
                "part": {
                    "id": "prt_1",
                    "type": "step-finish",
                    "tokens": {"total": 12450, "input": 1200, "output": 450, "reasoning": 800, "cache": {"read": 10000, "write": 0}},
                },
            }),
            json.dumps({
                "type": "step_finish",
                "part": {
                    "id": "prt_1",
                    "type": "step-finish",
                    "tokens": {"total": 12550, "input": 1200, "output": 550, "reasoning": 800, "cache": {"read": 10000, "write": 0}},
                },
            }),
            json.dumps({
                "type": "step_finish",
                "part": {
                    "id": "prt_2",
                    "type": "step-finish",
                    "tokens": {"total": 5000, "input": 300, "output": 200, "reasoning": 100, "cache": {"read": 4000, "write": 400}},
                },
            }),
        ]
        out = parse_usage.parse_log("opencode", "\n".join(lines))
        self.assertEqual(out["harness"], "opencode")
        # Positive cache.write in OpenCode lacks 5m/1h proof -> null + raw 400 in notes
        self.assertEqual(
            out["usage"],
            {"input": 1500, "cache_read": 14000, "cache_write": None, "output": 550 + 800 + 200 + 100},
        )
        self.assertTrue(any("400" in n for n in out["notes"]))

        # step_finish with missing/non-dict part invalidates usage (never silently dropped)
        bad_part = "\n".join([
            lines[1],
            json.dumps({"type": "step_finish", "part": None}),
        ])
        out_bad = parse_usage.parse_log("opencode", bad_part)
        self.assertEqual(
            out_bad["usage"],
            {"input": None, "cache_read": None, "cache_write": None, "output": None},
        )

    def test_opencode_export_uses_parts_not_info_tokens_and_keeps_zero_cw(self):
        export_doc = {
            "messages": [
                {
                    "info": {
                        "modelID": "gpt-5.4",
                        "tokens": {"input": 999999, "output": 999999, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                    },
                    "parts": [
                        {"id": "p1", "type": "step-finish", "tokens": {"input": 400, "output": 100, "reasoning": 50, "cache": {"read": 2000, "write": 0}}},
                        {"id": "p2", "type": "step-finish", "tokens": {"input": 250, "output": 80, "reasoning": 20, "cache": {"read": 3000, "write": 0}}},
                    ],
                }
            ]
        }
        out = parse_usage.parse_log("opencode", json.dumps(export_doc))
        self.assertEqual(out["model"], "gpt-5.4")
        self.assertEqual(
            out["usage"],
            {"input": 650, "cache_read": 5000, "cache_write": 0, "output": 250},
        )

    # 6. Devin CLI
    def test_devin_atif_final_metrics_subtracts_raw_cw_and_nulls_unverified_ttl(self):
        atif = {
            "schema_version": "ATIF-v1.7",
            "agent": {"name": "devin", "version": "3000.16.16", "model_name": "claude-opus-4-6"},
            "steps": [
                {"step_id": 1, "source": "user"},
                {
                    "step_id": 2,
                    "source": "agent",
                    "metrics": {
                        "prompt_tokens": 12000,
                        "completion_tokens": 850,
                        "cached_tokens": 9500,
                        "extra": {"cache_creation_input_tokens": 1500},
                    },
                },
                {
                    "step_id": 3,
                    "source": "agent",
                    "metrics": {
                        "prompt_tokens": 12000,
                        "completion_tokens": 850,
                        "cached_tokens": 9500,
                        "extra": {"cache_creation_input_tokens": 500},
                    },
                },
            ],
            "final_metrics": {
                "total_prompt_tokens": 24000,
                "total_completion_tokens": 1700,
                "total_cached_tokens": 19000,
            },
        }
        out = parse_usage.parse_log("devin", json.dumps(atif))
        self.assertEqual(out["harness"], "devin-cli")
        self.assertEqual(out["model"], "claude-opus-4-6")
        # Raw 2000 subtracted from input, but cache_write -> null due to unproven 5m/1h TTL (raw 2000 in notes)
        self.assertEqual(
            out["usage"],
            {"input": 3000, "cache_read": 19000, "cache_write": None, "output": 1700},
        )
        self.assertTrue(any("2000" in n for n in out["notes"]))

    def test_devin_atif_missing_agent_metrics_partial_cw_and_step_underflow(self):
        # Missing metrics on an agent step during step-fallback -> null
        atif_missing_agent = {
            "agent": {"model_name": "gpt-5.4"},
            "steps": [
                {"step_id": 1, "source": "agent", "metrics": {"prompt_tokens": 5000, "completion_tokens": 300, "cached_tokens": 4000}},
                {"step_id": 2, "source": "agent"},
            ],
        }
        out_ma = parse_usage.parse_log("devin-cli", json.dumps(atif_missing_agent))
        self.assertIsNone(out_ma["usage"]["input"])
        self.assertIsNone(out_ma["usage"]["output"])

        # Partial step cache_creation_input_tokens -> cache_write & input null
        atif_partial_cw = {
            "agent": {"model_name": "claude-opus-4-6"},
            "steps": [
                {"step_id": 1, "source": "agent", "metrics": {"prompt_tokens": 5000, "completion_tokens": 200, "cached_tokens": 3000, "extra": {"cache_creation_input_tokens": 500}}},
                {"step_id": 2, "source": "agent", "metrics": {"prompt_tokens": 5000, "completion_tokens": 200, "cached_tokens": 3000}},
            ],
            "final_metrics": {"total_prompt_tokens": 10000, "total_completion_tokens": 400, "total_cached_tokens": 6000},
        }
        out_pcw = parse_usage.parse_log("devin-cli", json.dumps(atif_partial_cw))
        self.assertIsNone(out_pcw["usage"]["cache_write"])
        self.assertIsNone(out_pcw["usage"]["input"])

        # Per-step underflow caught even when summed totals look positive
        atif_step_underflow = {
            "agent": {"model_name": "gpt-5.4"},
            "steps": [
                {"step_id": 1, "source": "agent", "metrics": {"prompt_tokens": 1000, "completion_tokens": 100, "cached_tokens": 1500}},
                {"step_id": 2, "source": "agent", "metrics": {"prompt_tokens": 5000, "completion_tokens": 100, "cached_tokens": 1000}},
            ],
            "final_metrics": {"total_prompt_tokens": 6000, "total_completion_tokens": 200, "total_cached_tokens": 2500},
        }
        out_uf = parse_usage.parse_log("devin-cli", json.dumps(atif_step_underflow))
        self.assertIsNone(out_uf["usage"]["input"])

        # OpenAI model without extra.cache_creation_input_tokens -> cache_write = 0
        atif_gpt = {
            "agent": {"model_name": "gpt-5.4"},
            "steps": [{"step_id": 1, "source": "agent", "metrics": {"prompt_tokens": 8000, "completion_tokens": 400, "cached_tokens": 6000}}],
        }
        out_gpt = parse_usage.parse_log("devin-cli", json.dumps(atif_gpt))
        self.assertEqual(
            out_gpt["usage"],
            {"input": 2000, "cache_read": 6000, "cache_write": 0, "output": 400},
        )

    # 7. Qwen Code
    def test_qwen_json_array_uses_stats_models_with_thoughts_and_cached_fallback(self):
        arr = [
            {"type": "system", "subtype": "session_start", "model": "qwen3.8-max"},
            {"type": "assistant", "message": {"usage": {"input_tokens": 9999, "output_tokens": 999}}},
            {
                "type": "result",
                "subtype": "success",
                "usage": {
                    "input_tokens": 68400,
                    "output_tokens": 3120,
                    "cache_read_input_tokens": 51200,
                    "total_tokens": 74980,
                },
                "stats": {
                    "models": {
                        "qwen3.8-max": {
                            "tokens": {
                                "prompt": 68400,
                                "candidates": 3120,
                                "thoughts": 3460,
                                "cached": 51200,
                                "total": 74980,
                            }
                        }
                    }
                },
            },
        ]
        out = parse_usage.parse_log("qwen", json.dumps(arr))
        self.assertEqual(out["harness"], "qwen-code")
        self.assertEqual(out["model"], "qwen3.8-max")
        self.assertEqual(
            out["usage"],
            {"input": 68400 - 51200, "cache_read": 51200, "cache_write": 0, "output": 3120 + 3460},
        )

        # stats.models omits cached -> per-field fallback to result.usage.cache_read_input_tokens
        arr_fb = [{
            "type": "result",
            "usage": {"input_tokens": 10000, "cache_read_input_tokens": 7000, "output_tokens": 500},
            "stats": {
                "models": {
                    "qwen3.8-max": {"tokens": {"prompt": 10000, "candidates": 500, "thoughts": 250}}
                }
            },
        }]
        out_fb = parse_usage.parse_log("qwen-code", json.dumps(arr_fb))
        self.assertEqual(
            out_fb["usage"],
            {"input": 3000, "cache_read": 7000, "cache_write": 0, "output": 750},
        )

    def test_qwen_stream_fallback_nulls_output_and_handles_anthropic_writes(self):
        # result.usage-only fallback (no stats.models) -> output MUST be null (cannot prove 0 thoughts)
        stream = json.dumps({
            "type": "result",
            "usage": {"input_tokens": 10000, "cache_read_input_tokens": 8000, "output_tokens": 600},
        })
        out = parse_usage.parse_log("qwen-code", stream, model_hint="qwen3.8-max")
        self.assertEqual(out["usage"], {"input": 2000, "cache_read": 8000, "cache_write": 0, "output": None})
        self.assertTrue(any("thoughts" in n for n in out["notes"]))

        # Anthropic model on result.usage fallback without cache_creation_input_tokens -> input & cache_write null
        out_anth_missing = parse_usage.parse_log("qwen-code", stream, model_hint="claude-opus-5.5")
        self.assertIsNone(out_anth_missing["usage"]["input"])
        self.assertIsNone(out_anth_missing["usage"]["cache_write"])
        self.assertIsNone(out_anth_missing["usage"]["output"])

        # Anthropic model on result.usage fallback WITH cache_creation_input_tokens -> subtracts known write
        stream_anth_cw = json.dumps({
            "type": "result",
            "usage": {
                "input_tokens": 10000,
                "cache_read_input_tokens": 6000,
                "cache_creation_input_tokens": 1500,
                "output_tokens": 600,
            },
        })
        out_anth_cw = parse_usage.parse_log("qwen-code", stream_anth_cw, model_hint="claude-opus-5.5")
        self.assertEqual(out_anth_cw["usage"]["input"], 2500)
        self.assertIsNone(out_anth_cw["usage"]["cache_write"])
        self.assertIsNone(out_anth_cw["usage"]["output"])

        # Per-model underflow caught before summing in stats.models
        arr_uf = [{
            "type": "result",
            "stats": {
                "models": {
                    "qwen3.8-max": {"tokens": {"prompt": 1000, "cached": 1500, "candidates": 100, "thoughts": 0, "total": 1100}},
                    "qwen3.7-plus": {"tokens": {"prompt": 5000, "cached": 1000, "candidates": 100, "thoughts": 0, "total": 5100}},
                }
            },
        }]
        out_uf = parse_usage.parse_log("qwen-code", json.dumps(arr_uf))
        self.assertIsNone(out_uf["usage"]["input"])

    # 8. Factory Droid CLI
    def test_droid_json_unverified_cw_and_verified_5m_vs_1h(self):
        # Missing cache_creation 5m/1h breakdown -> positive cache_write defaults to null + raw in notes
        payload = {
            "type": "result",
            "usage": {
                "input_tokens": 4,
                "output_tokens": 18,
                "cache_read_input_tokens": 13528,
                "cache_creation_input_tokens": 17913,
                "factory_credits": 36947,
                "ttft_ms": 2609,
            },
        }
        out = parse_usage.parse_log("droid", json.dumps(payload))
        self.assertEqual(out["harness"], "factory-droid")
        self.assertEqual(
            out["usage"],
            {"input": 4, "cache_read": 13528, "cache_write": None, "output": 18},
        )
        self.assertTrue(any("17913" in n for n in out["notes"]))

        # Explicit 5m breakdown (ephemeral_1h == 0) keeps numeric cache_write
        stream_5m = "\n".join([
            json.dumps({"type": "init", "model": "claude-opus-5.5"}),
            json.dumps({
                "type": "completion",
                "usage": {
                    "input_tokens": 100,
                    "output_tokens": 250,
                    "cache_read_input_tokens": 5000,
                    "cache_creation_input_tokens": 4000,
                    "cache_creation": {"ephemeral_5m_input_tokens": 4000, "ephemeral_1h_input_tokens": 0},
                },
            }),
        ])
        out2 = parse_usage.parse_log("factory-droid", stream_5m)
        self.assertEqual(out2["model"], "claude-opus-5.5")
        self.assertEqual(out2["usage"]["cache_write"], 4000)

    # 9. Amp CLI
    def test_amp_stream_json_dedup_missing_usage_and_result_usage(self):
        lines_no_res_usage = [
            json.dumps({
                "type": "assistant",
                "message": {
                    "id": "m1",
                    "model": "claude-opus-5.5",
                    "usage": {
                        "input_tokens": 7,
                        "cache_creation_input_tokens": 133,
                        "cache_read_input_tokens": 13150,
                        "cache_creation": {"ephemeral_5m_input_tokens": 133, "ephemeral_1h_input_tokens": 0},
                        "output_tokens": 99,
                    },
                },
            }),
            json.dumps({
                "type": "assistant",
                "message": {
                    "id": "m1",
                    "model": "claude-opus-5.5",
                    "usage": {
                        "input_tokens": 7,
                        "cache_creation_input_tokens": 133,
                        "cache_read_input_tokens": 13150,
                        "cache_creation": {"ephemeral_5m_input_tokens": 133, "ephemeral_1h_input_tokens": 0},
                        "output_tokens": 105,
                    },
                },
            }),
            json.dumps({
                "type": "assistant",
                "message": {
                    "id": "m2",
                    "model": "claude-opus-5.5",
                    "usage": {
                        "input_tokens": 20,
                        "cache_creation_input_tokens": 0,
                        "cache_read_input_tokens": 13200,
                        "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 0},
                        "output_tokens": 400,
                    },
                },
            }),
            json.dumps({"type": "result", "subtype": "success", "num_turns": 2}),
        ]
        out = parse_usage.parse_log("amp", "\n".join(lines_no_res_usage))
        self.assertEqual(out["harness"], "amp-cli")
        self.assertEqual(out["model"], "claude-opus-5.5")
        self.assertEqual(
            out["usage"],
            {"input": 27, "cache_read": 26350, "cache_write": 133, "output": 505},
        )

        # Missing message.usage on a deduped assistant turn -> entire usage null
        lines_missing_turn_usage = [
            lines_no_res_usage[1],
            json.dumps({"type": "assistant", "message": {"id": "m2", "model": "claude-opus-5.5"}}),
            json.dumps({"type": "result", "subtype": "success"}),
        ]
        out_missing = parse_usage.parse_log("amp-cli", "\n".join(lines_missing_turn_usage))
        self.assertEqual(
            out_missing["usage"],
            {"input": None, "cache_read": None, "cache_write": None, "output": None},
        )

        # When result carries usage, ignore assistant events completely
        lines_with_res_usage = [
            lines_no_res_usage[0],
            json.dumps({
                "type": "result",
                "usage": {
                    "input_tokens": 50,
                    "cache_read_input_tokens": 30000,
                    "cache_creation_input_tokens": 500,
                    "cache_creation": {"ephemeral_5m_input_tokens": 200, "ephemeral_1h_input_tokens": 300},
                    "output_tokens": 700,
                },
            }),
        ]
        out2 = parse_usage.parse_log("amp-cli", "\n".join(lines_with_res_usage))
        self.assertEqual(out2["usage"], {"input": 50, "cache_read": 30000, "cache_write": None, "output": 700})

    # 10. GitHub Copilot CLI
    def test_copilot_shutdown_preferred_subtracts_cw_and_nulls_unverified_ttl(self):
        lines = [
            json.dumps({
                "type": "assistant.usage",
                "data": {
                    "apiCallId": "c1",
                    "model": "claude-opus-5.5",
                    "inputTokens": 32000,
                    "outputTokens": 1400,
                    "reasoningTokens": 600,
                    "cacheReadTokens": 28000,
                    "cacheWriteTokens": 3200,
                },
            }),
            json.dumps({
                "type": "session.shutdown",
                "data": {
                    "currentModel": "claude-opus-5.5",
                    "modelMetrics": {
                        "claude-opus-5.5": {
                            "usage": {
                                "inputTokens": 98500,
                                "outputTokens": 4200,
                                "cacheReadTokens": 84000,
                                "cacheWriteTokens": 12000,
                                "reasoningTokens": 1800,
                            }
                        }
                    },
                },
            }),
        ]
        out = parse_usage.parse_log("copilot", "\n".join(lines))
        self.assertEqual(out["harness"], "copilot-cli")
        self.assertEqual(out["model"], "claude-opus-5.5")
        # 12000 subtracted from input, cache_write -> null (no 5m/1h TTL proof) with 12000 in notes
        self.assertEqual(
            out["usage"],
            {"input": 98500 - 84000 - 12000, "cache_read": 84000, "cache_write": None, "output": 4200},
        )
        self.assertTrue(any("12000" in n for n in out["notes"]))

    def test_copilot_last_shutdown_only_null_bucket_current_model_and_per_entry_math(self):
        # Empty LAST session.shutdown MUST NOT fall back to earlier shutdown
        lines_empty_last = [
            json.dumps({
                "type": "session.shutdown",
                "data": {
                    "currentModel": "gpt-6-astra",
                    "modelMetrics": {"gpt-6-astra": {"usage": {"inputTokens": 5000, "outputTokens": 300, "cacheReadTokens": 4000, "cacheWriteTokens": 0}}},
                },
            }),
            json.dumps({"type": "session.shutdown", "data": {"currentModel": "gpt-6-astra", "modelMetrics": {}}}),
        ]
        out_el = parse_usage.parse_log("copilot-cli", "\n".join(lines_empty_last))
        self.assertEqual(out_el["usage"], {"input": None, "cache_read": None, "cache_write": None, "output": None})

        # Null usage bucket inside modelMetrics MUST invalidate usage (never silently dropped)
        lines_null_bucket = [
            json.dumps({
                "type": "session.shutdown",
                "data": {
                    "currentModel": "gpt-6-astra",
                    "modelMetrics": {
                        "gpt-6-astra": {"usage": {"inputTokens": 5000, "outputTokens": 300, "cacheReadTokens": 4000, "cacheWriteTokens": 0}},
                        "other-model": {"usage": None},
                    },
                },
            })
        ]
        out_nb = parse_usage.parse_log("copilot-cli", "\n".join(lines_null_bucket))
        self.assertEqual(out_nb["model"], "gpt-6-astra")
        self.assertIsNone(out_nb["usage"]["input"])

        # Per-entry net input & underflow check across mixed models
        lines_mixed = [
            json.dumps({
                "type": "assistant.usage",
                "data": {"apiCallId": "c1", "model": "gpt-6-astra", "inputTokens": 5000, "outputTokens": 300, "cacheReadTokens": 4000},
            }),
            json.dumps({
                "type": "assistant.usage",
                "data": {"apiCallId": "c2", "model": "claude-opus-5.5", "inputTokens": 5000, "outputTokens": 200, "cacheReadTokens": 3000},
            }),
        ]
        out_mix = parse_usage.parse_log("copilot-cli", "\n".join(lines_mixed))
        self.assertIsNone(out_mix["usage"]["input"])
        self.assertIsNone(out_mix["usage"]["cache_write"])
        self.assertEqual(out_mix["usage"]["cache_read"], 7000)
        self.assertEqual(out_mix["usage"]["output"], 500)

    # 11. Goose CLI
    def test_goose_json_banner_and_stream_json_verified_5m_write(self):
        # Single JSON preceded by banner line + verified 5m cache_write stays numeric in goose-cli
        doc = {
            "messages": [],
            "metadata": {
                "total_tokens": 64200,
                "input_tokens": 60000,
                "output_tokens": 4200,
                "cache_read_input_tokens": 48000,
                "cache_write_input_tokens": 9500,
            },
        }
        with_banner = "Starting Goose...\n" + json.dumps(doc, indent=2) + "\n"
        out = parse_usage.parse_log("goose", with_banner)
        self.assertEqual(out["harness"], "goose-cli")
        self.assertEqual(
            out["usage"],
            {"input": 60000 - 48000 - 9500, "cache_read": 48000, "cache_write": 9500, "output": 4200},
        )
        self.assertTrue(any("非 JSON" in n for n in out["notes"]))

        stream = "\n".join([
            json.dumps({"type": "message", "content": "working"}),
            json.dumps({
                "type": "complete",
                "input_tokens": 20000,
                "output_tokens": 1500,
                "cache_read_input_tokens": 15000,
            }),
        ])
        out2 = parse_usage.parse_log("goose-cli", stream, model_hint="gpt-5.6-luna")
        self.assertEqual(
            out2["usage"],
            {"input": 5000, "cache_read": 15000, "cache_write": 0, "output": 1500},
        )

        out3 = parse_usage.parse_log("goose-cli", stream, model_hint="claude-opus-5.5")
        self.assertIsNone(out3["usage"]["cache_write"])
        self.assertIsNone(out3["usage"]["input"])

    # 12. Kimi Code CLI
    def test_kimi_wire_jsonl_filters_prediction_and_nulls_unverified_positive_cw(self):
        lines = [
            json.dumps({"type": "step.end", "usage": {"inputOther": 99999, "output": 99999}}),
            json.dumps({
                "type": "usage.record",
                "usageScope": "prediction",
                "model": "k3",
                "usage": {"inputOther": 500, "output": 50, "inputCacheRead": 0, "inputCacheCreation": 0, "source": "remote"},
            }),
            json.dumps({
                "type": "usage.record",
                "usageScope": "session",
                "model": "k3",
                "usage": {"inputOther": 4200, "output": 1850, "inputCacheRead": 36800, "inputCacheCreation": 0, "source": "remote", "cacheReported": True},
            }),
            json.dumps({
                "type": "usage.record",
                "usageScope": "session",
                "model": "k3",
                "usage": {"inputOther": 1800, "output": 650, "inputCacheRead": 40000, "inputCacheCreation": 0, "source": "remote", "cacheReported": True},
            }),
        ]
        out = parse_usage.parse_log("kimi", "\n".join(lines))
        self.assertEqual(out["harness"], "kimi-code")
        self.assertEqual(out["model"], "k3")
        self.assertEqual(
            out["usage"],
            {"input": 6000, "cache_read": 76800, "cache_write": 0, "output": 2500},
        )

        # Positive inputCacheCreation in Kimi -> null + raw value in notes
        pos_cw = json.dumps({
            "type": "usage.record",
            "usageScope": "session",
            "model": "claude-opus-5.5",
            "usage": {"inputOther": 1200, "output": 300, "inputCacheRead": 4000, "inputCacheCreation": 750, "source": "remote", "cacheReported": True},
        })
        out_cw = parse_usage.parse_log("kimi-code", pos_cw)
        self.assertEqual(out_cw["usage"], {"input": 1200, "cache_read": 4000, "cache_write": None, "output": 300})
        self.assertTrue(any("750" in n for n in out_cw["notes"]))

    def test_kimi_estimated_and_stdout_stream_rejection(self):
        est = json.dumps({
            "type": "usage.record",
            "usageScope": "session",
            "model": "k3",
            "usage": {"inputOther": 1000, "output": 500, "inputCacheRead": 0, "inputCacheCreation": 0, "source": "estimated"},
        })
        out = parse_usage.parse_log("kimi-code", est)
        self.assertEqual(
            out["usage"],
            {"input": None, "cache_read": None, "cache_write": None, "output": None},
        )
        self.assertTrue(any("estimated" in n for n in out["notes"]))

        stdout_stream = json.dumps({"role": "meta", "type": "session.resume_hint", "session_id": "ses_123"})
        with self.assertRaises(ValueError) as ctx:
            parse_usage.parse_log("kimi-code", stdout_stream)
        self.assertIn("wire.jsonl", str(ctx.exception))

    # 13. Robustness: Unicode LS, truncated JSON, multi-session, model regex, UTF-16 stdin
    def test_robustness_unicode_ls_truncated_json_and_multisession(self):
        # U+2028 inside JSON string must NOT split JSONL line
        line_u2028 = (
            '{"type":"assistant","text":"line1\u2028line2"}\n'
            '{"type":"turn.completed","usage":{"input_tokens":3000,"cached_input_tokens":2000,"output_tokens":400}}\n'
        )
        out = parse_usage.parse_log("codex", line_u2028)
        self.assertEqual(out["usage"], {"input": 1000, "cache_read": 2000, "cache_write": 0, "output": 400})

        # Truncated JSON line starting with '{' MUST raise ValueError (not silently skipped)
        truncated = (
            '{"type":"turn.completed","usage":{"input_tokens":3000,"cached_input_tokens":2000,"output_tokens":400}}\n'
            '{"type":"turn.completed","usage":{"input_tokens":1000\n'
        )
        with self.assertRaises(ValueError) as ctx:
            parse_usage.parse_log("codex", truncated)
        self.assertIn("损坏或截断", str(ctx.exception))

        # Multiple distinct session IDs in one log MUST raise ValueError
        multi_session = "\n".join([
            json.dumps({"type": "turn.completed", "session_id": "ses_a", "usage": {"input_tokens": 1000, "cached_input_tokens": 500, "output_tokens": 100}}),
            json.dumps({"type": "turn.completed", "session_id": "ses_b", "usage": {"input_tokens": 1000, "cached_input_tokens": 500, "output_tokens": 100}}),
        ])
        with self.assertRaises(ValueError) as ctx2:
            parse_usage.parse_log("codex", multi_session)
        self.assertIn("多个不同会话", str(ctx2.exception))

        # Boundary regex: studio3-pro must NOT match o3; openai/o3-mini MUST match
        self.assertFalse(parse_usage._is_no_cache_write_model("studio3-pro"))
        self.assertTrue(parse_usage._is_no_cache_write_model("openai/o3-mini"))
        self.assertTrue(parse_usage._is_no_cache_write_model("o3"))
        self.assertFalse(parse_usage._is_no_cache_write_model("anthropic/claude-opus-5.5"))

    def test_cli_list_stdin_utf16_and_error_handling(self):
        proc_list = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "--list"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        for name in (
            "claude-code", "codex-cli", "gemini-cli", "agy-cli", "opencode", "devin-cli",
            "qwen-code", "factory-droid", "amp-cli", "copilot-cli", "goose-cli", "kimi-code",
        ):
            self.assertIn(name, proc_list.stdout)

        # UTF-16LE BOM over binary stdin '-'
        sample_utf16_bytes = (
            "non-json banner line\n"
            + json.dumps({
                "type": "turn.completed",
                "usage": {"input_tokens": 3000, "cached_input_tokens": 2000, "output_tokens": 400},
            })
            + "\n"
        ).encode("utf-16")
        proc_stdin = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "--harness", "codex", "-"],
            input=sample_utf16_bytes,
            capture_output=True,
            check=True,
        )
        parsed = json.loads(proc_stdin.stdout.decode("utf-8"))
        self.assertEqual(parsed["usage"], {"input": 1000, "cache_read": 2000, "cache_write": 0, "output": 400})
        self.assertTrue(any("非 JSON" in n for n in parsed["notes"]))

        with tempfile.TemporaryDirectory() as tmp:
            utf16_path = Path(tmp) / "utf16.json"
            utf16_path.write_bytes(
                json.dumps({
                    "type": "result",
                    "usage": {"input_tokens": 100, "cache_read_input_tokens": 200, "cache_creation_input_tokens": 0, "output_tokens": 50},
                }).encode("utf-16")
            )
            proc_file = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "--harness", "claude-code", str(utf16_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True,
            )
            self.assertEqual(json.loads(proc_file.stdout)["usage"]["input"], 100)

        proc_bad_harness = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "--harness", "nonexistent-cli", "-"],
            input="{}",
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertNotEqual(proc_bad_harness.returncode, 0)
        self.assertIn("不支持的 harness", proc_bad_harness.stderr)

        proc_missing = subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "--harness", "codex", "no_such_file_12345.jsonl"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertNotEqual(proc_missing.returncode, 0)


if __name__ == "__main__":
    unittest.main()
