export class ApiError extends Error {
  code: string;
  status: number;
  constructor(message: string, code = "ERROR", status = 400) {
    super(message);
    this.code = code;
    this.status = status;
  }
}

async function handleResp<T>(res: Response): Promise<T> {
  const ct = res.headers.get("content-type") || "";
  if (ct.includes("application/json")) {
    const data = await res.json();
    if (!res.ok) {
      const err = data?.error;
      throw new ApiError(err?.message || res.statusText, err?.code || "ERROR", res.status);
    }
    return data as T;
  }
  const txt = await res.text();
  if (!res.ok) {
    throw new ApiError(txt || res.statusText, "ERROR", res.status);
  }
  return txt as unknown as T;
}

function withParams(url: string, params?: Record<string, string | number | boolean | null | undefined>): string {
  if (!params) return url;
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") {
      sp.set(k, String(v));
    }
  }
  const qs = sp.toString();
  return qs ? `${url}?${qs}` : url;
}

export const api = {
  get<T = any>(url: string, params?: Record<string, any>): Promise<T> {
    return fetch(withParams(url, params), {
      credentials: "same-origin",
      headers: { "X-Spider-Client": "web" },
    }).then(handleResp<T>);
  },
  post<T = any>(url: string, body?: unknown, params?: Record<string, any>): Promise<T> {
    return fetch(withParams(url, params), {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Spider-Client": "web" },
      body: body !== undefined ? JSON.stringify(body) : "{}",
    }).then(handleResp<T>);
  },
  patch<T = any>(url: string, body?: unknown): Promise<T> {
    return fetch(url, {
      method: "PATCH",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-Spider-Client": "web" },
      body: body !== undefined ? JSON.stringify(body) : "{}",
    }).then(handleResp<T>);
  },
  delete<T = any>(url: string, params?: Record<string, any>): Promise<T> {
    return fetch(withParams(url, params), {
      method: "DELETE",
      credentials: "same-origin",
      headers: { "X-Spider-Client": "web" },
    }).then(handleResp<T>);
  },
};
