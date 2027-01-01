import React, { useEffect, useMemo, useState } from "react";
import {
  Bot,
  Brain,
  Code2,
  Columns2,
  Copy,
  Disc,
  Download,
  GitCompareArrows,
  Play,
  Plus,
  Send,
  Sparkles,
  Terminal,
  User,
  Wrench,
  WrapText,
} from "lucide-react";
import type { FlowDetail, LlmDetail, WSMessage } from "../types";
import {
  detectBodyLanguage,
  evalJsonPath,
  fmtMs,
  fmtSize,
  methodBadgeClass,
  statusBadgeClass,
} from "../utils/format";
import { CodeEditor } from "./CodeEditor";
import { JsonTree } from "./JsonTree";

interface FlowInspectorProps {
  flow: FlowDetail | null;
  shape: any | null;
  wsMessages: WSMessage[];
  dark: boolean;
  onLoadFullBody: () => void;
  onLoadShape: () => void;
  onCopy: (text: string, label: string) => void;
  onAction: (action: string) => void;
}

type SideTab = "body" | "headers" | "query" | "cookies" | "multipart" | "graphql" | "llm" | "raw" | "shape" | "ws" | "overview";

export const FlowInspector: React.FC<FlowInspectorProps> = ({
  flow,
  shape,
  wsMessages,
  dark,
  onLoadFullBody,
  onLoadShape,
  onCopy,
  onAction,
}) => {
  const [splitSides, setSplitSides] = useState(true);
  const [focusedSide, setFocusedSide] = useState<"req" | "resp">("resp");
  const [reqTab, setReqTab] = useState<SideTab>("body");
  const [respTab, setRespTab] = useState<SideTab>("body");

  useEffect(() => {
    if (flow?.llm) {
      setRespTab("llm");
    } else if (respTab === "llm") {
      setRespTab("body");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flow?.id, Boolean(flow?.llm)]);

  if (!flow) {
    return (
      <div className="h-full flex flex-col items-center justify-center p-8 text-center bg-[var(--bg-canvas)] text-[var(--text-muted)]">
        <div className="w-11 h-11 rounded-2xl bg-gradient-to-br from-indigo-500/20 to-violet-500/20 border border-indigo-500/20 flex items-center justify-center mb-3">
          <Sparkles className="w-5 h-5 text-indigo-500" />
        </div>
        <h3 className="text-sm font-semibold text-[var(--text-primary)]">Select a request to inspect</h3>
        <p className="text-xs mt-1 max-w-sm">
          Highlight any JWT, Base64, URL-encoded string, or Unix timestamp in the inspector for instant Quick Preview.
        </p>
      </div>
    );
  }

  const gql = flow.request?.graphql;

  return (
    <div className="flex flex-col h-full min-h-0 bg-[var(--bg-canvas)]">
      {/* Top Flow Header Bar */}
      <div className="flex flex-wrap items-center gap-2 px-3 py-2 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)] shrink-0">
        <span className={`px-1.5 py-0.5 rounded text-[11px] font-mono font-bold ${methodBadgeClass(flow.method)}`}>
          {flow.method}
        </span>
        <span className={`px-1.5 py-0.5 rounded text-[11px] font-mono font-semibold tabular-nums ${statusBadgeClass(flow.status, flow.error)}`}>
          {flow.status ?? (flow.error ? "ERR" : "PENDING")}
        </span>
        <button
          type="button"
          onClick={() => onCopy(flow.url, "Copied URL")}
          title={`Click to copy: ${flow.url}`}
          className="font-mono text-[12px] text-[var(--text-primary)] hover:text-indigo-600 dark:hover:text-indigo-400 truncate max-w-[440px] text-left"
        >
          {flow.url}
        </button>

        {gql && (
          <span className="px-1.5 py-0.5 rounded text-[10.5px] font-mono font-semibold bg-pink-500/12 text-pink-600 dark:text-pink-400">
            GQL {gql.operationType}: {gql.operationName}
          </span>
        )}
        {flow.mocked_by && (
          <span className="px-1.5 py-0.5 rounded text-[10.5px] font-mono font-semibold bg-violet-500/15 text-violet-600 dark:text-violet-400">
            {flow.mapped_to ? "MAP" : "MOCK"} {flow.mocked_by}
          </span>
        )}

        <div className="flex items-center gap-2 text-[11px] font-mono text-[var(--text-muted)] tabular-nums">
          <span>{fmtMs(flow.ms)}</span>
          <span>·</span>
          <span>↑{fmtSize(flow.req_size)} / ↓{fmtSize(flow.size)}</span>
          {flow.http_version && (
            <>
              <span>·</span>
              <span>{flow.http_version}</span>
            </>
          )}
        </div>

        <div className="flex-1" />

        {/* Quick Flow Actions */}
        <div className="flex items-center gap-1">
          {flow.llm && (
            <ActionBtn icon={<Disc className="w-3 h-3" />} label="Save VCR" onClick={() => onAction("vcr")} />
          )}
          <ActionBtn icon={<Plus className="w-3 h-3" />} label="Mock" onClick={() => onAction("mock")} primary />
          <ActionBtn icon={<Play className="w-3 h-3" />} label="Replay" onClick={() => onAction("replay")} />
          <ActionBtn icon={<Send className="w-3 h-3" />} label="Edit" onClick={() => onAction("edit-replay")} />
          <ActionBtn icon={<Code2 className="w-3 h-3" />} label="Code" onClick={() => onAction("codegen")} />
          <ActionBtn icon={<GitCompareArrows className="w-3 h-3" />} label="Diff" onClick={() => onAction("diff")} />
          <ActionBtn icon={<Terminal className="w-3 h-3" />} label="cURL" onClick={() => onAction("curl")} />
          <button
            type="button"
            onClick={() => setSplitSides((s) => !s)}
            className={`p-1.5 rounded-md border text-xs transition ${
              splitSides
                ? "border-indigo-500 bg-indigo-500/10 text-indigo-600 dark:text-indigo-400"
                : "border-[var(--border-subtle)] bg-[var(--bg-canvas)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
            }`}
            title={splitSides ? "Dual Split (Request + Response side-by-side)" : "Single Pane Mode"}
          >
            <Columns2 className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Mapped / Error Banner */}
      {(flow.mapped_to || flow.error) && (
        <div className="px-3 py-1.5 text-xs border-b border-[var(--border-subtle)] bg-indigo-500/5 flex flex-wrap gap-3 shrink-0">
          {flow.mapped_to && (
            <span className="font-mono text-indigo-700 dark:text-indigo-300">
              ↳ Mapped to <strong>{flow.mapped_to}</strong>
            </span>
          )}
          {flow.error && <span className="font-mono text-rose-600 dark:text-rose-400">⚠ {flow.error}</span>}
        </div>
      )}

      {/* Inspector Body: Dual Split OR Single Side */}
      {splitSides ? (
        <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-2 divide-y lg:divide-y-0 lg:divide-x divide-[var(--border-subtle)] overflow-hidden">
          <SidePane
            side="req"
            flow={flow}
            tab={reqTab}
            onTabChange={setReqTab}
            dark={dark}
            shape={shape}
            wsMessages={wsMessages}
            onLoadFullBody={onLoadFullBody}
            onLoadShape={onLoadShape}
            onCopy={onCopy}
          />
          <SidePane
            side="resp"
            flow={flow}
            tab={respTab}
            onTabChange={(t) => {
              setRespTab(t);
              if (t === "shape") onLoadShape();
            }}
            dark={dark}
            shape={shape}
            wsMessages={wsMessages}
            onLoadFullBody={onLoadFullBody}
            onLoadShape={onLoadShape}
            onCopy={onCopy}
            onSaveVcr={() => onAction("vcr")}
          />
        </div>
      ) : (
        <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
          <div className="flex items-center gap-1 px-3 py-1 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]">
            <button
              type="button"
              onClick={() => setFocusedSide("req")}
              className={`px-2.5 py-0.5 rounded text-xs font-medium ${
                focusedSide === "req" ? "bg-[var(--bg-selected)] text-indigo-600 dark:text-indigo-400" : "text-[var(--text-secondary)]"
              }`}
            >
              Request
            </button>
            <button
              type="button"
              onClick={() => setFocusedSide("resp")}
              className={`px-2.5 py-0.5 rounded text-xs font-medium ${
                focusedSide === "resp" ? "bg-[var(--bg-selected)] text-indigo-600 dark:text-indigo-400" : "text-[var(--text-secondary)]"
              }`}
            >
              Response
            </button>
          </div>
          <SidePane
            side={focusedSide}
            flow={flow}
            tab={focusedSide === "req" ? reqTab : respTab}
            onTabChange={(t) => {
              if (focusedSide === "req") setReqTab(t);
              else {
                setRespTab(t);
                if (t === "shape") onLoadShape();
              }
            }}
            dark={dark}
            shape={shape}
            wsMessages={wsMessages}
            onLoadFullBody={onLoadFullBody}
            onLoadShape={onLoadShape}
            onCopy={onCopy}
            onSaveVcr={() => onAction("vcr")}
          />
        </div>
      )}
    </div>
  );
};

interface SidePaneProps {
  side: "req" | "resp";
  flow: FlowDetail;
  tab: SideTab;
  onTabChange: (t: SideTab) => void;
  dark: boolean;
  shape: any | null;
  wsMessages: WSMessage[];
  onLoadFullBody: () => void;
  onLoadShape: () => void;
  onCopy: (text: string, label: string) => void;
  onSaveVcr?: () => void;
}

const SidePane: React.FC<SidePaneProps> = ({
  side,
  flow,
  tab,
  onTabChange,
  dark,
  shape,
  wsMessages,
  onLoadFullBody,
  onCopy,
  onSaveVcr,
}) => {
  const [bodyMode, setBodyMode] = useState<"code" | "tree" | "sse">("code");
  const [jsonPath, setJsonPath] = useState("");
  const [lineWrap, setLineWrap] = useState(true);

  const isReq = side === "req";
  const sideObj = isReq ? flow.request : flow.response;
  const headers = sideObj?.headers || [];
  const cookies = sideObj?.cookies || [];
  const queryParams = isReq ? flow.request?.query_params || [] : [];
  const multipart = isReq ? flow.request?.multipart : undefined;
  const graphql = isReq ? flow.request?.graphql : undefined;
  const body = sideObj?.body;
  const ct = isReq
    ? headers.find(([k]) => k.toLowerCase() === "content-type")?.[1] || ""
    : flow.type || "";

  const parsedJson = useMemo(() => {
    if (!body?.text) return { ok: false, value: null as unknown };
    try {
      return { ok: true, value: JSON.parse(body.text) };
    } catch {
      return { ok: false, value: null };
    }
  }, [body?.text]);

  const jsonPathResult = useMemo(() => {
    if (!parsedJson.ok || !jsonPath.trim()) return null;
    return evalJsonPath(parsedJson.value, jsonPath);
  }, [parsedJson, jsonPath]);

  const formattedBody = useMemo(() => {
    if (!body?.text) return "";
    if (jsonPathResult?.ok) {
      return JSON.stringify(jsonPathResult.value, null, 2) ?? "undefined";
    }
    if (parsedJson.ok) {
      return JSON.stringify(parsedJson.value, null, 2);
    }
    return body.text;
  }, [body?.text, parsedJson, jsonPathResult]);

  const editorLang = useMemo(() => detectBodyLanguage(ct, body?.text), [ct, body?.text]);
  const hasSse = Boolean(body?.sse_events && body.sse_events.length > 0);
  const isImage = !isReq && ct.toLowerCase().startsWith("image/");

  const tabs: Array<{ id: SideTab; label: string; count?: number }> = isReq
    ? [
        { id: "body", label: "Body" },
        { id: "headers", label: "Headers", count: headers.length },
        ...(queryParams.length > 0 ? [{ id: "query" as SideTab, label: "Query", count: queryParams.length }] : []),
        ...(cookies.length > 0 ? [{ id: "cookies" as SideTab, label: "Cookies", count: cookies.length }] : []),
        ...(multipart ? [{ id: "multipart" as SideTab, label: "Multipart", count: multipart.length }] : []),
        ...(graphql ? [{ id: "graphql" as SideTab, label: "GraphQL" }] : []),
        { id: "raw", label: "Raw" },
      ]
    : [
        ...(flow.llm ? [{ id: "llm" as SideTab, label: "AI Chat" }] : []),
        { id: "body", label: "Body" },
        { id: "headers", label: "Headers", count: headers.length },
        ...(cookies.length > 0 ? [{ id: "cookies" as SideTab, label: "Cookies", count: cookies.length }] : []),
        { id: "shape", label: "Shape" },
        ...(flow.is_websocket ? [{ id: "ws" as SideTab, label: "WebSocket", count: wsMessages.length }] : []),
        { id: "overview", label: "Overview" },
        { id: "raw", label: "Raw" },
      ];

  const effectiveTab = tabs.some((t) => t.id === tab) ? tab : "body";

  const rawText = useMemo(() => {
    const startLine = isReq
      ? `${flow.method} ${flow.path} ${flow.http_version || "HTTP/1.1"}`
      : `${flow.http_version || "HTTP/1.1"} ${flow.status ?? ""}`;
    const hdrLines = headers.map(([k, v]) => `${k}: ${v}`).join("\n");
    return `${startLine}\n${hdrLines}\n\n${body?.text || (body?.binary ? `<binary ${body.size} bytes>` : "")}`;
  }, [isReq, flow, headers, body]);

  return (
    <div className="flex flex-col h-full min-h-0 overflow-hidden">
      {/* Pane Subheader + Tabs */}
      <div className="flex items-center gap-1 px-2.5 py-1.5 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]/70 shrink-0 overflow-x-auto">
        <span className="text-[10.5px] font-bold uppercase tracking-wider text-[var(--text-muted)] mr-1.5 shrink-0">
          {isReq ? "Request" : "Response"}
        </span>
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => onTabChange(t.id)}
            className={`px-2 py-0.5 rounded text-[11.5px] font-medium transition shrink-0 flex items-center gap-1 ${
              effectiveTab === t.id
                ? "bg-[var(--bg-selected)] text-indigo-600 dark:text-indigo-400"
                : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
            }`}
          >
            <span>{t.label}</span>
            {t.count !== undefined && t.count > 0 && (
              <span className="text-[10px] font-mono opacity-75">({t.count})</span>
            )}
          </button>
        ))}
      </div>

      {/* Content Area */}
      <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
        {effectiveTab === "llm" && flow.llm && (
          <LlmInspectorView llm={flow.llm} onCopy={onCopy} onSaveVcr={onSaveVcr} />
        )}

        {effectiveTab === "headers" && (
          <div className="flex-1 overflow-auto p-2">
            <KVTable
              rows={headers.map(([k, v]) => ({ k, v }))}
              emptyText="No headers"
              onCopy={onCopy}
            />
          </div>
        )}

        {effectiveTab === "query" && (
          <div className="flex-1 overflow-auto p-2">
            <KVTable
              rows={queryParams.map((q) => ({ k: q.name, v: q.value }))}
              emptyText="No query parameters"
              onCopy={onCopy}
            />
          </div>
        )}

        {effectiveTab === "cookies" && (
          <div className="flex-1 overflow-auto p-2">
            {isReq ? (
              <KVTable
                rows={cookies.map((c) => ({ k: c.name, v: c.value }))}
                emptyText="No cookies"
                onCopy={onCopy}
              />
            ) : (
              <table className="w-full text-xs border-collapse font-mono">
                <thead>
                  <tr className="text-left text-[10.5px] uppercase text-[var(--text-muted)] border-b border-[var(--border-subtle)]">
                    <th className="py-1.5 px-2">Name</th>
                    <th className="py-1.5 px-2">Value</th>
                    <th className="py-1.5 px-2">Domain/Path</th>
                    <th className="py-1.5 px-2">Flags</th>
                  </tr>
                </thead>
                <tbody>
                  {cookies.map((c, idx) => (
                    <tr key={idx} className="border-b border-[var(--border-subtle)]/50 hover:bg-[var(--bg-hover)]">
                      <td className="py-1.5 px-2 text-sky-700 dark:text-sky-300 font-medium">{c.name}</td>
                      <td className="py-1.5 px-2 break-all">{c.value}</td>
                      <td className="py-1.5 px-2 text-[var(--text-muted)]">{[c.domain, c.path].filter(Boolean).join(" ") || "—"}</td>
                      <td className="py-1.5 px-2 text-[10.5px] text-[var(--text-muted)]">
                        {[c.httpOnly && "HttpOnly", c.secure && "Secure", c.sameSite && `SameSite=${c.sameSite}`].filter(Boolean).join(", ") || "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {effectiveTab === "multipart" && multipart && (
          <div className="flex-1 overflow-auto p-2.5 space-y-2">
            {multipart.map((p) => (
              <div key={p.index} className="rounded-lg border border-[var(--border-subtle)] overflow-hidden">
                <div className="flex items-center justify-between px-3 py-1.5 bg-[var(--bg-surface)] border-b border-[var(--border-subtle)] text-xs">
                  <div className="flex items-center gap-2 font-mono">
                    <span className="font-semibold text-indigo-600 dark:text-indigo-400">{p.name}</span>
                    {p.filename && <span className="text-[var(--text-secondary)]">({p.filename})</span>}
                  </div>
                  <div className="flex items-center gap-2 text-[11px] font-mono text-[var(--text-muted)]">
                    <span>{p.content_type}</span>
                    <span>{fmtSize(p.size)}</span>
                  </div>
                </div>
                <pre className="p-2.5 m-0 text-[11.5px] font-mono whitespace-pre-wrap break-all max-h-48 overflow-auto">
                  {p.text ?? `<binary ${fmtSize(p.size)}>`}
                </pre>
              </div>
            ))}
          </div>
        )}

        {effectiveTab === "graphql" && graphql && (
          <div className="flex-1 overflow-auto p-2.5 space-y-3">
            <div className="flex items-center gap-2 text-xs">
              <span className="px-2 py-0.5 rounded bg-pink-500/15 text-pink-600 dark:text-pink-400 font-mono font-semibold uppercase">
                {graphql.operationType}
              </span>
              <span className="font-mono font-semibold">{graphql.operationName}</span>
            </div>
            <div>
              <div className="text-[11px] font-semibold uppercase text-[var(--text-muted)] mb-1">Query</div>
              <CodeEditor value={graphql.query} language="text" readOnly dark={dark} minHeight="120px" />
            </div>
            {graphql.variables !== undefined && (
              <div>
                <div className="text-[11px] font-semibold uppercase text-[var(--text-muted)] mb-1">Variables</div>
                <CodeEditor
                  value={JSON.stringify(graphql.variables, null, 2)}
                  language="json"
                  readOnly
                  dark={dark}
                  minHeight="80px"
                />
              </div>
            )}
          </div>
        )}

        {effectiveTab === "shape" && (
          <div className="flex-1 overflow-auto p-2.5">
            {!shape ? (
              <div className="text-xs text-[var(--text-muted)] p-3">Loading JSON schema shape...</div>
            ) : shape.error ? (
              <div className="text-xs text-[var(--text-muted)] p-3">{shape.error}</div>
            ) : (
              <div className="h-full flex flex-col gap-2">
                <div className="flex items-center justify-between text-[11px] text-[var(--text-muted)]">
                  <span>Inferred JSON Schema ({fmtSize(shape.size)})</span>
                  <code className="font-mono">spider flows show {flow.id} --shape</code>
                </div>
                <CodeEditor
                  value={JSON.stringify(shape.shape, null, 2)}
                  language="json"
                  readOnly
                  dark={dark}
                  className="flex-1"
                />
              </div>
            )}
          </div>
        )}

        {effectiveTab === "ws" && (
          <div className="flex-1 overflow-auto p-2 space-y-1">
            {wsMessages.length === 0 ? (
              <div className="text-xs text-[var(--text-muted)] p-4">No WebSocket frames recorded yet.</div>
            ) : (
              wsMessages.map((m) => (
                <div
                  key={m.seq}
                  className="flex items-start gap-2 px-2.5 py-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)]/40 text-xs font-mono"
                >
                  <span className="text-[var(--text-muted)] shrink-0">#{m.seq}</span>
                  <span
                    className={`shrink-0 font-semibold ${
                      m.direction === "client" ? "text-blue-600 dark:text-blue-400" : "text-emerald-600 dark:text-emerald-400"
                    }`}
                  >
                    {m.direction === "client" ? "↑" : "↓"}
                  </span>
                  {m.mocked_by && (
                    <span className="px-1 rounded bg-violet-500/15 text-violet-600 dark:text-violet-400 text-[10px] shrink-0">
                      {m.mocked_by}
                    </span>
                  )}
                  {m.dropped && (
                    <span className="px-1 rounded bg-rose-500/15 text-rose-600 text-[10px] shrink-0">DROPPED</span>
                  )}
                  <span className="flex-1 break-all whitespace-pre-wrap">
                    {m.text ?? `[binary ${fmtSize(m.size)}]`}
                  </span>
                </div>
              ))
            )}
          </div>
        )}

        {effectiveTab === "overview" && (
          <div className="flex-1 overflow-auto p-2">
            <KVTable
              rows={[
                { k: "Flow ID", v: flow.id },
                { k: "Session", v: flow.session || "default" },
                { k: "Method", v: flow.method },
                { k: "URL", v: flow.url },
                { k: "HTTP Version", v: flow.http_version || "—" },
                { k: "Status", v: flow.status != null ? String(flow.status) : flow.error || "—" },
                { k: "Duration", v: fmtMs(flow.ms) },
                { k: "Request Size", v: fmtSize(flow.req_size) },
                { k: "Response Size", v: fmtSize(flow.size) },
                { k: "Content-Type", v: flow.type || "—" },
                { k: "Mocked By", v: flow.mocked_by || "None (real upstream)" },
                ...(flow.mapped_to ? [{ k: "Mapped Target", v: flow.mapped_to }] : []),
                ...(flow.redacted ? [{ k: "Redaction", v: "Active" }] : []),
                ...(flow.error ? [{ k: "Error / Note", v: flow.error }] : []),
              ]}
              onCopy={onCopy}
            />
          </div>
        )}

        {effectiveTab === "raw" && (
          <div className="flex-1 min-h-0 p-2 flex flex-col">
            <CodeEditor value={rawText} language="text" readOnly dark={dark} height="100%" className="flex-1" />
          </div>
        )}

        {effectiveTab === "body" && (
          <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
            {/* Body Toolbar */}
            <div className="flex flex-wrap items-center gap-1.5 px-2.5 py-1.5 border-b border-[var(--border-subtle)] bg-[var(--bg-canvas)] shrink-0">
              <span className="text-[11px] font-mono text-[var(--text-muted)]">
                {fmtSize(body?.size)}
              </span>
              {body?.truncated && (
                <button
                  type="button"
                  onClick={onLoadFullBody}
                  className="text-[11px] text-indigo-600 dark:text-indigo-400 hover:underline font-medium"
                >
                  Truncated ({fmtSize(body.full_size)}) — Load Full
                </button>
              )}

              {parsedJson.ok && (
                <input
                  type="text"
                  value={jsonPath}
                  onChange={(e) => setJsonPath(e.target.value)}
                  placeholder="JSONPath filter (e.g. $.data.items[*].name)"
                  className="flex-1 min-w-[160px] max-w-[280px] px-2 py-0.5 text-[11.5px] font-mono rounded bg-[var(--bg-surface)] border border-[var(--border-subtle)] focus:outline-none focus:border-indigo-500"
                />
              )}

              <div className="flex-1" />

              {parsedJson.ok && (
                <div className="flex rounded-md border border-[var(--border-subtle)] overflow-hidden text-[11px]">
                  <button
                    type="button"
                    onClick={() => setBodyMode("code")}
                    className={`px-2 py-0.5 ${bodyMode === "code" ? "bg-[var(--bg-selected)] text-indigo-600 dark:text-indigo-400 font-medium" : "text-[var(--text-muted)]"}`}
                  >
                    Pretty
                  </button>
                  <button
                    type="button"
                    onClick={() => setBodyMode("tree")}
                    className={`px-2 py-0.5 ${bodyMode === "tree" ? "bg-[var(--bg-selected)] text-indigo-600 dark:text-indigo-400 font-medium" : "text-[var(--text-muted)]"}`}
                  >
                    Tree
                  </button>
                </div>
              )}

              {hasSse && (
                <button
                  type="button"
                  onClick={() => setBodyMode((m) => (m === "sse" ? "code" : "sse"))}
                  className={`px-2 py-0.5 rounded text-[11px] border ${
                    bodyMode === "sse"
                      ? "border-indigo-500 bg-indigo-500/10 text-indigo-600 dark:text-indigo-400"
                      : "border-[var(--border-subtle)] text-[var(--text-secondary)]"
                  }`}
                >
                  SSE ({body?.sse_events?.length})
                </button>
              )}

              <button
                type="button"
                onClick={() => setLineWrap((w) => !w)}
                className={`p-1 rounded hover:bg-[var(--bg-hover)] ${lineWrap ? "text-indigo-600 dark:text-indigo-400" : "text-[var(--text-muted)]"}`}
                title="Toggle line wrap"
              >
                <WrapText className="w-3.5 h-3.5" />
              </button>

              {body?.text && (
                <button
                  type="button"
                  onClick={() => onCopy(formattedBody, "Copied body")}
                  className="p-1 rounded hover:bg-[var(--bg-hover)] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                  title="Copy body"
                >
                  <Copy className="w-3.5 h-3.5" />
                </button>
              )}

              <a
                href={`/api/v1/flows/${encodeURIComponent(flow.id)}/body?side=${side}&download=1`}
                className="p-1 rounded hover:bg-[var(--bg-hover)] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                title="Download raw body"
              >
                <Download className="w-3.5 h-3.5" />
              </a>
            </div>

            {jsonPathResult && !jsonPathResult.ok && (
              <div className="px-2.5 py-1 text-[11px] text-rose-600 bg-rose-500/10">{jsonPathResult.error}</div>
            )}

            <div className="flex-1 min-h-0 overflow-auto p-2">
              {isImage ? (
                <div className="flex items-center justify-center p-4 bg-[var(--bg-surface)] rounded-lg border border-[var(--border-subtle)]">
                  <img
                    src={`/api/v1/flows/${encodeURIComponent(flow.id)}/body?side=resp`}
                    alt="Response preview"
                    className="max-w-full max-h-[380px] object-contain rounded"
                  />
                </div>
              ) : !body || (!body.binary && !body.text) ? (
                <div className="text-xs text-[var(--text-muted)] p-3">Empty body</div>
              ) : body.binary ? (
                <div className="text-xs text-[var(--text-muted)] p-3">
                  Binary payload ({fmtSize(body.size)}). Click download icon above to save.
                </div>
              ) : bodyMode === "sse" && hasSse ? (
                <div className="space-y-1.5">
                  {body.sse_events!.map((ev, i) => (
                    <div key={i} className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2 font-mono text-[11.5px]">
                      <div className="text-[10.5px] text-[var(--text-muted)] mb-1">
                        #{i + 1} event={ev.event} {ev.id ? `id=${ev.id}` : ""}
                      </div>
                      <pre className="m-0 whitespace-pre-wrap break-all">
                        {ev.json ? JSON.stringify(ev.json, null, 2) : ev.data}
                      </pre>
                    </div>
                  ))}
                </div>
              ) : bodyMode === "tree" && parsedJson.ok ? (
                <JsonTree data={jsonPathResult?.ok ? jsonPathResult.value : parsedJson.value} onCopy={onCopy} />
              ) : (
                <CodeEditor
                  value={formattedBody}
                  language={editorLang}
                  readOnly
                  dark={dark}
                  lineWrap={lineWrap}
                  height="100%"
                  className="h-full"
                />
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

const LlmInspectorView: React.FC<{
  llm: LlmDetail;
  onCopy: (text: string, label: string) => void;
  onSaveVcr?: () => void;
}> = ({ llm, onCopy, onSaveVcr }) => {
  return (
    <div className="flex-1 overflow-auto p-3 space-y-3 text-xs">
      {/* Stats Bar */}
      <div className="flex flex-wrap items-center gap-2 p-2.5 rounded-xl border border-fuchsia-500/25 bg-fuchsia-500/5">
        <span className="px-2 py-0.5 rounded-md font-mono font-semibold text-[11px] bg-fuchsia-600 text-white uppercase">
          {llm.provider}
        </span>
        <span className="font-mono font-semibold text-[12px]">{llm.model}</span>
        {llm.stream && (
          <span className="px-1.5 py-0.5 rounded text-[10px] font-mono bg-indigo-500/15 text-indigo-600 dark:text-indigo-300">
            STREAM SSE
          </span>
        )}
        {llm.finish_reason && (
          <span className="px-1.5 py-0.5 rounded text-[10px] font-mono bg-[var(--bg-surface)] border border-[var(--border-subtle)] text-[var(--text-muted)]">
            {llm.finish_reason}
          </span>
        )}
        <div className="flex items-center gap-2 ml-auto font-mono text-[11px] text-[var(--text-secondary)] tabular-nums">
          {llm.usage.input_tokens != null && <span>in:{llm.usage.input_tokens}</span>}
          {llm.usage.output_tokens != null && <span>out:{llm.usage.output_tokens}</span>}
          {llm.usage.total_tokens != null && <span className="font-semibold text-[var(--text-primary)]">{llm.usage.total_tokens} tok</span>}
          {llm.estimated_cost_usd != null && (
            <span className="text-emerald-600 dark:text-emerald-400" title="Estimated API cost">
              ~${llm.estimated_cost_usd.toFixed(5)}
            </span>
          )}
          {onSaveVcr && (
            <button
              type="button"
              onClick={onSaveVcr}
              className="flex items-center gap-1 px-2.5 py-1 rounded-md bg-indigo-600 hover:bg-indigo-700 text-white font-sans font-medium text-[11px]"
              title="Save this LLM response (JSON or SSE stream) as a $0 deterministic VCR replay mock"
            >
              <Disc className="w-3 h-3" /> Save VCR Mock
            </button>
          )}
        </div>
      </div>

      {/* Tools Declared */}
      {llm.tools.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[10.5px] font-semibold uppercase tracking-wider text-[var(--text-muted)] mr-1">Tools:</span>
          {llm.tools.map((t) => (
            <span key={t} className="px-1.5 py-0.5 rounded font-mono text-[11px] bg-[var(--bg-surface)] border border-[var(--border-subtle)]">
              {t}
            </span>
          ))}
        </div>
      )}

      {/* System Prompt */}
      {llm.system.length > 0 && (
        <details className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]/50 overflow-hidden">
          <summary className="px-3 py-2 cursor-pointer font-semibold text-[11px] uppercase tracking-wider text-[var(--text-muted)] select-none">
            System Prompt ({llm.system.length})
          </summary>
          <pre className="px-3 pb-3 pt-1 m-0 font-mono text-[11.5px] whitespace-pre-wrap break-words text-[var(--text-secondary)]">
            {llm.system.join("\n\n")}
          </pre>
        </details>
      )}

      {/* Input Conversation Messages */}
      {llm.messages.map((m, idx) => (
        <div key={idx} className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]/40 overflow-hidden">
          <div className="flex items-center gap-1.5 px-3 py-1.5 border-b border-[var(--border-subtle)]/70 bg-[var(--bg-surface)] text-[11px] font-semibold uppercase text-[var(--text-muted)]">
            {m.role === "user" ? <User className="w-3.5 h-3.5 text-blue-500" /> : <Bot className="w-3.5 h-3.5 text-emerald-500" />}
            <span>{m.role}</span>
          </div>
          <pre className="p-3 m-0 text-[12px] whitespace-pre-wrap break-words font-sans leading-relaxed text-[var(--text-primary)]">
            {m.content || "(empty)"}
          </pre>
        </div>
      ))}

      {/* Reassembled Thinking / Reasoning */}
      {llm.thinking_text && (
        <details open className="rounded-xl border border-amber-500/30 bg-amber-500/5 overflow-hidden">
          <summary className="px-3 py-1.5 cursor-pointer flex items-center gap-1.5 text-[11px] font-semibold uppercase text-amber-700 dark:text-amber-300 select-none">
            <Brain className="w-3.5 h-3.5" /> Thinking / Reasoning
          </summary>
          <pre className="px-3 pb-3 pt-1 m-0 text-[11.5px] whitespace-pre-wrap break-words font-mono text-[var(--text-secondary)]">
            {llm.thinking_text}
          </pre>
        </details>
      )}

      {/* Reassembled Tool Calls */}
      {llm.assistant_tool_calls.length > 0 && (
        <div className="space-y-2">
          {llm.assistant_tool_calls.map((tc, i) => {
            let prettyArgs = tc.arguments;
            try {
              prettyArgs = JSON.stringify(JSON.parse(tc.arguments), null, 2);
            } catch {
              // raw
            }
            return (
              <div key={tc.id || i} className="rounded-xl border border-violet-500/30 bg-violet-500/5 overflow-hidden">
                <div className="flex items-center justify-between px-3 py-1.5 border-b border-violet-500/20 text-[11.5px] font-mono">
                  <span className="flex items-center gap-1.5 font-semibold text-violet-700 dark:text-violet-300">
                    <Wrench className="w-3.5 h-3.5" /> {tc.name}()
                  </span>
                  {tc.id && <span className="text-[10.5px] text-[var(--text-muted)]">{tc.id}</span>}
                </div>
                <pre className="p-3 m-0 font-mono text-[11.5px] whitespace-pre-wrap break-all">{prettyArgs}</pre>
              </div>
            );
          })}
        </div>
      )}

      {/* Reassembled Assistant Output */}
      {llm.assistant_text && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/5 overflow-hidden">
          <div className="flex items-center justify-between px-3 py-1.5 border-b border-emerald-500/20 text-[11px] font-semibold uppercase text-emerald-700 dark:text-emerald-300">
            <span className="flex items-center gap-1.5">
              <Bot className="w-3.5 h-3.5" /> Assistant Output {llm.stream ? "(Reassembled SSE)" : ""}
            </span>
            <button
              type="button"
              onClick={() => onCopy(llm.assistant_text, "Copied assistant output")}
              className="p-0.5 rounded hover:bg-emerald-500/10"
            >
              <Copy className="w-3.5 h-3.5" />
            </button>
          </div>
          <pre className="p-3 m-0 text-[12.5px] whitespace-pre-wrap break-words font-sans leading-relaxed text-[var(--text-primary)]">
            {llm.assistant_text}
          </pre>
        </div>
      )}
    </div>
  );
};

const KVTable: React.FC<{
  rows: Array<{ k: string; v: string }>;
  emptyText?: string;
  onCopy: (text: string, label: string) => void;
}> = ({ rows, emptyText = "Empty", onCopy }) => {
  if (!rows.length) return <div className="text-xs text-[var(--text-muted)] p-3">{emptyText}</div>;
  return (
    <div className="rounded-lg border border-[var(--border-subtle)] overflow-hidden divide-y divide-[var(--border-subtle)]/70">
      {rows.map((r, i) => (
        <div
          key={`${r.k}-${i}`}
          className="group grid grid-cols-[minmax(120px,34%)_1fr_auto] items-start gap-2 px-2.5 py-1.5 text-xs hover:bg-[var(--bg-hover)]"
        >
          <span className="font-mono font-medium text-[var(--text-secondary)] break-all">{r.k}</span>
          <span className="font-mono text-[var(--text-primary)] break-all whitespace-pre-wrap">{r.v}</span>
          <button
            type="button"
            onClick={() => onCopy(r.v, `Copied ${r.k}`)}
            className="opacity-0 group-hover:opacity-100 p-0.5 rounded text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            title="Copy value"
          >
            <Copy className="w-3 h-3" />
          </button>
        </div>
      ))}
    </div>
  );
};

const ActionBtn: React.FC<{ icon: React.ReactNode; label: string; onClick: () => void; primary?: boolean }> = ({
  icon,
  label,
  onClick,
  primary,
}) => (
  <button
    type="button"
    onClick={onClick}
    className={`flex items-center gap-1 px-2 py-1 rounded-md text-[11.5px] font-medium transition ${
      primary
        ? "bg-indigo-600 hover:bg-indigo-700 text-white"
        : "border border-[var(--border-subtle)] bg-[var(--bg-canvas)] hover:bg-[var(--bg-hover)] text-[var(--text-secondary)]"
    }`}
  >
    {icon}
    <span>{label}</span>
  </button>
);
