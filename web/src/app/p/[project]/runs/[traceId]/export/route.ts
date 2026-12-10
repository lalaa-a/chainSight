import { cookies } from "next/headers";
import { NextResponse } from "next/server";

/**
 * Live mode: the evidence bundle exactly as the API sealed it (query-api §8), passed through with
 * its attachment and no-store headers. Mock mode builds the bundle in the browser instead.
 */
export async function GET(_: Request, { params }: RouteContext<"/p/[project]/runs/[traceId]/export">) {
  const base = process.env.CHAINSIGHT_API_URL;
  if (process.env.CHAINSIGHT_API_MODE !== "live" || !base) return new NextResponse(null, { status: 404 });
  const { project, traceId } = await params;
  const session = (await cookies()).get("cs_session")?.value;
  if (!session) return new NextResponse(null, { status: 401 });
  const upstream = await fetch(
    `${base}/api/v1/projects/${encodeURIComponent(project)}/runs/${encodeURIComponent(traceId)}/export`,
    { headers: { accept: "application/json", cookie: `cs_session=${session}` }, cache: "no-store" },
  );
  const headers = new Headers({ "cache-control": "no-store" });
  for (const name of ["content-type", "content-disposition"]) {
    const value = upstream.headers.get(name);
    if (value) headers.set(name, value);
  }
  return new NextResponse(upstream.body, { status: upstream.status, headers });
}
