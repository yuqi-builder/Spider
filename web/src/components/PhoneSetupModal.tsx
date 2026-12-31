import React, { useEffect, useState } from "react";
import { Copy, Download, RefreshCw, ShieldCheck, Smartphone, Terminal, X } from "lucide-react";
import { api } from "../api";
import type { SetupInfo } from "../types";

interface PhoneSetupModalProps {
  open: boolean;
  setup: SetupInfo | null;
  onRefresh: () => void;
  onToggleLan: () => void;
  onClose: () => void;
  onCopy: (text: string, label: string) => void;
  onToast: (msg: string) => void;
}

export const PhoneSetupModal: React.FC<PhoneSetupModalProps> = ({
  open,
  setup,
  onRefresh,
  onToggleLan,
  onClose,
  onCopy,
  onToast,
}) => {
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (open) onRefresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  if (!open) return null;

  const lanAddr = setup ? `${setup.lan_ip}:${setup.proxy_port}` : "127.0.0.1:8888";
  const execSnippet = `# 1-click capture any CLI / Node.js / Python / Go / Ruby command:\nspider exec -- curl https://httpbin.org/get\n\n# Or inject into your current shell:\neval "$(spider env)"`;

  const installOsCert = async () => {
    setBusy(true);
    try {
      const res = await api.post("/api/v1/setup/cert-install");
      onToast(`Trusted CA cert (${res.store})`);
    } catch (e: any) {
      onToast(e?.message || "Cert install failed");
    } finally {
      setBusy(false);
    }
  };

  const installIosSim = async (udid: string) => {
    setBusy(true);
    try {
      await api.post("/api/v1/setup/ios-sim/install-cert", { udid });
      onToast(`Installed CA cert into iOS Simulator`);
    } catch (e: any) {
      onToast(e?.message || "iOS Simulator install failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-[2px] p-4">
      <div className="w-full max-w-2xl max-h-[90vh] flex flex-col rounded-2xl border border-[var(--border-strong)] bg-[var(--bg-elevated)] shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-[var(--border-subtle)]">
          <h3 className="text-sm font-semibold flex items-center gap-2">
            <Smartphone className="w-4 h-4 text-indigo-500" />
            Connect Phone, Simulators &amp; Terminal
          </h3>
          <button type="button" onClick={onClose} className="p-1 rounded hover:bg-[var(--bg-hover)] text-[var(--text-muted)]">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-5 text-xs">
          {/* Top Grid: QR + Wi-Fi & Local Cert */}
          <div className="grid grid-cols-1 sm:grid-cols-[170px_1fr] gap-4">
            <div className="flex flex-col items-center p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
              <img
                src={`/api/v1/setup/qr?t=${Date.now()}`}
                alt="QR cert download"
                className="w-32 h-32 rounded-lg bg-white p-1.5 border border-[var(--border-subtle)]"
              />
              <div className="text-[11px] text-[var(--text-muted)] mt-2 text-center">Scan to install CA Cert</div>
              {setup?.cert_url && (
                <div className="font-mono text-[10.5px] text-indigo-600 dark:text-indigo-400 break-all text-center mt-0.5">
                  {setup.cert_url}
                </div>
              )}
            </div>

            <div className="space-y-3">
              <div>
                <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)] mb-1">
                  Wi-Fi Manual Proxy (iPhone / Android)
                </div>
                <div className="flex items-center gap-2">
                  <code className="px-2.5 py-1 rounded-md bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-xs font-semibold">
                    {lanAddr}
                  </code>
                  <button
                    type="button"
                    onClick={() => onCopy(lanAddr, "Copied LAN proxy")}
                    className="p-1.5 rounded border border-[var(--border-subtle)] hover:bg-[var(--bg-hover)]"
                  >
                    <Copy className="w-3.5 h-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={onToggleLan}
                    className={`px-2.5 py-1 rounded-md text-xs font-medium border ${
                      setup?.lan_enabled
                        ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400"
                        : "border-[var(--border-subtle)] hover:bg-[var(--bg-hover)]"
                    }`}
                  >
                    LAN Listen: {setup?.lan_enabled ? "ON (0.0.0.0)" : "OFF"}
                  </button>
                </div>
              </div>

              <div>
                <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)] mb-1">
                  Desktop CA Certificate (macOS / Windows)
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={installOsCert}
                    className="flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-indigo-600 hover:bg-indigo-700 text-white font-medium disabled:opacity-50"
                  >
                    <ShieldCheck className="w-3.5 h-3.5" /> Install &amp; Trust Local CA
                  </button>
                  <a
                    href="/api/v1/cert"
                    download="spider-ca-cert.crt"
                    className="flex items-center gap-1.5 px-3 py-1.5 rounded-md border border-[var(--border-subtle)] hover:bg-[var(--bg-hover)]"
                  >
                    <Download className="w-3.5 h-3.5" /> Download .crt
                  </a>
                </div>
              </div>

              {/* Booted iOS Simulators */}
              {setup?.platform === "darwin" && (
                <div>
                  <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)] mb-1">
                    <span>iOS Simulators (Xcode)</span>
                    <button type="button" onClick={onRefresh} className="text-indigo-500 flex items-center gap-1 normal-case font-normal">
                      <RefreshCw className="w-3 h-3" /> Refresh
                    </button>
                  </div>
                  {setup.ios_simulators?.length ? (
                    <div className="space-y-1">
                      {setup.ios_simulators.map((sim) => (
                        <div key={sim.udid} className="flex items-center justify-between px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
                          <div>
                            <span className="font-medium">{sim.name}</span>
                            <span className="text-[var(--text-muted)] ml-2 text-[11px]">{sim.runtime}</span>
                          </div>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => installIosSim(sim.udid)}
                            className="px-2 py-0.5 rounded bg-indigo-600 text-white text-[11px]"
                          >
                            1-Click Install Cert
                          </button>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="text-[var(--text-muted)]">No booted iOS Simulators detected.</div>
                  )}
                </div>
              )}
            </div>
          </div>

          {/* USB Android ADB */}
          <div>
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)] mb-1.5">
              <span>USB Android Devices (ADB)</span>
              <button type="button" onClick={onRefresh} className="text-indigo-500 normal-case font-normal">
                Refresh
              </button>
            </div>
            {setup?.adb_devices?.length ? (
              <div className="space-y-1.5">
                {setup.adb_devices.map((dev) => (
                  <div key={dev.serial} className="flex items-center justify-between px-3 py-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)]">
                    <div className="font-mono">
                      <strong>{dev.model}</strong> <span className="text-[var(--text-muted)]">({dev.serial}, Android {dev.android_version || "?"})</span>
                    </div>
                    <div className="flex gap-1.5">
                      <button
                        type="button"
                        onClick={async () => {
                          await api.post("/api/v1/setup/adb/push-cert", { serial: dev.serial });
                          onToast("Pushed cert to /sdcard/Download/");
                        }}
                        className="px-2 py-1 rounded border border-[var(--border-subtle)] bg-[var(--bg-canvas)] hover:bg-[var(--bg-hover)]"
                      >
                        Push Cert
                      </button>
                      <button
                        type="button"
                        onClick={async () => {
                          await api.post("/api/v1/setup/adb/reverse", { serial: dev.serial, enabled: true });
                          onToast("ADB reverse proxy ON");
                        }}
                        className="px-2 py-1 rounded bg-emerald-600 text-white"
                      >
                        USB Proxy ON
                      </button>
                      <button
                        type="button"
                        onClick={async () => {
                          await api.post("/api/v1/setup/adb/reverse", { serial: dev.serial, enabled: false });
                          onToast("ADB reverse proxy OFF");
                        }}
                        className="px-2 py-1 rounded border border-[var(--border-subtle)]"
                      >
                        OFF
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-[var(--text-muted)]">No USB Android devices connected via ADB.</div>
            )}
          </div>

          {/* Terminal Automatic Setup */}
          <div>
            <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)] mb-1.5">
              <span className="flex items-center gap-1.5">
                <Terminal className="w-3.5 h-3.5" /> Automatic Terminal Setup (Node.js / Python / Go / Ruby / cURL)
              </span>
              <button
                type="button"
                onClick={() => onCopy('eval "$(spider env)"', "Copied eval command")}
                className="text-indigo-500 normal-case font-normal"
              >
                Copy eval command
              </button>
            </div>
            <pre className="p-3 m-0 rounded-xl bg-[var(--bg-surface)] border border-[var(--border-subtle)] font-mono text-[11.5px] overflow-x-auto">
              {execSnippet}
            </pre>
          </div>
        </div>
      </div>
    </div>
  );
};
