import { NextRequest, NextResponse } from "next/server";

const publicRoutes = [
  "/",
  "/landing",
  "/login",
  "/public-login",
  "/public-account",
  "/signup",
  "/setup",
  "/public-chat",
];

function isPublicRoute(pathname: string): boolean {
  return publicRoutes.some(
    (route) => pathname === route || pathname.startsWith(`${route}/`),
  );
}

function redirectTo(path: string, request: NextRequest): NextResponse {
  return NextResponse.redirect(new URL(path, request.url));
}

export async function middleware(request: NextRequest): Promise<NextResponse> {
  const { pathname } = request.nextUrl;
  if (isPublicRoute(pathname)) return NextResponse.next();

  const token = request.cookies.get("bhairav_access_token")?.value;
  if (!token) {
    return redirectTo("/", request);
  }

  const apiBaseUrl = process.env.API_BASE_URL ?? "http://localhost:8000";
  let response: Response;
  try {
    response = await fetch(new URL("/api/v1/auth/me", apiBaseUrl), {
      headers: { Cookie: `bhairav_access_token=${encodeURIComponent(token)}` },
      cache: "no-store",
    });
  } catch (error: unknown) {
    console.error("Could not verify the Bhairav session for this page.", error);
    return NextResponse.json(
      { error: "Authentication service is temporarily unavailable." },
      { status: 503 },
    );
  }
  if (response.status === 401 || response.status === 403) {
    return redirectTo(pathname === "/" ? "/landing" : "/", request);
  }
  if (!response.ok) {
    return NextResponse.json(
      { error: "Could not verify the Bhairav session for this page." },
      { status: 503 },
    );
  }

  const currentUser: unknown = await response.json().catch(() => null);
  if (
    typeof currentUser !== "object" ||
    currentUser === null ||
    !("role" in currentUser) ||
    typeof currentUser.role !== "string"
  ) {
    return NextResponse.json(
      { error: "The authentication service returned an invalid session response." },
      { status: 503 },
    );
  }
  const role = currentUser.role;
  if (pathname.startsWith("/public-chat")) {
    return ["OWNER", "PUBLIC", "MEMBER"].includes(role)
      ? NextResponse.next()
      : redirectTo("/", request);
  }
  if (pathname.startsWith("/saas-admin")) {
    return role === "SUPER_ADMIN"
      ? NextResponse.next()
      : redirectTo("/landing", request);
  }
  if (role !== "OWNER") {
    return redirectTo(pathname === "/" ? "/landing" : "/", request);
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/", "/((?!api/|_next/|favicon.ico).*)"],
};
