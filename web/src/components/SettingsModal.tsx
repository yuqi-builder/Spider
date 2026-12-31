import React, { useEffect, useState } from "react";
import { Plus, Radar, Trash2, X } from "lucide-react";
import { api } from "../api";
import type { DnsSpoofEntry, ReverseProxyEntry, SpiderSettings } from "../types";

interface SettingsModalProps {
  open: boolean;
  initialTab?: string;
  settings: SpiderSettings | null;
  onClose: () => void;
  onSaved: (updated: SpiderSettings) => void;
  onToast: (msg: string) => void;
}

type SettingsTab = "general" | "upstream" | "network" | "security";

export const SettingsModal: React.FC<SettingsModalProps> = ({
  open,
  initialTab,
  settings,
  onClose,
  onSaved,
  onToast,
}) => {
  const [tab, setTab] = useState<SettingsTab>("general");
  const [form, setForm] = useState<SpiderSettings | null>(null);
  const [candidates, setCandidates] = useState<Array<{ url: string; source: string }>>([]);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (open && settings) {
      setForm(JSON.parse(JSON.stringify(settings)));
      setTab((initialTab as SettingsTab) || "general");
      setCandidates([]);
      setErr("");
    }
  }, [open, settings, initialTab]);

  if (!open || !form) return null;

  const linesToList = (s: string) =>
    s
      .split(/[\n,]+/)
      .map((x) => x.trim())
      .filter(Boolean);

  const detectUpstream = async () => {
    try {
      const res = await api.get("/api/v1/setup/detect-upstream");
      setCandidates(res.candidates || []);
      if (res.recommended) {
        setForm((f) => (f ? { ...f, upstream_proxy: res.recommended } : f));
        onToast(`Detected ${res.recommended}`);
      } else {
        onToast("No local proxy detected (Clash / Surge / V2Ray)");
      }
    } catch (e: any) {
      onToast(e?.message || "Detect failed");
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setErr("");
    try {
      const updated = await api.patch<SpiderSettings>("/api/v1/settings", form);
      onSaved(updated);
      onToast("Settings saved & hot-applied");
      onClose();
    } catch (e: any) {
      setErr(e?.message || "Failed to update settings");
    } finally {
      setSaving(false);
    }
  };

  const tabs: Array<{ id: SettingsTab; label: string }> = [
    { id: "general", label: "General & Filters" },
    { id: "upstream", label: "Upstream Proxy" },
    { id: "network", label: "Protocols & Network" },
    { id: "security", label: "Security & Certs" },
  ];

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-[2px] p-4">
      <div className="w-full max-w-3xl max-h-[88vh] flex flex-col rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-elevated)] shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-[var(--border-subtle)]">
          <h3 className="text-sm font-semibold">Settings</h3>
          <button type="button" onClick={onClose} className="p-1 rounded hover:bg-[var(--bg-hover)] text-[var(--text-muted)]">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex gap-1 px-5 py-2 border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]">
          {tabs.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`px-3 py-1 rounded-md text-xs font-medium transition ${
                tab === t.id
                  ? "bg-[var(--bg-selected)] text-indigo-600 dark:text-indigo-400"
                  : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        <form onSubmit={handleSave} className="flex-1 overflow-y-auto p-5 space-y-4 text-xs">
          {tab === "general" && (
            <div className="space-y-3.5">
              <div className="grid grid-cols-2 gap-3">
                <label className="block space-y-1">
                  <span className="font-medium text-[var(--text-secondary)]">Include Hosts / Focus (one per line)</span>
                  <textarea
                    rows={3}
                    value={form.include_hosts.join("\n")}
                    onChange={(e) => setForm({ ...form, include_hosts: linesToList(e.target.value) })}
                    placeholder="api.myapp.com"
                    className="w-full p-2 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="font-medium text-[var(--text-secondary)]">Exclude Hosts (one per line)</span>
                  <textarea
                    rows={3}
                    value={form.exclude_hosts.join("\n")}
                    onChange={(e) => setForm({ ...form, exclude_hosts: linesToList(e.target.value) })}
                    placeholder="*.google-analytics.com"
                    className="w-full p-2 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="font-medium text-[var(--text-secondary)]">Exclude Paths (one per line)</span>
                  <textarea
                    rows={3}
                    value={form.exclude_paths.join("\n")}
                    onChange={(e) => setForm({ ...form, exclude_paths: linesToList(e.target.value) })}
                    placeholder="/health"
                    className="w-full p-2 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="font-medium text-[var(--text-secondary)]">SSL Pass-through Hosts (bypass MITM)</span>
                  <textarea
                    rows={3}
                    value={form.ssl_passthrough.join("\n")}
                    onChange={(e) => setForm({ ...form, ssl_passthrough: linesToList(e.target.value) })}
                    placeholder="*.apple.com"
                    className="w-full p-2 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                  />
                </label>
              </div>
              <div className="grid grid-cols-3 gap-3 items-center">
                <label className="block space-y-1">
                  <span className="font-medium text-[var(--text-secondary)]">Max Stored Flows (0=∞)</span>
                  <input
                    type="number"
                    min={0}
                    value={form.max_flows}
                    onChange={(e) => setForm({ ...form, max_flows: Number(e.target.value) })}
                    className="w-full px-2.5 py-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="font-medium text-[var(--text-secondary)]">Default Session</span>
                  <input
                    value={form.active_session}
                    onChange={(e) => setForm({ ...form, active_session: e.target.value })}
                    className="w-full px-2.5 py-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                  />
                </label>
                <div className="space-y-1.5 pt-4">
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={form.exclude_static}
                      onChange={(e) => setForm({ ...form, exclude_static: e.target.checked })}
                    />
                    Exclude static assets
                  </label>
                  <label className="flex items-center gap-2 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={form.no_caching}
                      onChange={(e) => setForm({ ...form, no_caching: e.target.checked })}
                    />
                    No Caching (strip cache headers)
                  </label>
                </div>
              </div>
            </div>
          )}

          {tab === "upstream" && (
            <div className="space-y-3.5">
              <p className="text-[var(--text-muted)]">
                Chain Spider to Clash / Mihomo / Surge / V2Ray / Corporate HTTP proxy so capture and VPN/proxy coexist seamlessly.
              </p>
              <div className="space-y-1">
                <span className="font-medium text-[var(--text-secondary)]">Upstream HTTP / HTTPS Proxy URL (blank = direct)</span>
                <div className="flex gap-2">
                  <input
                    value={form.upstream_proxy}
                    onChange={(e) => setForm({ ...form, upstream_proxy: e.target.value })}
                    placeholder="http://127.0.0.1:7890"
                    className="flex-1 px-2.5 py-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                  />
                  <button
                    type="button"
                    onClick={detectUpstream}
                    className="flex items-center gap-1.5 px-3 py-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-surface)] hover:bg-[var(--bg-hover)]"
                  >
                    <Radar className="w-3.5 h-3.5 text-indigo-500" /> Detect Proxy
                  </button>
                </div>
                {candidates.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 pt-1.5">
                    {candidates.map((c) => (
                      <button
                        key={c.url}
                        type="button"
                        onClick={() => setForm({ ...form, upstream_proxy: c.url })}
                        className="px-2 py-0.5 rounded-full text-[11px] font-mono border border-indigo-500/30 bg-indigo-500/10 text-indigo-600 dark:text-indigo-300"
                      >
                        {c.source}: {c.url}
                      </button>
                    ))}
                  </div>
                )}
              </div>
              <div className="grid grid-cols-2 gap-3">
                <label className="block space-y-1">
                  <span className="font-medium text-[var(--text-secondary)]">Proxy Auth (user:password)</span>
                  <input
                    type="password"
                    value={form.upstream_auth}
                    onChange={(e) => setForm({ ...form, upstream_auth: e.target.value })}
                    className="w-full px-2.5 py-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="font-medium text-[var(--text-secondary)]">Bypass Hosts (direct connect)</span>
                  <input
                    value={form.upstream_bypass.join(", ")}
                    onChange={(e) => setForm({ ...form, upstream_bypass: linesToList(e.target.value) })}
                    className="w-full px-2.5 py-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                  />
                </label>
              </div>
            </div>
          )}

          {tab === "network" && (
            <div className="space-y-4">
              {/* Transparent Local Capture & SOCKS5 */}
              <div className="grid grid-cols-2 gap-3 p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]/40">
                <div className="space-y-2">
                  <label className="flex items-center gap-2 font-medium cursor-pointer">
                    <input
                      type="checkbox"
                      checked={form.local_capture}
                      onChange={(e) => setForm({ ...form, local_capture: e.target.checked })}
                    />
                    Transparent Local Capture (apps ignoring proxy)
                  </label>
                  <input
                    value={form.local_capture_apps.join(", ")}
                    onChange={(e) => setForm({ ...form, local_capture_apps: linesToList(e.target.value) })}
                    placeholder="Optional app filter: curl, node, python"
                    className="w-full px-2.5 py-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                  />
                </div>
                <label className="block space-y-1">
                  <span className="font-medium">SOCKS5 Proxy Port (0 = off, e.g. 8889)</span>
                  <input
                    type="number"
                    min={0}
                    max={65535}
                    value={form.socks_port}
                    onChange={(e) => setForm({ ...form, socks_port: Number(e.target.value) })}
                    className="w-full px-2.5 py-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                  />
                </label>
              </div>

              {/* Network Throttling */}
              <div className="p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]/40 space-y-2.5">
                <div className="flex items-center justify-between">
                  <label className="flex items-center gap-2 font-medium cursor-pointer">
                    <input
                      type="checkbox"
                      checked={form.throttle.enabled}
                      onChange={(e) => setForm({ ...form, throttle: { ...form.throttle, enabled: e.target.checked } })}
                    />
                    Network Conditions (Throttling &amp; Packet Loss)
                  </label>
                  <select
                    value={form.throttle.profile}
                    onChange={(e) => setForm({ ...form, throttle: { ...form.throttle, profile: e.target.value } })}
                    className="px-2 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                  >
                    <option value="4g">4G (50ms / 4 Mbps)</option>
                    <option value="3g">3G (150ms / 750 Kbps)</option>
                    <option value="slow_3g">Slow 3G (400ms / 400 Kbps / 1% loss)</option>
                    <option value="poor_wifi">Poor Wi-Fi (250ms / 1 Mbps / 5% loss)</option>
                    <option value="edge">EDGE (600ms / 240 Kbps / 2% loss)</option>
                    <option value="custom">Custom</option>
                  </select>
                </div>
                <div className="grid grid-cols-4 gap-2">
                  <label className="block space-y-1">
                    <span className="text-[10.5px] text-[var(--text-muted)]">Latency (ms)</span>
                    <input type="number" min={0} value={form.throttle.latency_ms} onChange={(e) => setForm({ ...form, throttle: { ...form.throttle, profile: "custom", latency_ms: Number(e.target.value) } })} className="w-full px-2 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono" />
                  </label>
                  <label className="block space-y-1">
                    <span className="text-[10.5px] text-[var(--text-muted)]">Down (Kbps)</span>
                    <input type="number" min={0} value={form.throttle.download_kbps} onChange={(e) => setForm({ ...form, throttle: { ...form.throttle, profile: "custom", download_kbps: Number(e.target.value) } })} className="w-full px-2 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono" />
                  </label>
                  <label className="block space-y-1">
                    <span className="text-[10.5px] text-[var(--text-muted)]">Up (Kbps)</span>
                    <input type="number" min={0} value={form.throttle.upload_kbps} onChange={(e) => setForm({ ...form, throttle: { ...form.throttle, profile: "custom", upload_kbps: Number(e.target.value) } })} className="w-full px-2 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono" />
                  </label>
                  <label className="block space-y-1">
                    <span className="text-[10.5px] text-[var(--text-muted)]">Loss (%)</span>
                    <input type="number" min={0} max={100} step={0.5} value={form.throttle.packet_loss_pct} onChange={(e) => setForm({ ...form, throttle: { ...form.throttle, profile: "custom", packet_loss_pct: Number(e.target.value) } })} className="w-full px-2 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono" />
                  </label>
                </div>
              </div>

              {/* DNS Spoofing */}
              <div className="p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]/40 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-medium">DNS Spoofing (Domain → IP, preserving Host &amp; SNI)</span>
                  <button
                    type="button"
                    onClick={() =>
                      setForm({
                        ...form,
                        dns_spoofing: [...form.dns_spoofing, { domain: "api.example.com", ip: "127.0.0.1", enabled: true }],
                      })
                    }
                    className="flex items-center gap-1 px-2 py-0.5 rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)]"
                  >
                    <Plus className="w-3 h-3" /> Add
                  </button>
                </div>
                {form.dns_spoofing.map((row: DnsSpoofEntry, i: number) => (
                  <div key={i} className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={row.enabled}
                      onChange={(e) => {
                        const next = [...form.dns_spoofing];
                        next[i] = { ...row, enabled: e.target.checked };
                        setForm({ ...form, dns_spoofing: next });
                      }}
                    />
                    <input
                      value={row.domain}
                      onChange={(e) => {
                        const next = [...form.dns_spoofing];
                        next[i] = { ...row, domain: e.target.value };
                        setForm({ ...form, dns_spoofing: next });
                      }}
                      placeholder="api.example.com"
                      className="flex-1 px-2 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                    />
                    <span className="text-[var(--text-muted)]">→</span>
                    <input
                      value={row.ip}
                      onChange={(e) => {
                        const next = [...form.dns_spoofing];
                        next[i] = { ...row, ip: e.target.value };
                        setForm({ ...form, dns_spoofing: next });
                      }}
                      placeholder="127.0.0.1"
                      className="w-36 px-2 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                    />
                    <button
                      type="button"
                      onClick={() => setForm({ ...form, dns_spoofing: form.dns_spoofing.filter((_, idx) => idx !== i) })}
                      className="p-1 text-rose-500"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))}
              </div>

              {/* Reverse Proxies */}
              <div className="p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]/40 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="font-medium">Reverse Proxy Ports</span>
                  <button
                    type="button"
                    onClick={() =>
                      setForm({
                        ...form,
                        reverse_proxies: [
                          ...form.reverse_proxies,
                          { listen_host: "127.0.0.1", listen_port: 8890, target: "https://httpbin.org", enabled: true },
                        ],
                      })
                    }
                    className="flex items-center gap-1 px-2 py-0.5 rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)]"
                  >
                    <Plus className="w-3 h-3" /> Add
                  </button>
                </div>
                {form.reverse_proxies.map((row: ReverseProxyEntry, i: number) => (
                  <div key={i} className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={row.enabled}
                      onChange={(e) => {
                        const next = [...form.reverse_proxies];
                        next[i] = { ...row, enabled: e.target.checked };
                        setForm({ ...form, reverse_proxies: next });
                      }}
                    />
                    <input
                      type="number"
                      value={row.listen_port}
                      onChange={(e) => {
                        const next = [...form.reverse_proxies];
                        next[i] = { ...row, listen_port: Number(e.target.value) };
                        setForm({ ...form, reverse_proxies: next });
                      }}
                      className="w-24 px-2 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                    />
                    <span className="text-[var(--text-muted)]">→</span>
                    <input
                      value={row.target}
                      onChange={(e) => {
                        const next = [...form.reverse_proxies];
                        next[i] = { ...row, target: e.target.value };
                        setForm({ ...form, reverse_proxies: next });
                      }}
                      placeholder="https://api.example.com"
                      className="flex-1 px-2 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                    />
                    <button
                      type="button"
                      onClick={() => setForm({ ...form, reverse_proxies: form.reverse_proxies.filter((_, idx) => idx !== i) })}
                      className="p-1 text-rose-500"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}

          {tab === "security" && (
            <div className="space-y-4">
              <div className="p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]/40 space-y-2.5">
                <div className="font-medium">LAN Access Control (IP Allowlist / Blocklist)</div>
                <div className="flex items-center gap-3">
                  <select
                    value={form.access_control.mode}
                    onChange={(e) =>
                      setForm({ ...form, access_control: { ...form.access_control, mode: e.target.value as any } })
                    }
                    className="px-2.5 py-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)]"
                  >
                    <option value="allow_all">Allow All Devices</option>
                    <option value="allow_list">Allow Only Listed IPs</option>
                    <option value="block_list">Block Listed IPs</option>
                  </select>
                  <input
                    value={form.access_control.ips.join(", ")}
                    onChange={(e) =>
                      setForm({ ...form, access_control: { ...form.access_control, ips: linesToList(e.target.value) } })
                    }
                    placeholder="192.168.1.*, 10.0.0.15"
                    className="flex-1 px-2.5 py-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <label className="block space-y-1">
                  <span className="font-medium text-[var(--text-secondary)]">Client Certificates Path (mTLS PEM / dir)</span>
                  <input
                    value={form.client_certs}
                    onChange={(e) => setForm({ ...form, client_certs: e.target.value })}
                    placeholder="~/.spider/client.pem"
                    className="w-full px-2.5 py-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="font-medium text-[var(--text-secondary)]">TLS Key Logging Path (Wireshark SSLKEYLOGFILE)</span>
                  <input
                    value={form.tls_keylog_path}
                    onChange={(e) => setForm({ ...form, tls_keylog_path: e.target.value })}
                    placeholder="~/.spider/sslkeylog.txt"
                    className="w-full px-2.5 py-1.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] font-mono"
                  />
                </label>
              </div>

              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={form.redact}
                  onChange={(e) => setForm({ ...form, redact: e.target.checked })}
                />
                Auto-redact secrets (Authorization, Cookie, password, token) for API &amp; MCP consumers
              </label>
            </div>
          )}

          {err && <div className="p-2.5 rounded-lg bg-rose-500/10 text-rose-600 border border-rose-500/30">{err}</div>}

          <div className="flex justify-end gap-2 pt-3 border-t border-[var(--border-subtle)]">
            <button type="button" onClick={onClose} className="px-3.5 py-1.5 rounded-md border border-[var(--border-subtle)] hover:bg-[var(--bg-hover)]">
              Cancel
            </button>
            <button type="submit" disabled={saving} className="px-4 py-1.5 rounded-md bg-indigo-600 hover:bg-indigo-700 text-white font-medium disabled:opacity-50">
              {saving ? "Applying..." : "Save Settings"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
