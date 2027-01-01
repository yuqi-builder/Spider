export interface LlmSummary {
  provider: string;
  model: string;
  stream: boolean;
  input_tokens?: number | null;
  output_tokens?: number | null;
  total_tokens?: number | null;
  tool_calls?: number;
  estimated_cost_usd?: number | null;
}

export interface LlmDetail {
  provider: string;
  model: string;
  stream: boolean;
  system: string[];
  messages: Array<{ role: string; content: string; tool_calls?: any[]; tool_call_id?: string }>;
  tools: string[];
  assistant_text: string;
  thinking_text: string;
  assistant_tool_calls: Array<{ id: string; name: string; arguments: string }>;
  finish_reason?: string | null;
  usage: {
    input_tokens?: number | null;
    output_tokens?: number | null;
    total_tokens?: number | null;
  };
  estimated_cost_usd?: number | null;
}

export interface FlowSummary {
  id: string;
  time: number;
  method: string;
  url: string;
  host: string;
  path: string;
  status: number | null;
  ms: number | null;
  size: number;
  type: string | null;
  session: string;
  mocked_by?: string;
  mapped_to?: string;
  is_websocket?: boolean;
  ws_count?: number;
  error?: string;
  llm?: LlmSummary;
  match_context?: string;
}

export interface BodyView {
  size: number;
  text?: string;
  binary?: boolean;
  base64?: string;
  truncated?: boolean;
  full_size?: number;
  note?: string;
  sse_events?: Array<{ event: string; id?: string; data: string; json?: unknown }>;
}

export interface MultipartPart {
  index: number;
  name: string;
  filename: string | null;
  content_type: string;
  content_disposition: string;
  size: number;
  text?: string;
  binary?: boolean;
}

export interface GraphQLInfo {
  operationName: string;
  operationType: "query" | "mutation" | "subscription";
  query: string;
  variables?: unknown;
}

export interface CookieItem {
  name: string;
  value: string;
  domain?: string;
  path?: string;
  expires?: string;
  httpOnly?: boolean;
  secure?: boolean;
  sameSite?: string;
}

export interface FlowDetail extends Omit<FlowSummary, "llm"> {
  ts_end?: number;
  http_version?: string;
  req_size?: number;
  redacted?: boolean;
  llm?: LlmDetail;
  request?: {
    headers?: [string, string][];
    cookies?: CookieItem[];
    query_params?: Array<{ name: string; value: string }>;
    body?: BodyView;
    multipart?: MultipartPart[];
    graphql?: GraphQLInfo;
  };
  response?: {
    headers?: [string, string][];
    cookies?: CookieItem[];
    body?: BodyView;
  };
}

export interface WSMessage {
  seq: number;
  ts: number;
  direction: "client" | "server";
  is_text: boolean;
  text?: string | null;
  base64?: string;
  size: number;
  truncated?: boolean;
  dropped?: boolean;
  mocked_by?: string;
}

export interface RuleItem {
  id: string;
  name: string | null;
  group: string | null;
  session: string | null;
  status: "active" | "disabled" | "exhausted" | "expired";
  enabled: boolean;
  priority: number;
  hits: number;
  times: number | null;
  ttl_remaining: number | null;
  source: string;
  match_spec: string;
  summary: string;
  match: Record<string, any>;
  action: Record<string, any>;
}

export interface BreakpointRule {
  id: string;
  name: string | null;
  match: Record<string, any>;
  match_spec: string;
  on_request: boolean;
  on_response: boolean;
  enabled: boolean;
  hits: number;
  source: string;
  created_at: number;
}

export interface PendingBreakpoint {
  id: string;
  breakpoint_id: string;
  phase: "request" | "response";
  paused_at: number;
  request: {
    method: string;
    url: string;
    scheme: string;
    host: string;
    port: number;
    path: string;
    headers: [string, string][];
    body: string | null;
    body_b64: string | null;
    size: number;
  };
  response?: {
    status: number;
    headers: [string, string][];
    body: string | null;
    body_b64: string | null;
    size: number;
  };
}

export interface ScriptItem {
  id: string;
  name: string;
  lang: "python" | "js";
  match: Record<string, any>;
  match_spec: string;
  code: string;
  enabled: boolean;
  hits: number;
  last_error: string | null;
  detected_hooks: string[];
  source: string;
  created_at: number;
  updated_at: number;
}

export interface ScriptLogEntry {
  seq: number;
  script_id: string;
  level: string;
  message: string;
  ts: number;
}

export interface MarkItem {
  id: string;
  name: string;
  session: string;
  flow_seq: number;
  ts: number;
}

export interface ReverseProxyEntry {
  listen_host: string;
  listen_port: number;
  target: string;
  enabled: boolean;
}

export interface DnsSpoofEntry {
  domain: string;
  ip: string;
  enabled: boolean;
}

export interface SpiderSettings {
  recording: boolean;
  no_caching: boolean;
  lan_enabled: boolean | null;
  upstream_proxy: string;
  upstream_auth: string;
  upstream_bypass: string[];
  ssl_passthrough: string[];
  include_hosts: string[];
  exclude_hosts: string[];
  exclude_paths: string[];
  exclude_static: boolean;
  max_flows: number;
  redact: boolean;
  redact_headers: string[];
  redact_fields: string[];
  active_session: string;
  local_capture: boolean;
  local_capture_apps: string[];
  socks_port: number;
  reverse_proxies: ReverseProxyEntry[];
  dns_spoofing: DnsSpoofEntry[];
  access_control: {
    mode: "allow_all" | "allow_list" | "block_list";
    ips: string[];
  };
  throttle: {
    enabled: boolean;
    profile: string;
    latency_ms: number;
    download_kbps: number;
    upload_kbps: number;
    packet_loss_pct: number;
    hosts: string[];
  };
  client_certs: string;
  tls_keylog_path: string;
}

export interface SpiderStatus {
  version: string;
  pid: number;
  proxy: string;
  proxy_host: string;
  proxy_port: number;
  ui: string;
  uptime_s: number;
  flows: number;
  rules: { total: number; active: number };
  breakpoints: { total: number; enabled: number; pending: number };
  scripts: { total: number; enabled: number };
  recording: boolean;
  no_caching: boolean;
  local_capture: boolean;
  socks_port: number;
  throttle_enabled: boolean;
  redact: boolean;
  upstream_proxy: string;
  active_session: string;
  sessions: string[];
  cert: string;
}

export interface SetupInfo {
  platform: string;
  lan_ip: string;
  proxy_host: string;
  proxy_port: number;
  lan_enabled: boolean;
  sysproxy: { enabled: boolean; supported: boolean; proxy?: string; services?: string[] };
  cert_port: number;
  cert_url: string | null;
  cert_path: string;
  adb_devices: Array<{ serial: string; model: string; android_version: string }>;
  ios_simulators: Array<{ udid: string; name: string; runtime: string }>;
  exec_env: Record<string, string>;
}

export type ActiveTab = "flows" | "rules" | "breakpoints" | "scripts";
export type InspectorLayout = "split" | "vertical" | "single";
