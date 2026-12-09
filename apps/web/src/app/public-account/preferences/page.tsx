import { redirect } from "next/navigation";

export default function PublicChatPreferencesPage(): never {
  redirect("/public-account#settings");
}
