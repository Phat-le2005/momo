import "server-only";
import { cache } from "react";
import type { PolicyMeta } from "./policy-center";

export async function fetchPolicy<T>(path: string, params?: URLSearchParams): Promise<T | null> {
  const origin = process.env.FINRESOLVE_POLICY_API_ORIGIN || "http://127.0.0.1:8000";
  const query = params?.size ? `?${params.toString()}` : "";
  const response = await fetch(`${origin.replace(/\/$/, "")}/api/v1/public/${path}${query}`, {
    signal: AbortSignal.timeout(5000),
    redirect: "error",
    cache: "no-store",
  });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error("Public policy API unavailable");
  return await response.json() as T;
}

export const fetchPolicyMeta = cache(() => fetchPolicy<PolicyMeta>("policies/meta"));

export type Search = Record<string, string | string[] | undefined>;
export function scalar(query: Search, name: string): string {
  const value = query[name];
  return typeof value === "string" ? value : "";
}
