"use client";

import { usePathname } from "next/navigation";

import { VoiceAssistantProvider } from "@/components/voice/VoiceAssistantProvider";
import { Sidebar } from "@/components/layout/Sidebar";
import { Topbar } from "@/components/layout/Topbar";

const publicRoutes = [
  "/",
  "/landing",
  "/signup",
  "/login",
  "/public-login",
  "/public-account",
  "/setup",
  "/public-chat",
  "/shared",
  "/saas-admin",
];

export function AppShell({
  children,
}: Readonly<{
  children: React.ReactNode;
}>): React.JSX.Element {
  const pathname = usePathname();
  const isPublicRoute = publicRoutes.some(
    (route) => pathname === route || pathname.startsWith(`${route}/`),
  );
  const isFullScreenPublicChat = pathname === "/public-chat";

  return (
    <VoiceAssistantProvider>
      {!isPublicRoute && <Sidebar />}
      <div className={`min-h-screen ${isPublicRoute ? "" : "md:pl-64"}`}>
        {!isPublicRoute && <Topbar />}
        <main
          className={
            isFullScreenPublicChat
              ? "min-h-screen"
              : `mx-auto w-full max-w-[1440px] px-5 py-8 pb-24 md:px-8 md:pb-8 ${
                  isPublicRoute ? "min-h-screen" : ""
                }`
          }
        >
          {children}
        </main>
      </div>
    </VoiceAssistantProvider>
  );
}
