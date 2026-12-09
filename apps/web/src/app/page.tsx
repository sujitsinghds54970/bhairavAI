import { cookies } from "next/headers";
import { getServerSession } from "next-auth";
import { redirect } from "next/navigation";
import { PublicLanding } from "@/components/public/PublicLanding";
import { authOptions } from "@/lib/auth";

export default async function HomePage(): Promise<React.JSX.Element> {
  const session = await getServerSession(authOptions);
  if (session?.user?.role === "OWNER") redirect("/dashboard");
  if (session?.user?.role === "PUBLIC" || session?.user?.role === "MEMBER") {
    redirect("/public-chat");
  }

  const accessToken = (await cookies()).get("bhairav_access_token")?.value;
  if (accessToken) {
    const apiBaseUrl = process.env.API_BASE_URL ?? "http://localhost:8000";
    const response = await fetch(new URL("/api/v1/auth/me", apiBaseUrl), {
      headers: { Cookie: `bhairav_access_token=${encodeURIComponent(accessToken)}` },
      cache: "no-store",
    });
    if (response.ok) {
      const currentUser: unknown = await response.json();
      if (
        typeof currentUser === "object" &&
        currentUser !== null &&
        "role" in currentUser &&
        typeof currentUser.role === "string"
      ) {
        if (currentUser.role === "OWNER") redirect("/dashboard");
        if (currentUser.role === "PUBLIC" || currentUser.role === "MEMBER") {
          redirect("/public-chat");
        }
      }
    } else if (response.status !== 401 && response.status !== 403) {
      throw new Error(`Could not verify the current user (HTTP ${response.status}).`);
    }
  }
  return <PublicLanding />;
}
