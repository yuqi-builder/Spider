import React, { useEffect, useState } from "react";
import { Send, Terminal, X } from "lucide-react";
import { api } from "../api";
import { CodeEditor } from "./CodeEditor";

export interface ComposeInitial {
  replayFlowId?: string;
  method?: string;
  url?: string;
  headers?: string;
  body?: string;
}

interface ComposeModalProps {
  open: boolean;
  initial: ComposeInitial | null;
  dark: boolean;
  onClose: () => void;
  onSent: (newFlowId?: string) => void;
  onToast: (msg: string) => void;
}

export const ComposeModal: React.FC<ComposeModalProps> = ({ open, initial, dark, onClose, onSent, onToast }) => {
  const [method, setMethod] = useState("GET");
  const [url, setUrl] = useState("https://httpbin.org/get");
  const [headers, setHeaders] = useState('{\n  "Accept": "application/json"\n}');
  const [body, setBody] = useState("");
  const [curlInput, setCurlInput] = useState("");
  const [showCurl, setShowCurl] = useState(false);
  const [sending, setSending] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (open) {
      setMethod(initial?.method || "GET");
      setUrl(initial?.url || "https://httpbin.org/get");
      setHeaders(initial?.headers || '{\n  "Accept": "application/json"\n}');
      setBody(initial?.body || "");
      setCurlInput("");
      setShowCurl(false);
      setErr("");
    }
  }, [open, initial]);

  if (!open) return null;

  const importCurl = async () => {
    if (!curlInput.trim()) return;
    setErr("");
    try {
      const parsed = await api.post("/api/v1/flows/parse-curl", { curl: curlInput });
      setMethod(parsed.method || "GET");
      setUrl(parsed.url || "");
      setHeaders(JSON.stringify(parsed.headers || {}, null, 2));
      setBody(parsed.body || "");
      setShowCurl(false);
      onToast("Imported cURL command");
    } catch (e: any) {
      setErr(e?.message || "Failed to parse cURL");
    }
  };

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    let hdrObj: Record<string, string> = {};
    if (headers.trim()) {
      try {
        hdrObj = JSON.parse(headers);
      } catch (je: any) {
        setErr(`Headers must be valid JSON: ${je.message}`);
        return;
      }
    }
    setSending(true);
    try {
      const endpoint = initial?.replayFlowId
        ? `/api/v1/flows/${initial.replayFlowId}/replay`
        : "/api/v1/flows/compose";
      const res = await api.post(endpoint, { method, url, headers: hdrObj, body: body || undefined });
      onToast(`${method} -> HTTP ${res.status}${res.flow?.id ? ` (${res.flow.id})` : ""}`);
      onSent(res.flow?.id);
      onClose();
    } catch (e: any) {
      setErr(e?.message || "Request failed");
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-[2px] p-4">
      <div className="w-full max-w-2xl max-h-[90vh] flex flex-col rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-elevated)] shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-[var(--border-subtle)]">
          <h3 className="text-sm font-semibold">
            {initial?.replayFlowId ? `Edit & Replay (${initial.replayFlowId})` : "Compose New Request"}
          </h3>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setShowCurl((s) => !s)}
              className="flex items-center gap-1 px-2.5 py-1 rounded-md text-xs border border-[var(--border-subtle)] hover:bg-[var(--bg-hover)]"
            >
              <Terminal className="w-3.5 h-3.5" /> Import cURL
            </button>
            <button type="button" onClick={onClose} className="p-1 rounded hover:bg-[var(--bg-hover)] text-[var(--text-muted)]">
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <form onSubmit={handleSend} className="flex-1 overflow-y-auto p-5 space-y-3.5 text-xs">
          {showCurl && (
            <div className="p-3 rounded-xl border border-indigo-500/30 bg-indigo-500/5 space-y-2">
              <div className="text-[11px] font-semibold text-indigo-600 dark:text-indigo-400">Paste cURL Command</div>
              <textarea
                rows={3}
                value={curlInput}
                onChange={(e) => setCurlInput(e.target.value)}
                placeholder="curl -X POST https://api.example.com/v1/items -H 'Authorization: Bearer ...' -d '{...}'"
                className="w-full p-2 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono text-xs"
              />
              <div className="flex justify-end gap-2">
                <button type="button" onClick={() => setShowCurl(false)} className="px-2.5 py-1 rounded border border-[var(--border-subtle)]">
                  Cancel
                </button>
                <button type="button" onClick={importCurl} className="px-3 py-1 rounded bg-indigo-600 text-white font-medium">
                  Parse &amp; Fill
                </button>
              </div>
            </div>
          )}

          <div className="flex gap-2">
            <select
              value={method}
              onChange={(e) => setMethod(e.target.value)}
              className="w-28 px-2.5 py-1.5 font-mono rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)]"
            >
              {["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"].map((m) => (
                <option key={m} value={m}>{m}</option>
              ))}
            </select>
            <input
              required
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="https://api.example.com/v1/..."
              className="flex-1 px-2.5 py-1.5 font-mono rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] focus:outline-none focus:border-indigo-500"
            />
          </div>

          <div>
            <div className="text-[11px] font-medium text-[var(--text-secondary)] mb-1">Headers (JSON)</div>
            <CodeEditor value={headers} onChange={setHeaders} language="json" dark={dark} height="130px" />
          </div>

          <div>
            <div className="text-[11px] font-medium text-[var(--text-secondary)] mb-1">Request Body</div>
            <CodeEditor value={body} onChange={setBody} language="json" dark={dark} height="180px" />
          </div>

          {err && <div className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-600">{err}</div>}

          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={onClose} className="px-3.5 py-1.5 rounded-md border border-[var(--border-subtle)] hover:bg-[var(--bg-hover)]">
              Cancel
            </button>
            <button
              type="submit"
              disabled={sending}
              className="flex items-center gap-1.5 px-4 py-1.5 rounded-md bg-indigo-600 hover:bg-indigo-700 text-white font-medium disabled:opacity-50"
            >
              <Send className="w-3.5 h-3.5" />
              {sending ? "Sending..." : "Send Through Spider"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
