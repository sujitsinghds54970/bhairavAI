import GoogleProvider from "next-auth/providers/google";
import type { Account, NextAuthOptions, Profile } from "next-auth";
import type { JWT } from "next-auth/jwt";
import { createHmac } from "node:crypto";

interface SocialUser {
  id: string;
  email: string;
  full_name: string;
  role: string;
  tenant_id: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function signSocialIdentity(
  account: Account,
  profile: Profile,
): string {
  const secret = process.env.NEXTAUTH_SECRET;
  if (!secret) throw new Error("NEXTAUTH_SECRET is required for social login.");

  const profileData: Record<string, unknown> = Object.fromEntries(
    Object.entries(profile),
  );
  const email = typeof profileData.email === "string" ? profileData.email : null;
  const verified = profileData.email_verified;
  const now = Math.floor(Date.now() / 1000);
  const header = Buffer.from(JSON.stringify({ alg: "HS256", typ: "JWT" })).toString("base64url");
  const payload = Buffer.from(
    JSON.stringify({
      iss: "bhairav-web",
      aud: "bhairav-api-social",
      iat: now,
      exp: now + 120,
      provider: account.provider,
      sub: account.providerAccountId,
      email,
      email_verified: verified === true || verified === "true",
      name: typeof profileData.name === "string" ? profileData.name : null,
    }),
  ).toString("base64url");
  const unsigned = `${header}.${payload}`;
  const signature = createHmac("sha256", secret).update(unsigned).digest("base64url");
  return `${unsigned}.${signature}`;
}

async function provisionPublicUser(
  account: Account,
  profile: Profile,
): Promise<SocialUser> {
  const apiBaseUrl = process.env.API_BASE_URL ?? "http://localhost:8000";
  const response = await fetch(new URL("/api/v1/auth/social", apiBaseUrl), {
    method: "POST",
    headers: {
      Authorization: `Bearer ${signSocialIdentity(account, profile)}`,
      Accept: "application/json",
    },
    cache: "no-store",
  });
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    const detail =
      isRecord(body) && typeof body.detail === "string"
        ? body.detail
        : "Social account verification failed.";
    throw new Error(detail);
  }
  const result: unknown = await response.json();
  if (
    !isRecord(result) ||
    typeof result.id !== "string" ||
    typeof result.email !== "string" ||
    typeof result.full_name !== "string" ||
    result.role !== "PUBLIC" ||
    typeof result.tenant_id !== "string"
  ) {
    throw new Error("The API returned an invalid social account.");
  }
  return {
    id: result.id,
    email: result.email,
    full_name: result.full_name,
    role: result.role,
    tenant_id: result.tenant_id,
  };
}

function copyUserToToken(user: SocialUser, token: JWT): JWT {
  token.sub = user.id;
  token.id = user.id;
  token.role = user.role;
  token.tenant_id = user.tenant_id;
  token.email = user.email;
  return token;
}

const providers: NextAuthOptions["providers"] = [];
if (process.env.GOOGLE_CLIENT_ID && process.env.GOOGLE_CLIENT_SECRET) {
  providers.push(
    GoogleProvider({
      clientId: process.env.GOOGLE_CLIENT_ID,
      clientSecret: process.env.GOOGLE_CLIENT_SECRET,
    }),
  );
}
export const authOptions: NextAuthOptions = {
  secret: process.env.NEXTAUTH_SECRET,
  session: { strategy: "jwt", maxAge: 30 * 60 },
  cookies: {
    sessionToken: {
      name: "bhairav_nextauth_session",
      options: {
        httpOnly: true,
        sameSite: "lax",
        path: "/",
        secure: process.env.NODE_ENV === "production",
      },
    },
  },
  providers,
  callbacks: {
    async jwt({ token, account, profile }) {
      if (account && profile) {
        const user = await provisionPublicUser(account, profile);
        return copyUserToToken(user, token);
      }
      return token;
    },
    async session({ session, token }) {
      if (session.user) {
        session.user.id = token.id ?? token.sub ?? "";
        session.user.role = token.role ?? "";
        session.user.tenant_id = token.tenant_id ?? "";
      }
      return session;
    },
  },
};
