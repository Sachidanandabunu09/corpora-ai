export async function api<T>(path: string, body?: unknown, method = body === undefined ? "GET" : "POST", extra: Record<string, string> = {}): Promise<T> {
  const token = sessionStorage.getItem("token");
  const res = await fetch(`/api/v1${path}`, {
    method,
    headers: { "Content-Type": "application/json", ...extra, ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    if (res.status === 401 && token) {
      sessionStorage.removeItem("token");
      location.reload();
    }
    throw new Error(data?.error?.message ?? "The server could not be reached. Try again.");
  }
  return data as T;
}
export type Me = { id: string; full_name: string; email?: string; department: string; designation?: string | null; manager?: string | null; roles: string[] };
