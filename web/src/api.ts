export async function api<T>(path: string, body?: object): Promise<T> {
  const headers = new Headers();
  if (body) {
    if (!(body instanceof FormData))
      headers.set("Content-Type", "application/json");
    headers.set(
      "X-CSRF-Token",
      document.cookie
        .split("; ")
        .find((c) => c.startsWith("csrf="))
        ?.slice(5) ?? "",
    );
  }
  const res = await fetch("/api" + path, {
    method: body ? "POST" : "GET",
    credentials: "same-origin",
    headers,
    body: body instanceof FormData ? body : JSON.stringify(body),
    cache: "no-store",
  });
  if (!res.ok) {
    if (res.status === 401 && !path.startsWith("/auth/"))
      window.location.assign("/login");
    const error = await res.json().catch(() => ({}));
    throw new Error(
      typeof error.detail === "string"
        ? error.detail
        : "Please check your details and try again.",
    );
  }
  return res.json();
}
