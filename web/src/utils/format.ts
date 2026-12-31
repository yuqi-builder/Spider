export function fmtSize(bytes: number | null | undefined): string {
  const n = bytes ?? 0;
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

export function fmtMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

export function fmtTime(ts: number | null | undefined): string {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  const pad = (x: number) => String(x).padStart(2, "0");
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

export function fmtTtl(sec: number | null | undefined): string {
  if (sec === null || sec === undefined) return "∞";
  if (sec <= 0) return "0s";
  if (sec < 60) return `${sec}s`;
  if (sec < 3600) return `${Math.floor(sec / 60)}m`;
  return `${Math.floor(sec / 3600)}h${Math.floor((sec % 3600) / 60)}m`;
}

export function methodBadgeClass(method: string): string {
  switch ((method || "").toUpperCase()) {
    case "GET":
      return "text-blue-600 dark:text-blue-400 bg-blue-500/10";
    case "POST":
      return "text-emerald-600 dark:text-emerald-400 bg-emerald-500/10";
    case "PUT":
      return "text-amber-600 dark:text-amber-400 bg-amber-500/10";
    case "PATCH":
      return "text-violet-600 dark:text-violet-400 bg-violet-500/10";
    case "DELETE":
      return "text-rose-600 dark:text-rose-400 bg-rose-500/10";
    default:
      return "text-slate-600 dark:text-slate-400 bg-slate-500/10";
  }
}

export function statusBadgeClass(status: number | null, error?: string): string {
  if (error && status == null) return "text-rose-600 dark:text-rose-400 bg-rose-500/12";
  if (status == null) return "text-slate-500 bg-slate-500/10";
  if (status >= 500) return "text-rose-600 dark:text-rose-400 bg-rose-500/12";
  if (status >= 400) return "text-amber-600 dark:text-amber-400 bg-amber-500/12";
  if (status >= 300) return "text-sky-600 dark:text-sky-400 bg-sky-500/12";
  return "text-emerald-600 dark:text-emerald-400 bg-emerald-500/12";
}

export function shortContentType(ct: string | null | undefined): string {
  if (!ct) return "—";
  const base = ct.split(";")[0].trim().toLowerCase();
  if (base.includes("json")) return "JSON";
  if (base.includes("event-stream")) return "SSE";
  if (base.includes("html")) return "HTML";
  if (base.includes("javascript") || base.includes("ecmascript")) return "JS";
  if (base.includes("css")) return "CSS";
  if (base.includes("xml")) return "XML";
  if (base.startsWith("image/")) return base.slice(6).toUpperCase();
  if (base.includes("form-urlencoded")) return "FORM";
  if (base.includes("multipart")) return "MULTI";
  if (base.startsWith("text/")) return "TEXT";
  return base.split("/").pop()?.toUpperCase().slice(0, 6) || "BIN";
}

export function detectBodyLanguage(contentType?: string | null, text?: string): "json" | "html" | "xml" | "javascript" | "text" {
  const ct = (contentType || "").toLowerCase();
  if (ct.includes("json")) return "json";
  if (ct.includes("html")) return "html";
  if (ct.includes("xml")) return "xml";
  if (ct.includes("javascript")) return "javascript";
  const trimmed = (text || "").trim();
  if (trimmed.startsWith("{") || trimmed.startsWith("[")) {
    try {
      JSON.parse(trimmed);
      return "json";
    } catch {
      // not json
    }
  }
  if (trimmed.startsWith("<!DOCTYPE") || trimmed.startsWith("<html")) return "html";
  if (trimmed.startsWith("<?xml")) return "xml";
  return "text";
}

/** Lightweight client-side JSONPath evaluator supporting $.a.b[0], .a[*].name, ..key */
export function evalJsonPath(doc: unknown, expr: string): { ok: boolean; value?: unknown; error?: string } {
  const raw = expr.trim();
  if (!raw || raw === "$" || raw === ".") return { ok: true, value: doc };
  try {
    let q = raw.startsWith("$") ? raw.slice(1) : raw;
    if (q.startsWith("..")) {
      const targetKey = q.slice(2).split(/[.[]/)[0];
      const matches: unknown[] = [];
      const walk = (node: unknown) => {
        if (Array.isArray(node)) {
          node.forEach(walk);
        } else if (node && typeof node === "object") {
          for (const [k, v] of Object.entries(node as Record<string, unknown>)) {
            if (k === targetKey) matches.push(v);
            walk(v);
          }
        }
      };
      walk(doc);
      return { ok: true, value: matches };
    }
    if (q.startsWith(".")) q = q.slice(1);
    const tokens: string[] = [];
    const re = /([^.[\]]+)|\[(\*|\d+|'[^']*'|"[^"]*")\]/g;
    let m: RegExpExecArray | null;
    while ((m = re.exec(q)) !== null) {
      const tok = m[1] ?? m[2];
      tokens.push(tok.replace(/^['"]|['"]$/g, ""));
    }
    let current: unknown[] = [doc];
    let wildcarded = false;
    for (const tok of tokens) {
      const next: unknown[] = [];
      for (const item of current) {
        if (tok === "*") {
          wildcarded = true;
          if (Array.isArray(item)) next.push(...item);
          else if (item && typeof item === "object") next.push(...Object.values(item));
        } else if (/^\d+$/.test(tok) && Array.isArray(item)) {
          const idx = Number(tok);
          if (idx < item.length) next.push(item[idx]);
        } else if (item && typeof item === "object" && tok in (item as Record<string, unknown>)) {
          next.push((item as Record<string, unknown>)[tok]);
        }
      }
      current = next;
    }
    return { ok: true, value: wildcarded ? current : current[0] };
  } catch (e: any) {
    return { ok: false, error: e?.message || "Invalid JSONPath" };
  }
}

export interface QuickPreviewResult {
  kind: "JWT" | "Timestamp" | "Base64" | "URL Decoded" | "JSON";
  title: string;
  content: string;
  meta?: string;
}

function b64UrlDecode(s: string): string {
  const padded = s.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (s.length % 4)) % 4);
  const bin = atob(padded);
  const bytes = Uint8Array.from(bin, (c) => c.charCodeAt(0));
  return new TextDecoder().decode(bytes);
}

/** Detect JWT, Unix timestamp, Base64, URL-encoded string, or escaped JSON from highlighted text. */
export function detectQuickPreview(selection: string): QuickPreviewResult | null {
  const raw = selection.trim().replace(/^["']|["']$/g, "");
  if (!raw || raw.length < 4 || raw.length > 8192) return null;

  // 1. JWT (header.payload.signature)
  const jwtStr = raw.replace(/^Bearer\s+/i, "");
  if (/^[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*$/.test(jwtStr)) {
    try {
      const [h, p] = jwtStr.split(".");
      const header = JSON.parse(b64UrlDecode(h));
      const payload = JSON.parse(b64UrlDecode(p));
      let meta = "";
      if (typeof payload.exp === "number") {
        const expDate = new Date(payload.exp * 1000);
        const expired = expDate.getTime() < Date.now();
        meta = `${expired ? "Expired" : "Valid until"} ${expDate.toLocaleString()}`;
      }
      return {
        kind: "JWT",
        title: "JWT Token Decoded",
        meta,
        content: JSON.stringify({ header, payload }, null, 2),
      };
    } catch {
      // fall through
    }
  }

  // 2. Unix Timestamp (10 digits seconds or 13 digits ms)
  if (/^\d{10}(\.\d{1,6})?$/.test(raw)) {
    const ms = parseFloat(raw) * 1000;
    if (ms > 946684800000 && ms < 4102444800000) {
      const d = new Date(ms);
      return {
        kind: "Timestamp",
        title: "Unix Timestamp (seconds)",
        content: `Local: ${d.toLocaleString()}\nUTC:   ${d.toISOString()}`,
      };
    }
  }
  if (/^\d{13}$/.test(raw)) {
    const ms = Number(raw);
    if (ms > 946684800000 && ms < 4102444800000) {
      const d = new Date(ms);
      return {
        kind: "Timestamp",
        title: "Unix Timestamp (milliseconds)",
        content: `Local: ${d.toLocaleString()}\nUTC:   ${d.toISOString()}`,
      };
    }
  }

  // 3. URL-encoded string
  if (/%[0-9A-Fa-f]{2}/.test(raw)) {
    try {
      const dec = decodeURIComponent(raw);
      if (dec !== raw) {
        return { kind: "URL Decoded", title: "URL Decoded", content: dec };
      }
    } catch {
      // ignore
    }
  }

  // 4. Escaped JSON string or raw JSON object
  if ((raw.startsWith("{") && raw.endsWith("}")) || (raw.startsWith("[") && raw.endsWith("]"))) {
    try {
      const obj = JSON.parse(raw);
      return { kind: "JSON", title: "Formatted JSON", content: JSON.stringify(obj, null, 2) };
    } catch {
      // ignore
    }
  }

  // 5. Base64
  if (raw.length >= 8 && raw.length % 4 === 0 && /^[A-Za-z0-9+/=_-]+$/.test(raw)) {
    try {
      const decoded = b64UrlDecode(raw);
      if (decoded && /^[\x20-\x7E\t\r\n\u00A0-\uFFFF]+$/.test(decoded) && decoded !== raw) {
        let pretty = decoded;
        try {
          pretty = JSON.stringify(JSON.parse(decoded), null, 2);
        } catch {
          // plain text
        }
        return { kind: "Base64", title: "Base64 Decoded", content: pretty };
      }
    } catch {
      // ignore
    }
  }

  return null;
}

export function isTauriMac(): boolean {
  const w = window as any;
  const inTauri = Boolean(w.__TAURI_INTERNALS__ || w.__TAURI__);
  const isMac = /Mac/i.test(navigator.platform || navigator.userAgent);
  return inTauri && isMac;
}
