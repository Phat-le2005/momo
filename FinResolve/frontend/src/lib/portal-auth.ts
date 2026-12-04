export const PORTAL_AUTH = "/api/v1/portal/auth";

export function portalDestination(value: string | null): string {
  if (!value?.startsWith("/") || value.startsWith("//") || value.includes("\\")
    || Array.from(value).some((character) => character.charCodeAt(0) < 32)) {
    return "/experience";
  }
  const origin = "https://admin.finresolve.online";
  const requested = new URL(value, origin);
  if (requested.origin !== origin || /^\/(login|api|_next)(\/|$)/.test(requested.pathname)) {
    return "/experience";
  }
  return requested.pathname + requested.search + requested.hash;
}
