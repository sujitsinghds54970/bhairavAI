export interface PublicChatPreferences {
  enterToSend: boolean;
  compactSpacing: boolean;
  reduceMotion: boolean;
}

export const DEFAULT_PUBLIC_CHAT_PREFERENCES: PublicChatPreferences = {
  enterToSend: true,
  compactSpacing: false,
  reduceMotion: false,
};

export const PUBLIC_CHAT_PREFERENCES_KEY = "bhairav.public-chat.preferences";

export function parsePublicChatPreferences(value: string | null): PublicChatPreferences {
  if (!value) return DEFAULT_PUBLIC_CHAT_PREFERENCES;
  try {
    const parsed: unknown = JSON.parse(value);
    if (
      typeof parsed === "object" &&
      parsed !== null &&
      "enterToSend" in parsed &&
      typeof parsed.enterToSend === "boolean" &&
      "compactSpacing" in parsed &&
      typeof parsed.compactSpacing === "boolean" &&
      "reduceMotion" in parsed &&
      typeof parsed.reduceMotion === "boolean"
    ) {
      return {
        enterToSend: parsed.enterToSend,
        compactSpacing: parsed.compactSpacing,
        reduceMotion: parsed.reduceMotion,
      };
    }
  } catch (reason: unknown) {
    console.error("Could not parse saved public chat preferences.", reason);
  }
  return DEFAULT_PUBLIC_CHAT_PREFERENCES;
}
