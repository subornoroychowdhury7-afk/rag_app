export const AUTH_URL = (
  process.env.NEXT_PUBLIC_AUTH_URL ?? ""
).replace(/\/+$/, "");

/** Returns true when an external PHP Auth Portal URL is configured. */
export function isExternalAuthEnabled(): boolean {
  return AUTH_URL.length > 0;
}

export interface AuthUser {
  id: number;
  name: string;
  email: string;
  role: "user" | "admin" | string;
}

export interface AuthSession {
  user: AuthUser;
  logoutToken: string;
  workspaceToken: string;
  workspaceExpiresAt: number;
}

const STORAGE_KEY = "docqa_auth_session_v1";
const POST_AUTH_KEY = "docqa_post_auth_view_v1";
export function getStoredAuth(): AuthSession | null {
  if (typeof window === "undefined" || !AUTH_URL) return null;
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as AuthSession;
    if (parsed?.user?.id && parsed?.user?.email && parsed?.logoutToken &&
        typeof parsed.workspaceToken === "string" && parsed.workspaceToken &&
        Number.isSafeInteger(parsed.workspaceExpiresAt) && parsed.workspaceExpiresAt * 1000 > Date.now()) {
      return parsed;
    }
  } catch {
    // Ignore malformed sessionStorage payloads
  }
  return null;
}

export function saveStoredAuth(session: AuthSession): void {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(session));
  } catch {
    // Ignore storage quota errors
  }
}

export function clearStoredAuth(): void {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // Ignore storage errors
  }
}

export function savePostAuthView(target: "app" | "landing"): void {
  if (typeof window === "undefined") return;
  try {
    sessionStorage.setItem(POST_AUTH_KEY, target);
  } catch {
    // Ignore storage errors
  }
}

export function consumePostAuthView(): "app" | "landing" | null {
  if (typeof window === "undefined") return null;
  try {
    const val = sessionStorage.getItem(POST_AUTH_KEY);
    sessionStorage.removeItem(POST_AUTH_KEY);
    if (val === "app" || val === "landing") return val;
  } catch {
    // Ignore storage errors
  }
  return null;
}

export async function verifySsoToken(
  token: string,
  signal?: AbortSignal
): Promise<AuthSession> {
  if (!AUTH_URL) {
    throw new Error("Auth Portal URL is not configured.");
  }

  const res = await fetch(`${AUTH_URL}/api/verify_sso.php`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token }),
    signal,
  });

  const data = (await res.json().catch(() => null)) as {
    valid?: boolean;
    user?: AuthUser;
    logout_token?: string;
    workspace_token?: string;
    workspace_expires_at?: number;
    error?: string;
  } | null;

  if (!res.ok || !data?.valid || !data.user || !data.logout_token ||
      typeof data.workspace_token !== "string" || !data.workspace_token ||
      typeof data.workspace_expires_at !== "number" || !Number.isSafeInteger(data.workspace_expires_at) ||
      data.workspace_expires_at * 1000 <= Date.now()) {
    throw new Error(data?.error || "Authentication token expired or invalid.");
  }

  return {
    user: data.user,
    logoutToken: data.logout_token,
    workspaceToken: data.workspace_token,
    workspaceExpiresAt: data.workspace_expires_at,
  };
}

export function getAuthLoginUrl(tab: "login" | "register" = "login"): string {
  const params = new URLSearchParams({ next: "docqa" });
  if (tab === "register") {
    params.set("tab", "register");
  }
  return `${AUTH_URL}/index.php?${params.toString()}`;
}

export function getAuthLogoutUrl(logoutToken?: string): string {
  if (!AUTH_URL) return "/";
  if (!logoutToken) {
    return `${AUTH_URL}/index.php?next=docqa`;
  }
  return `${AUTH_URL}/actions/sso_logout.php?token=${encodeURIComponent(logoutToken)}&next=docqa`;
}
