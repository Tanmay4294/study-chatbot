export type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

export type ApiOptions = {
  method?: Method;
  body?: object | FormData | null;
  headers?: HeadersInit;
  signal?: AbortSignal;
};

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function csrfToken(): string {
  return (
    document.cookie
      .split("; ")
      .find((cookie) => cookie.startsWith("csrf="))
      ?.slice(5) ?? ""
  );
}

function errorMessage(data: unknown, status: number): string {
  if (data && typeof data === "object" && "detail" in data) {
    const detail = (data as { detail: unknown }).detail;
    if (typeof detail === "string" && detail) return detail;
    if (Array.isArray(detail)) {
      const parts = detail
        .map((item) =>
          item && typeof item === "object" && "msg" in item
            ? String((item as { msg: unknown }).msg)
            : String(item),
        )
        .filter(Boolean);
      if (parts.length) return parts.join("; ");
    }
  }
  return status === 422
    ? "Please check your details and try again."
    : `Request failed (${status})`;
}

export async function ensureCsrf(): Promise<void> {
  if (csrfToken()) return;
  const res = await fetch("/api/auth/csrf", {
    credentials: "same-origin",
    cache: "no-store",
  });
  if (!res.ok) throw await readError(res);
}

async function readError(res: Response): Promise<ApiError> {
  const data: unknown = await res.json().catch(() => null);
  return new ApiError(errorMessage(data, res.status), res.status);
}

export async function request<T>(
  path: string,
  options: ApiOptions = {},
): Promise<T> {
  const method = options.method ?? "GET";
  const headers = new Headers(options.headers);
  const body = options.body;
  if (method !== "GET") headers.set("X-CSRF-Token", csrfToken());
  if (body !== undefined && body !== null && !(body instanceof FormData))
    headers.set("Content-Type", "application/json");
  const res = await fetch("/api" + path, {
    method,
    credentials: "same-origin",
    headers,
    body:
      body === undefined || body === null
        ? undefined
        : body instanceof FormData
          ? body
          : JSON.stringify(body),
    cache: "no-store",
    signal: options.signal,
  });
  if (res.status === 401 && !path.startsWith("/auth/"))
    window.location.assign("/login");
  if (!res.ok) throw await readError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export function api<T = unknown>(
  path: string,
  body?: object | FormData | null,
): Promise<T> {
  return body === undefined
    ? request<T>(path, { method: "GET" })
    : request<T>(path, { method: "POST", body });
}

export async function stream<T>(
  path: string,
  body: object,
  onEvent: (event: string, data: Record<string, unknown>) => void,
): Promise<T> {
  const res = await fetch("/api" + path, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken() },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (res.status === 401 && !path.startsWith("/auth/"))
    window.location.assign("/login");
  if (!res.ok) throw await readError(res);
  if (!res.body) throw new Error("The server returned no stream.");
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let final: T | undefined;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let end: number;
      while ((end = buffer.indexOf("\n\n")) >= 0) {
        const block = buffer.slice(0, end);
        buffer = buffer.slice(end + 2);
        const lines = block.split("\n");
        const eventLine = lines.find((line) => line.startsWith("event: "));
        const dataLine = lines.find((line) => line.startsWith("data: "));
        if (!eventLine || !dataLine) continue;
        const event = eventLine.slice(7).trim();
        const data = JSON.parse(dataLine.slice(6)) as Record<string, unknown>;
        if (event === "error") {
          throw new ApiError(
            typeof data.message === "string"
              ? data.message
              : "The request failed.",
            res.status,
          );
        }
        if (event === "final") final = data as unknown as T;
        onEvent(event, data);
      }
    }
  } finally {
    reader.releaseLock();
  }
  if (final === undefined)
    throw new Error(
      "Connection interrupted. Reopen the conversation to check its history.",
    );
  return final;
}
