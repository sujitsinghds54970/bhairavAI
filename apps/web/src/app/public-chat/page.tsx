import { Suspense } from "react";

import { PublicChat } from "@/components/public/PublicChat";

export default function PublicChatPage(): React.JSX.Element {
  return (
    <Suspense fallback={<main className="min-h-screen bg-white" />}>
      <PublicChat />
    </Suspense>
  );
}
