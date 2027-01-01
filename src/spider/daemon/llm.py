"""LLM / AI API traffic detector, streaming SSE reassembler, token/cost estimator, and VCR mock builder."""

from __future__ import annotations

import json
from typing import Any

from .analysis import parse_sse_events

# Rough USD per 1M tokens (input, output) for common models — explicitly labeled as estimates
_MODEL_PRICING_PER_M: dict[str, tuple[float, float]] = {
    "gpt-4o": (2.5, 10.0),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1": (2.0, 8.0),
    "gpt-4.1-mini": (0.40, 1.60),
    "o3": (2.0, 8.0),
    "o4-mini": (1.1, 4.4),
    "claude-3-7-sonnet": (3.0, 15.0),
    "claude-3-5-sonnet": (3.0, 15.0),
    "claude-sonnet-4": (3.0, 15.0),
    "claude-opus-4": (15.0, 75.0),
    "claude-3-5-haiku": (0.8, 4.0),
    "gemini-2.5-pro": (1.25, 10.0),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.0-flash": (0.10, 0.40),
    "deepseek-chat": (0.27, 1.10),
    "deepseek-reasoner": (0.55, 2.19),
}


def estimate_cost_usd(model: str | None, input_tokens: int | None, output_tokens: int | None) -> float | None:
    if not model or (input_tokens is None and output_tokens is None):
        return None
    ml = model.lower()
    for prefix, (in_p, out_p) in _MODEL_PRICING_PER_M.items():
        if prefix in ml:
            cost = ((input_tokens or 0) * in_p + (output_tokens or 0) * out_p) / 1_000_000.0
            return round(cost, 6)
    return None


def _detect_provider(host: str, path: str, req_doc: dict[str, Any] | None) -> str | None:
    h = (host or "").lower()
    p = (path or "").lower()
    if "/v1/messages" in p or "anthropic.com" in h:
        if req_doc and ("messages" in req_doc or "model" in req_doc):
            return "anthropic"
    if ":generatecontent" in p or ":streamgeneratecontent" in p or "generativelanguage.googleapis.com" in h:
        return "gemini"
    if "/chat/completions" in p:
        if "deepseek" in h:
            return "deepseek"
        if "openai.com" in h or "azure.com" in h:
            return "openai"
        return "openai-compatible"
    if "/v1/responses" in p or p.endswith("/responses"):
        if req_doc and ("input" in req_doc or "model" in req_doc):
            return "openai"
    if "/api/chat" in p and req_doc and "model" in req_doc and "messages" in req_doc:
        return "ollama"
    return None


def _extract_text_from_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                t = item.get("type")
                if t in ("text", "input_text", "output_text") and isinstance(item.get("text"), str):
                    parts.append(item["text"])
                elif t == "thinking" and isinstance(item.get("thinking"), str):
                    parts.append(f"[thinking] {item['thinking']}")
                elif t == "tool_use":
                    parts.append(f"[tool_use:{item.get('name')}] {json.dumps(item.get('input'), ensure_ascii=False)}")
                elif t == "tool_result":
                    parts.append(f"[tool_result] {_extract_text_from_content(item.get('content'))}")
                elif t == "image_url":
                    parts.append("[image]")
        return "\n".join(parts)
    return ""


def _parse_openai_request(req_doc: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]], list[str]]:
    system_prompts: list[str] = []
    messages: list[dict[str, Any]] = []
    tools: list[str] = []

    for t in req_doc.get("tools") or []:
        if isinstance(t, dict):
            fn = t.get("function") if isinstance(t.get("function"), dict) else t
            if fn.get("name"):
                tools.append(str(fn["name"]))

    if isinstance(req_doc.get("instructions"), str) and req_doc["instructions"]:
        system_prompts.append(req_doc["instructions"])

    raw_msgs = req_doc.get("messages")
    if isinstance(raw_msgs, list):
        for m in raw_msgs:
            if not isinstance(m, dict):
                continue
            role = str(m.get("role") or "user")
            text = _extract_text_from_content(m.get("content"))
            if role in ("system", "developer"):
                if text:
                    system_prompts.append(text)
            else:
                entry: dict[str, Any] = {"role": role, "content": text}
                if m.get("tool_calls"):
                    entry["tool_calls"] = m["tool_calls"]
                if m.get("tool_call_id"):
                    entry["tool_call_id"] = m["tool_call_id"]
                messages.append(entry)
    elif req_doc.get("input") is not None:
        inp = req_doc["input"]
        if isinstance(inp, str):
            messages.append({"role": "user", "content": inp})
        elif isinstance(inp, list):
            for m in inp:
                if isinstance(m, dict):
                    role = str(m.get("role") or "user")
                    messages.append({"role": role, "content": _extract_text_from_content(m.get("content"))})
    return system_prompts, messages, tools


def _parse_anthropic_request(req_doc: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]], list[str]]:
    system_prompts: list[str] = []
    messages: list[dict[str, Any]] = []
    tools: list[str] = []

    sys_val = req_doc.get("system")
    if isinstance(sys_val, str) and sys_val:
        system_prompts.append(sys_val)
    elif isinstance(sys_val, list):
        txt = _extract_text_from_content(sys_val)
        if txt:
            system_prompts.append(txt)

    for t in req_doc.get("tools") or []:
        if isinstance(t, dict) and t.get("name"):
            tools.append(str(t["name"]))

    for m in req_doc.get("messages") or []:
        if not isinstance(m, dict):
            continue
        messages.append(
            {
                "role": str(m.get("role") or "user"),
                "content": _extract_text_from_content(m.get("content")),
            }
        )
    return system_prompts, messages, tools


def _parse_gemini_request(req_doc: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]], list[str]]:
    system_prompts: list[str] = []
    messages: list[dict[str, Any]] = []
    tools: list[str] = []

    si = req_doc.get("systemInstruction") or req_doc.get("system_instruction")
    if isinstance(si, dict):
        parts = [str(p.get("text") or "") for p in (si.get("parts") or []) if isinstance(p, dict) and p.get("text")]
        if parts:
            system_prompts.append("\n".join(parts))

    for t in req_doc.get("tools") or []:
        if isinstance(t, dict):
            for fd in t.get("functionDeclarations") or t.get("function_declarations") or []:
                if isinstance(fd, dict) and fd.get("name"):
                    tools.append(str(fd["name"]))

    for c in req_doc.get("contents") or []:
        if not isinstance(c, dict):
            continue
        role = "assistant" if c.get("role") == "model" else str(c.get("role") or "user")
        parts: list[str] = []
        for p in c.get("parts") or []:
            if isinstance(p, dict):
                if isinstance(p.get("text"), str):
                    parts.append(p["text"])
                elif p.get("functionCall"):
                    fc = p["functionCall"]
                    parts.append(f"[tool_call:{fc.get('name')}] {json.dumps(fc.get('args'), ensure_ascii=False)}")
        messages.append({"role": role, "content": "\n".join(parts)})
    return system_prompts, messages, tools


def _parse_openai_response(resp_raw: bytes, content_type: str | None) -> dict[str, Any]:
    ct = (content_type or "").lower()
    text_chunks: list[str] = []
    thinking_chunks: list[str] = []
    tool_calls_map: dict[int, dict[str, Any]] = {}
    usage: dict[str, Any] = {}
    model: str | None = None
    finish_reason: str | None = None
    is_stream = "event-stream" in ct

    if is_stream:
        events = parse_sse_events(resp_raw, max_events=5000)
        for ev in events:
            doc = ev.get("json")
            if not isinstance(doc, dict):
                continue
            if doc.get("model"):
                model = str(doc["model"])
            if isinstance(doc.get("usage"), dict):
                u = doc["usage"]
                usage = {
                    "input_tokens": u.get("prompt_tokens") or u.get("input_tokens"),
                    "output_tokens": u.get("completion_tokens") or u.get("output_tokens"),
                    "total_tokens": u.get("total_tokens"),
                }
            # OpenAI Responses API streaming
            ev_type = doc.get("type") or ev.get("event")
            if ev_type == "response.output_text.delta" and isinstance(doc.get("delta"), str):
                text_chunks.append(doc["delta"])
            elif ev_type == "response.completed" and isinstance(doc.get("response"), dict):
                r_obj = doc["response"]
                if r_obj.get("model"):
                    model = str(r_obj["model"])
                if isinstance(r_obj.get("usage"), dict):
                    u = r_obj["usage"]
                    usage = {
                        "input_tokens": u.get("input_tokens"),
                        "output_tokens": u.get("output_tokens"),
                        "total_tokens": u.get("total_tokens"),
                    }
            for ch in doc.get("choices") or []:
                if not isinstance(ch, dict):
                    continue
                if ch.get("finish_reason"):
                    finish_reason = str(ch["finish_reason"])
                delta = ch.get("delta") or {}
                if isinstance(delta.get("content"), str):
                    text_chunks.append(delta["content"])
                if isinstance(delta.get("reasoning_content"), str):
                    thinking_chunks.append(delta["reasoning_content"])
                for tc in delta.get("tool_calls") or []:
                    if not isinstance(tc, dict):
                        continue
                    idx = int(tc.get("index", 0))
                    cur = tool_calls_map.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                    if tc.get("id"):
                        cur["id"] = str(tc["id"])
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        cur["name"] += str(fn["name"])
                    if fn.get("arguments"):
                        cur["arguments"] += str(fn["arguments"])
        tool_calls = [tool_calls_map[k] for k in sorted(tool_calls_map)]
    else:
        tool_calls = []
        try:
            doc = json.loads(resp_raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            doc = None
        if isinstance(doc, dict):
            if doc.get("model"):
                model = str(doc["model"])
            if isinstance(doc.get("usage"), dict):
                u = doc["usage"]
                usage = {
                    "input_tokens": u.get("prompt_tokens") or u.get("input_tokens"),
                    "output_tokens": u.get("completion_tokens") or u.get("output_tokens"),
                    "total_tokens": u.get("total_tokens"),
                }
            # Chat completions
            for ch in doc.get("choices") or []:
                if not isinstance(ch, dict):
                    continue
                if ch.get("finish_reason"):
                    finish_reason = str(ch["finish_reason"])
                msg = ch.get("message") or {}
                if isinstance(msg.get("content"), str):
                    text_chunks.append(msg["content"])
                if isinstance(msg.get("reasoning_content"), str):
                    thinking_chunks.append(msg["reasoning_content"])
                for tc in msg.get("tool_calls") or []:
                    if isinstance(tc, dict):
                        fn = tc.get("function") or {}
                        tool_calls.append(
                            {
                                "id": str(tc.get("id") or ""),
                                "name": str(fn.get("name") or ""),
                                "arguments": str(fn.get("arguments") or ""),
                            }
                        )
            # OpenAI Responses API non-streaming
            for out_item in doc.get("output") or []:
                if not isinstance(out_item, dict):
                    continue
                if out_item.get("type") == "message":
                    text_chunks.append(_extract_text_from_content(out_item.get("content")))
                elif out_item.get("type") == "function_call":
                    tool_calls.append(
                        {
                            "id": str(out_item.get("call_id") or out_item.get("id") or ""),
                            "name": str(out_item.get("name") or ""),
                            "arguments": str(out_item.get("arguments") or ""),
                        }
                    )
            # Ollama /api/chat
            if isinstance(doc.get("message"), dict):
                if isinstance(doc["message"].get("content"), str):
                    text_chunks.append(doc["message"]["content"])

    return {
        "model": model,
        "stream": is_stream,
        "assistant_text": "".join(text_chunks),
        "thinking_text": "".join(thinking_chunks),
        "assistant_tool_calls": tool_calls,
        "finish_reason": finish_reason,
        "usage": usage,
    }


def _parse_anthropic_response(resp_raw: bytes, content_type: str | None) -> dict[str, Any]:
    ct = (content_type or "").lower()
    text_chunks: list[str] = []
    thinking_chunks: list[str] = []
    tool_calls_map: dict[int, dict[str, Any]] = {}
    usage: dict[str, Any] = {}
    model: str | None = None
    finish_reason: str | None = None
    is_stream = "event-stream" in ct

    if is_stream:
        events = parse_sse_events(resp_raw, max_events=5000)
        for ev in events:
            doc = ev.get("json")
            if not isinstance(doc, dict):
                continue
            et = doc.get("type") or ev.get("event")
            if et == "message_start" and isinstance(doc.get("message"), dict):
                m = doc["message"]
                if m.get("model"):
                    model = str(m["model"])
                if isinstance(m.get("usage"), dict):
                    usage["input_tokens"] = m["usage"].get("input_tokens")
            elif et == "content_block_start":
                idx = int(doc.get("index", 0))
                cb = doc.get("content_block") or {}
                if cb.get("type") == "tool_use":
                    tool_calls_map[idx] = {
                        "id": str(cb.get("id") or ""),
                        "name": str(cb.get("name") or ""),
                        "arguments": "",
                    }
            elif et == "content_block_delta":
                idx = int(doc.get("index", 0))
                delta = doc.get("delta") or {}
                dt = delta.get("type")
                if dt == "text_delta" and isinstance(delta.get("text"), str):
                    text_chunks.append(delta["text"])
                elif dt == "thinking_delta" and isinstance(delta.get("thinking"), str):
                    thinking_chunks.append(delta["thinking"])
                elif dt == "input_json_delta" and isinstance(delta.get("partial_json"), str):
                    if idx in tool_calls_map:
                        tool_calls_map[idx]["arguments"] += delta["partial_json"]
            elif et == "message_delta":
                d = doc.get("delta") or {}
                if d.get("stop_reason"):
                    finish_reason = str(d["stop_reason"])
                if isinstance(doc.get("usage"), dict):
                    usage["output_tokens"] = doc["usage"].get("output_tokens")
        tool_calls = [tool_calls_map[k] for k in sorted(tool_calls_map)]
    else:
        tool_calls = []
        try:
            doc = json.loads(resp_raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            doc = None
        if isinstance(doc, dict):
            if doc.get("model"):
                model = str(doc["model"])
            if doc.get("stop_reason"):
                finish_reason = str(doc["stop_reason"])
            if isinstance(doc.get("usage"), dict):
                usage = {
                    "input_tokens": doc["usage"].get("input_tokens"),
                    "output_tokens": doc["usage"].get("output_tokens"),
                }
            for blk in doc.get("content") or []:
                if not isinstance(blk, dict):
                    continue
                bt = blk.get("type")
                if bt == "text" and isinstance(blk.get("text"), str):
                    text_chunks.append(blk["text"])
                elif bt == "thinking" and isinstance(blk.get("thinking"), str):
                    thinking_chunks.append(blk["thinking"])
                elif bt == "tool_use":
                    tool_calls.append(
                        {
                            "id": str(blk.get("id") or ""),
                            "name": str(blk.get("name") or ""),
                            "arguments": json.dumps(blk.get("input") or {}, ensure_ascii=False),
                        }
                    )

    if usage.get("input_tokens") is not None and usage.get("output_tokens") is not None:
        usage["total_tokens"] = int(usage["input_tokens"]) + int(usage["output_tokens"])
    return {
        "model": model,
        "stream": is_stream,
        "assistant_text": "".join(text_chunks),
        "thinking_text": "".join(thinking_chunks),
        "assistant_tool_calls": tool_calls,
        "finish_reason": finish_reason,
        "usage": usage,
    }


def _parse_gemini_response(resp_raw: bytes, content_type: str | None) -> dict[str, Any]:
    ct = (content_type or "").lower()
    is_stream = "event-stream" in ct
    docs: list[dict[str, Any]] = []
    if is_stream:
        for ev in parse_sse_events(resp_raw, max_events=5000):
            if isinstance(ev.get("json"), dict):
                docs.append(ev["json"])
    else:
        try:
            parsed = json.loads(resp_raw.decode("utf-8"))
            if isinstance(parsed, dict):
                docs.append(parsed)
            elif isinstance(parsed, list):
                docs.extend(x for x in parsed if isinstance(x, dict))
        except (ValueError, UnicodeDecodeError):
            pass

    text_chunks: list[str] = []
    thinking_chunks: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    usage: dict[str, Any] = {}
    finish_reason: str | None = None
    model: str | None = None

    for doc in docs:
        if doc.get("modelVersion"):
            model = str(doc["modelVersion"])
        um = doc.get("usageMetadata")
        if isinstance(um, dict):
            usage = {
                "input_tokens": um.get("promptTokenCount"),
                "output_tokens": um.get("candidatesTokenCount"),
                "total_tokens": um.get("totalTokenCount"),
            }
        for cand in doc.get("candidates") or []:
            if not isinstance(cand, dict):
                continue
            if cand.get("finishReason"):
                finish_reason = str(cand["finishReason"])
            parts = (cand.get("content") or {}).get("parts") or []
            for p in parts:
                if not isinstance(p, dict):
                    continue
                if isinstance(p.get("text"), str):
                    if p.get("thought"):
                        thinking_chunks.append(p["text"])
                    else:
                        text_chunks.append(p["text"])
                elif p.get("functionCall"):
                    fc = p["functionCall"]
                    tool_calls.append(
                        {
                            "id": "",
                            "name": str(fc.get("name") or ""),
                            "arguments": json.dumps(fc.get("args") or {}, ensure_ascii=False),
                        }
                    )

    return {
        "model": model,
        "stream": is_stream,
        "assistant_text": "".join(text_chunks),
        "thinking_text": "".join(thinking_chunks),
        "assistant_tool_calls": tool_calls,
        "finish_reason": finish_reason,
        "usage": usage,
    }


def parse_llm_flow(
    *,
    host: str,
    path: str,
    req_body: bytes,
    resp_body: bytes,
    resp_content_type: str | None,
) -> dict[str, Any] | None:
    """Detect and parse an LLM API call (OpenAI, Anthropic, Gemini, DeepSeek, Ollama, OpenAI-compatible)."""
    req_doc: dict[str, Any] | None = None
    if req_body:
        try:
            loaded = json.loads(req_body.decode("utf-8"))
            if isinstance(loaded, dict):
                req_doc = loaded
        except (ValueError, UnicodeDecodeError):
            req_doc = None

    provider = _detect_provider(host, path, req_doc)
    if not provider:
        return None

    model = str((req_doc or {}).get("model") or "")
    if provider == "gemini" and not model and "/models/" in path:
        seg = path.split("/models/", 1)[1]
        model = seg.split(":", 1)[0]

    if provider == "anthropic":
        system_prompts, messages, tools = _parse_anthropic_request(req_doc or {})
        resp_info = _parse_anthropic_response(resp_body, resp_content_type)
    elif provider == "gemini":
        system_prompts, messages, tools = _parse_gemini_request(req_doc or {})
        resp_info = _parse_gemini_response(resp_body, resp_content_type)
    else:
        system_prompts, messages, tools = _parse_openai_request(req_doc or {})
        resp_info = _parse_openai_response(resp_body, resp_content_type)

    final_model = resp_info.get("model") or model or "unknown"
    usage = resp_info.get("usage") or {}
    in_tok = usage.get("input_tokens")
    out_tok = usage.get("output_tokens")
    total_tok = usage.get("total_tokens")
    if total_tok is None and in_tok is not None and out_tok is not None:
        total_tok = int(in_tok) + int(out_tok)
        usage["total_tokens"] = total_tok

    cost = estimate_cost_usd(final_model, in_tok, out_tok)

    return {
        "provider": provider,
        "model": final_model,
        "stream": bool(resp_info.get("stream") or (req_doc or {}).get("stream")),
        "system": system_prompts,
        "messages": messages,
        "tools": tools,
        "assistant_text": resp_info.get("assistant_text") or "",
        "thinking_text": resp_info.get("thinking_text") or "",
        "assistant_tool_calls": resp_info.get("assistant_tool_calls") or [],
        "finish_reason": resp_info.get("finish_reason"),
        "usage": usage,
        "estimated_cost_usd": cost,
    }


def summarize_llm_meta(parsed: dict[str, Any] | None) -> dict[str, Any] | None:
    if not parsed:
        return None
    u = parsed.get("usage") or {}
    return {
        "provider": parsed["provider"],
        "model": parsed["model"],
        "stream": bool(parsed.get("stream")),
        "input_tokens": u.get("input_tokens"),
        "output_tokens": u.get("output_tokens"),
        "total_tokens": u.get("total_tokens"),
        "tool_calls": len(parsed.get("assistant_tool_calls") or []),
        "estimated_cost_usd": parsed.get("estimated_cost_usd"),
    }


def build_vcr_rule_from_flow(
    store,
    row,
    *,
    name: str | None = None,
    group: str | None = None,
    ttl: str = "0",
    match_prompt: bool = True,
) -> dict[str, Any]:
    """Build a deterministic VCR replay mock rule from a captured HTTP/LLM flow (supports JSON & SSE streams)."""
    d = dict(row)
    default_port = {"http": 80, "https": 443}.get(d["scheme"])
    hostport = d["host"] + (f":{d['port']}" if d["port"] and d["port"] != default_port else "")
    url = f"{d['scheme']}://{hostport}{d['path']}"

    req_body = store.read_body(row, "req")
    resp_body = store.read_body(row, "resp")
    llm = parse_llm_flow(
        host=d.get("host") or "",
        path=d.get("path") or "",
        req_body=req_body,
        resp_body=resp_body,
        resp_content_type=d.get("content_type"),
    )

    match: dict[str, Any] = {"method": d["method"], "url": url}
    prompt_label = ""
    if llm:
        body_json_match: dict[str, Any] = {}
        try:
            req_doc = json.loads(req_body.decode("utf-8"))
            if isinstance(req_doc, dict) and req_doc.get("model"):
                body_json_match[".model"] = req_doc["model"]
        except (ValueError, UnicodeDecodeError):
            pass
        if body_json_match:
            match["body_json"] = body_json_match
        if match_prompt:
            user_msgs = [m.get("content", "").strip() for m in (llm.get("messages") or []) if m.get("role") == "user" and (m.get("content") or "").strip()]
            if user_msgs:
                last_prompt = user_msgs[-1]
                # Use JSON-encoded inner string so multi-line/escaped characters match raw request body reliably
                encoded_fragment = json.dumps(last_prompt[:140], ensure_ascii=False)[1:-1]
                if encoded_fragment and "*" not in encoded_fragment:
                    match["body_contains"] = encoded_fragment
                elif last_prompt[:140]:
                    match["body_contains"] = last_prompt[:140].replace("*", "")
                prompt_label = f" · {last_prompt[:24]}"

    headers: dict[str, str] = {}
    if d.get("content_type"):
        headers["Content-Type"] = d["content_type"]
    headers["X-Spider-VCR"] = d["id"]

    action: dict[str, Any] = {
        "type": "replace",
        "status": int(d.get("status") or 200),
        "headers": headers,
    }
    try:
        action["body"] = resp_body.decode("utf-8")
    except UnicodeDecodeError:
        import base64

        action["body_b64"] = base64.b64encode(resp_body).decode()

    default_name = f"VCR {llm['model']}{prompt_label} ({d['id']})" if llm else f"VCR {d['path']} ({d['id']})"
    return {
        "name": name or default_name,
        "group": group or ("llm-vcr" if llm else "vcr"),
        "match": match,
        "action": action,
        "ttl": ttl,
        "enabled": True,
    }
