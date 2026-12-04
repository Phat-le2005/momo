const overview = "/experience";
const localOrigin = "https://finresolve.online";

export function workspaceReturnPath(value?: string | null, currentTool?: string) {
  if (!value?.startsWith("/") || value.startsWith("//") || value.includes("\\")) return overview;
  if (Array.from(value).some((character) => character.charCodeAt(0) < 32)) return overview;
  const url = new URL(value, localOrigin);
  const withinWorkspace = url.pathname === overview || url.pathname.startsWith(overview + "/");
  if (url.origin !== localOrigin || !withinWorkspace || url.pathname === currentTool) return overview;
  return url.pathname + url.search + url.hash;
}

export function toolWithReturnPath(href: string, returnTo?: string) {
  if (!returnTo) return href;
  const url = new URL(href, localOrigin);
  url.searchParams.set("returnTo", workspaceReturnPath(returnTo));
  return url.pathname + url.search + url.hash;
}

export function demoTabHref(params: string, tab: "mission-control" | "agent-console") {
  const next = new URLSearchParams(params);
  next.set("tab", tab);
  next.delete("run");
  if (tab === "agent-console") next.set("source", "mission-control");
  else next.delete("source");
  return "/demo?" + next.toString();
}
