import { NextResponse } from "next/server";
import { apiBase, isProjectSlug, sessionToken } from "@/lib/api/upstream";

/**
 * Live mode: the evidence bundle exactly as the API sealed it (query-api §8), passed through with
 * its attachment and no-store headers. Mock mode builds the bundle in the browser instead.
 *
 * The link has no `download` attribute: the API's `attachment` disposition saves the bundle, and an
 * error answer (which has none) shows as a page instead of being saved as if it were the bundle.
 */
export async function GET(request: Request, { params }: RouteContext<"/p/[project]/runs/[traceId]/export">) {
  if (process.env.CHAINSIGHT_API_MODE !== "live") return new NextResponse(null, { status: 404 });
  const { project, traceId } = await params;
  if (!isProjectSlug(project) || !/^[0-9a-f]{32}$/.test(traceId)) return failure(404, "No such run.");
  const runPage = `/p/${encodeURIComponent(project)}/runs/${encodeURIComponent(traceId)}`;
  const signIn = () => NextResponse.redirect(new URL(`/login?next=${encodeURIComponent(runPage)}`, request.url));
  const session = await sessionToken();
  if (!session) return signIn();

  let upstream: Response;
  try {
    upstream = await fetch(`${apiBase()}/api/v1/projects/${encodeURIComponent(project)}/runs/${encodeURIComponent(traceId)}/export`, {
      headers: { accept: "application/json", cookie: `cs_session=${session}` },
      cache: "no-store",
      signal: AbortSignal.timeout(30_000),
    });
  } catch {
    return failure(502, "ChainSight's API did not answer. Go back and try the export again.");
  }
  if (upstream.status === 401) return signIn();
  if (upstream.status === 404) return failure(404, "This run is not in the project, or its detail has passed retention.");
  if (!upstream.ok) return failure(502, `The export failed (API status ${upstream.status}). Try again in a moment.`);

  const headers = new Headers({ "cache-control": "no-store" });
  for (const name of ["content-type", "content-disposition"]) {
    const value = upstream.headers.get(name);
    if (value) headers.set(name, value);
  }
  return new NextResponse(upstream.body, { status: 200, headers });
}

function failure(status: number, message: string) {
  return new NextResponse(message, { status, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" } });
}
