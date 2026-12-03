const path = "/api/v1/platform/status";

export async function GET(request: Request) {
  const headers = new Headers({ "Cache-Control": "no-store" });
  const origin = process.env.FINRESOLVE_POLICY_API_ORIGIN || "http://127.0.0.1:8000";

  try {
    const target = new URL(path, origin);
    target.search = new URL(request.url).search;
    const authorization = request.headers.get("authorization");
    const upstream = await fetch(target, {
      headers: authorization ? { Authorization: authorization } : undefined,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(8000),
    });
    // The workspace handles 401 inline. A Basic challenge would open a browser modal.
    const contentType = upstream.headers.get("Content-Type");
    if (contentType) headers.set("Content-Type", contentType);
    return new Response(upstream.body, { status: upstream.status, headers });
  } catch {
    return Response.json({ detail: "PLATFORM_UNAVAILABLE" }, { status: 502, headers });
  }
}
