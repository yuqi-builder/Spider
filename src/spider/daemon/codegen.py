"""Multi-language Code Generator & cURL command parser for Compose."""

from __future__ import annotations

import base64
import json
import shlex
from typing import Any
from urllib.parse import urlparse

SKIP_HEADERS = {"host", "content-length", "accept-encoding", "connection", "proxy-connection"}

LANGUAGES: list[dict[str, str]] = [
    {"id": "curl", "label": "cURL"},
    {"id": "python_httpx", "label": "Python (httpx)"},
    {"id": "python_requests", "label": "Python (requests)"},
    {"id": "js_fetch", "label": "JavaScript (fetch)"},
    {"id": "node_axios", "label": "Node.js (axios)"},
    {"id": "go", "label": "Go (net/http)"},
    {"id": "swift", "label": "Swift (URLSession)"},
    {"id": "kotlin", "label": "Kotlin (OkHttp)"},
    {"id": "rust", "label": "Rust (reqwest)"},
    {"id": "http_raw", "label": "Raw HTTP"},
]


def _clean_headers(headers: list[list[str]]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for pair in headers or []:
        if len(pair) != 2:
            continue
        k, v = str(pair[0]), str(pair[1])
        if k.lower() in SKIP_HEADERS:
            continue
        out.append((k, v))
    return out


def _body_text_and_json(body: bytes) -> tuple[str | None, Any, bool]:
    if not body:
        return None, None, False
    try:
        txt = body.decode("utf-8")
    except UnicodeDecodeError:
        return None, None, True
    try:
        return txt, json.loads(txt), False
    except ValueError:
        return txt, None, False


def generate_code(
    lang: str,
    *,
    method: str,
    url: str,
    headers: list[list[str]],
    body: bytes = b"",
    http_version: str = "HTTP/1.1",
) -> str:
    lang = (lang or "curl").lower().replace("-", "_")
    method = (method or "GET").upper()
    hdrs = _clean_headers(headers)
    text, json_obj, is_bin = _body_text_and_json(body)

    if lang == "curl":
        parts = ["curl", "-X", shlex.quote(method), shlex.quote(url)]
        for k, v in hdrs:
            parts.extend(["-H", shlex.quote(f"{k}: {v}")])
        if body:
            if is_bin:
                b64 = base64.b64encode(body).decode()
                parts.extend(["--data-binary", shlex.quote(f"<base64:{b64[:64]}...>")])
            else:
                parts.extend(["--data-raw", shlex.quote(text or "")])
        return " \\\n  ".join(parts)

    if lang == "python_httpx":
        lines = ["import httpx", ""]
        if hdrs:
            lines.append(f"headers = {json.dumps(dict(hdrs), indent=2, ensure_ascii=False)}")
        if json_obj is not None:
            lines.append(f"payload = {json.dumps(json_obj, indent=2, ensure_ascii=False)}")
            call = f'resp = httpx.request({method!r}, {url!r}'
            if hdrs:
                call += ", headers=headers"
            call += ", json=payload)"
        elif text is not None:
            call = f'resp = httpx.request({method!r}, {url!r}'
            if hdrs:
                call += ", headers=headers"
            call += f", content={text!r})"
        else:
            call = f'resp = httpx.request({method!r}, {url!r}'
            if hdrs:
                call += ", headers=headers"
            call += ")"
        lines.append(call)
        lines.append("print(resp.status_code, resp.text)")
        return "\n".join(lines)

    if lang == "python_requests":
        lines = ["import requests", ""]
        if hdrs:
            lines.append(f"headers = {json.dumps(dict(hdrs), indent=2, ensure_ascii=False)}")
        if json_obj is not None:
            lines.append(f"payload = {json.dumps(json_obj, indent=2, ensure_ascii=False)}")
            call = f'resp = requests.request({method!r}, {url!r}'
            if hdrs:
                call += ", headers=headers"
            call += ", json=payload)"
        elif text is not None:
            call = f'resp = requests.request({method!r}, {url!r}'
            if hdrs:
                call += ", headers=headers"
            call += f", data={text!r})"
        else:
            call = f'resp = requests.request({method!r}, {url!r}'
            if hdrs:
                call += ", headers=headers"
            call += ")"
        lines.append(call)
        lines.append("print(resp.status_code, resp.text)")
        return "\n".join(lines)

    if lang == "js_fetch":
        opts: dict[str, Any] = {"method": method}
        if hdrs:
            opts["headers"] = dict(hdrs)
        lines = [f"const response = await fetch({json.dumps(url)}, {{"]
        lines.append(f"  method: {json.dumps(method)},")
        if hdrs:
            hdr_json = json.dumps(dict(hdrs), indent=2, ensure_ascii=False).replace("\n", "\n  ")
            lines.append(f"  headers: {hdr_json},")
        if json_obj is not None:
            body_json = json.dumps(json_obj, indent=2, ensure_ascii=False).replace("\n", "\n  ")
            lines.append(f"  body: JSON.stringify({body_json}),")
        elif text is not None:
            lines.append(f"  body: {json.dumps(text, ensure_ascii=False)},")
        lines.append("});")
        lines.append("console.log(response.status, await response.text());")
        return "\n".join(lines)

    if lang == "node_axios":
        lines = ['import axios from "axios";', "", "const response = await axios.request({"]
        lines.append(f"  method: {json.dumps(method)},")
        lines.append(f"  url: {json.dumps(url)},")
        if hdrs:
            hdr_json = json.dumps(dict(hdrs), indent=2, ensure_ascii=False).replace("\n", "\n  ")
            lines.append(f"  headers: {hdr_json},")
        if json_obj is not None:
            body_json = json.dumps(json_obj, indent=2, ensure_ascii=False).replace("\n", "\n  ")
            lines.append(f"  data: {body_json},")
        elif text is not None:
            lines.append(f"  data: {json.dumps(text, ensure_ascii=False)},")
        lines.append("});")
        lines.append("console.log(response.status, response.data);")
        return "\n".join(lines)

    if lang == "go":
        body_expr = "nil"
        imports = ['"fmt"', '"io"', '"net/http"']
        body_decl = ""
        if text is not None:
            imports.append('"strings"')
            body_decl = f"  payload := strings.NewReader({json.dumps(text, ensure_ascii=False)})\n"
            body_expr = "payload"
        imp_block = "\n".join(f"  {i}" for i in sorted(imports))
        hdr_lines = "".join(
            f"  req.Header.Add({json.dumps(k)}, {json.dumps(v)})\n" for k, v in hdrs
        )
        return (
            "package main\n\n"
            f"import (\n{imp_block}\n)\n\n"
            "func main() {\n"
            f"{body_decl}"
            f"  req, _ := http.NewRequest({json.dumps(method)}, {json.dumps(url)}, {body_expr})\n"
            f"{hdr_lines}"
            "  resp, err := http.DefaultClient.Do(req)\n"
            "  if err != nil { panic(err) }\n"
            "  defer resp.Body.Close()\n"
            "  data, _ := io.ReadAll(resp.Body)\n"
            "  fmt.Println(resp.StatusCode, string(data))\n"
            "}"
        )

    if lang == "swift":
        lines = [
            "import Foundation",
            "",
            f"var request = URLRequest(url: URL(string: {json.dumps(url)})!)",
            f"request.httpMethod = {json.dumps(method)}",
        ]
        for k, v in hdrs:
            lines.append(f"request.setValue({json.dumps(v)}, forHTTPHeaderField: {json.dumps(k)})")
        if text is not None:
            lines.append(f"request.httpBody = {json.dumps(text, ensure_ascii=False)}.data(using: .utf8)")
        lines.extend(
            [
                "let (data, response) = try await URLSession.shared.data(for: request)",
                "print((response as? HTTPURLResponse)?.statusCode ?? 0, String(data: data, encoding: .utf8) ?? \"\")",
            ]
        )
        return "\n".join(lines)

    if lang == "kotlin":
        lines = [
            "import okhttp3.MediaType.Companion.toMediaType",
            "import okhttp3.OkHttpClient",
            "import okhttp3.Request",
            "import okhttp3.RequestBody.Companion.toRequestBody",
            "",
            "val client = OkHttpClient()",
        ]
        ct = next((v for k, v in hdrs if k.lower() == "content-type"), "application/json")
        if text is not None:
            lines.append(f"val body = {json.dumps(text, ensure_ascii=False)}.toRequestBody({json.dumps(ct)}.toMediaType())")
        lines.append("val request = Request.Builder()")
        lines.append(f"    .url({json.dumps(url)})")
        if text is not None:
            lines.append(f"    .method({json.dumps(method)}, body)")
        else:
            lines.append(f"    .method({json.dumps(method)}, null)")
        for k, v in hdrs:
            lines.append(f"    .addHeader({json.dumps(k)}, {json.dumps(v)})")
        lines.append("    .build()")
        lines.append("client.newCall(request).execute().use { resp ->")
        lines.append("    println(\"${resp.code} ${resp.body?.string()}\")")
        lines.append("}")
        return "\n".join(lines)

    if lang == "rust":
        lines = [
            "#[tokio::main]",
            "async fn main() -> Result<(), Box<dyn std::error::Error>> {",
            "    let client = reqwest::Client::new();",
            f"    let resp = client.request(reqwest::Method::from_bytes(b{json.dumps(method)})?, {json.dumps(url)})",
        ]
        for k, v in hdrs:
            lines.append(f"        .header({json.dumps(k)}, {json.dumps(v)})")
        if text is not None:
            lines.append(f"        .body({json.dumps(text, ensure_ascii=False)})")
        lines.extend(
            [
                "        .send()",
                "        .await?;",
                '    println!("{} {}", resp.status(), resp.text().await?);',
                "    Ok(())",
                "}",
            ]
        )
        return "\n".join(lines)

    if lang == "http_raw":
        parsed = urlparse(url)
        path_q = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
        host_hdr = parsed.netloc
        lines = [f"{method} {path_q} {http_version}", f"Host: {host_hdr}"]
        for k, v in hdrs:
            lines.append(f"{k}: {v}")
        lines.append("")
        if text is not None:
            lines.append(text)
        elif is_bin:
            lines.append(f"<binary {len(body)} bytes>")
        return "\n".join(lines)

    raise ValueError(f"unsupported codegen language: {lang!r}")


# ---------------------------------------------------------------- cURL parser for Compose
def parse_curl_command(cmd: str) -> dict[str, Any]:
    """Parse a pasted cURL command string into {method, url, headers, body}."""
    s = (cmd or "").strip()
    if not s:
        raise ValueError("empty cURL command")
    # Collapse shell line continuations
    s = s.replace("\\\r\n", " ").replace("\\\n", " ")
    try:
        tokens = shlex.split(s)
    except ValueError as e:
        raise ValueError(f"invalid shell quoting in cURL command: {e}") from e
    if not tokens:
        raise ValueError("empty cURL command")
    if tokens[0] in ("curl", "curl.exe"):
        tokens = tokens[1:]

    method: str | None = None
    url: str | None = None
    headers: dict[str, str] = {}
    body_parts: list[str] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t in ("-X", "--request") and i + 1 < len(tokens):
            method = tokens[i + 1].upper()
            i += 2
        elif t in ("-H", "--header") and i + 1 < len(tokens):
            hv = tokens[i + 1]
            if ":" in hv:
                k, v = hv.split(":", 1)
                headers[k.strip()] = v.strip()
            i += 2
        elif t in ("-d", "--data", "--data-raw", "--data-binary", "--data-urlencode") and i + 1 < len(tokens):
            body_parts.append(tokens[i + 1])
            i += 2
        elif t in ("-A", "--user-agent") and i + 1 < len(tokens):
            headers["User-Agent"] = tokens[i + 1]
            i += 2
        elif t in ("-b", "--cookie") and i + 1 < len(tokens):
            headers["Cookie"] = tokens[i + 1]
            i += 2
        elif t in ("-u", "--user") and i + 1 < len(tokens):
            b64 = base64.b64encode(tokens[i + 1].encode()).decode()
            headers["Authorization"] = f"Basic {b64}"
            i += 2
        elif t in ("--url",) and i + 1 < len(tokens):
            url = tokens[i + 1]
            i += 2
        elif t.startswith("-"):
            # Skip known value flags or standalone boolean flags
            if t in ("-o", "--output", "-x", "--proxy", "--connect-timeout", "-m", "--max-time", "--cacert", "-e", "--referer"):
                i += 2
            else:
                i += 1
        else:
            if not url and (t.startswith("http://") or t.startswith("https://") or "." in t):
                url = t if "://" in t else f"https://{t}"
            i += 1

    if not url:
        raise ValueError("could not find target URL in cURL command")
    body = "&".join(body_parts) if len(body_parts) > 1 else (body_parts[0] if body_parts else "")
    if method is None:
        method = "POST" if body else "GET"
    return {
        "method": method,
        "url": url,
        "headers": headers,
        "body": body,
    }
