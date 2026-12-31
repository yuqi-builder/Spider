import React, { useEffect, useState } from "react";
import { Code2, Copy, X } from "lucide-react";
import { api } from "../api";
import { CodeEditor, EditorLang } from "./CodeEditor";

interface CodegenModalProps {
  open: boolean;
  flowId: string | null;
  dark: boolean;
  onClose: () => void;
  onCopy: (text: string, label: string) => void;
}

const DEFAULT_LANGS = [
  { id: "curl", label: "cURL" },
  { id: "python_httpx", label: "Python (httpx)" },
  { id: "python_requests", label: "Python (requests)" },
  { id: "js_fetch", label: "JavaScript (fetch)" },
  { id: "node_axios", label: "Node.js (axios)" },
  { id: "go", label: "Go (net/http)" },
  { id: "swift", label: "Swift (URLSession)" },
  { id: "kotlin", label: "Kotlin (OkHttp)" },
  { id: "rust", label: "Rust (reqwest)" },
  { id: "http_raw", label: "Raw HTTP" },
];

function cmLang(id: string): EditorLang {
  if (id.startsWith("python")) return "python";
  if (id.startsWith("js") || id.startsWith("node")) return "javascript";
  return "text";
}

export const CodegenModal: React.FC<CodegenModalProps> = ({ open, flowId, dark, onClose, onCopy }) => {
  const [lang, setLang] = useState("python_httpx");
  const [code, setCode] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!open || !flowId) return;
    setLoading(true);
    api
      .get(`/api/v1/flows/${flowId}/codegen`, { lang })
      .then((d) => setCode(d.code || ""))
      .catch((e) => setCode(`# Error: ${e?.message}`))
      .finally(() => setLoading(false));
  }, [open, flowId, lang]);

  if (!open || !flowId) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-[2px] p-4">
      <div className="w-full max-w-3xl max-h-[85vh] flex flex-col rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-elevated)] shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-[var(--border-subtle)]">
          <h3 className="text-sm font-semibold flex items-center gap-2">
            <Code2 className="w-4 h-4 text-indigo-500" />
            Generate Code ({flowId})
          </h3>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => onCopy(code, `Copied ${lang} snippet`)}
              className="flex items-center gap-1 px-3 py-1 rounded-md text-xs font-medium bg-indigo-600 hover:bg-indigo-700 text-white"
            >
              <Copy className="w-3.5 h-3.5" /> Copy
            </button>
            <button type="button" onClick={onClose} className="p-1 rounded hover:bg-[var(--bg-hover)] text-[var(--text-muted)]">
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        <div className="flex flex-wrap gap-1 px-5 py-2.5 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]">
          {DEFAULT_LANGS.map((l) => (
            <button
              key={l.id}
              type="button"
              onClick={() => setLang(l.id)}
              className={`px-2.5 py-1 rounded-md text-xs transition ${
                lang === l.id
                  ? "bg-indigo-600 text-white font-medium"
                  : "border border-[var(--border-subtle)] bg-[var(--bg-canvas)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
              }`}
            >
              {l.label}
            </button>
          ))}
        </div>

        <div className="flex-1 min-h-0 p-4 overflow-hidden">
          {loading ? (
            <div className="text-xs text-[var(--text-muted)] p-4">Generating...</div>
          ) : (
            <CodeEditor value={code} language={cmLang(lang)} readOnly dark={dark} height="380px" />
          )}
        </div>
      </div>
    </div>
  );
};
