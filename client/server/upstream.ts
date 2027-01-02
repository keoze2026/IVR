/**
 * The one place that knows where Django is.
 */

export function apiBase(): string {
  return (process.env.IVR_API_BASE ?? "http://localhost:8000").replace(/\/+$/, "");
}

export function apiUrl(path: string): string {
  const clean = path.replace(/^\/+/, "");
  return `${apiBase()}/api/v1/${clean}`;
}

export async function safeJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return null;
  }
}
