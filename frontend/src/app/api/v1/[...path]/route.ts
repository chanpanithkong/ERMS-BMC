import { NextRequest, NextResponse } from "next/server";

const BACKEND_INTERNAL_URL = process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8000";

async function proxyRequest(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> }
) {
  const { path } = await context.params;
  const search = req.nextUrl.search || "";
  const targetUrl = `${BACKEND_INTERNAL_URL}/api/v1/${path.join("/")}${search}`;

  const headers = new Headers();
  const forwardHeaders = ["authorization", "content-type", "cookie", "x-request-id", "if-match", "idempotency-key", "x-requested-with", "user-agent"];
  for (const h of forwardHeaders) {
    const val = req.headers.get(h);
    if (val) headers.set(h, val);
  }

  const init: RequestInit = {
    method: req.method,
    headers,
  };

  if (!["GET", "HEAD"].includes(req.method)) {
    init.body = await req.arrayBuffer();
  }

  try {
    const upstream = await fetch(targetUrl, init);
    const respHeaders = new Headers();
    const copyHeaders = ["content-type", "content-disposition", "set-cookie", "x-request-id", "cache-control", "retry-after"];
    for (const h of copyHeaders) {
      const val = upstream.headers.get(h);
      if (val) respHeaders.set(h, val);
    }

    const body = await upstream.arrayBuffer();
    return new NextResponse(body, {
      status: upstream.status,
      headers: respHeaders,
    });
  } catch {
    return NextResponse.json(
      {
        success: false,
        error: {
          code: "ERR_PROXY_UNREACHABLE",
          message: "The server is not available. Try again in a moment.",
          message_km: "ម៉ាស៊ីនមេមិនដំណើរការ សូមព្យាយាមម្តងទៀត",
        },
      },
      { status: 502 }
    );
  }
}

export const GET = proxyRequest;
export const POST = proxyRequest;
export const PUT = proxyRequest;
export const PATCH = proxyRequest;
export const DELETE = proxyRequest;
