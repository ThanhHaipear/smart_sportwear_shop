import { getAccessTokenSubject } from "@/lib/session";

const LEGACY_SESSION_KEY = "sss_chat_session_id";
const SESSION_PREFIX = "sss_chat_session_id:";
const FRESH_PREFIX = "sss_chat_session_fresh:";
const MESSAGES_PREFIX = "sss_chat_messages:";
const MAX_STORED_MESSAGES = 40;

export type StoredChatProduct = {
  name: string;
  slug: string;
  price?: number | null;
  image?: string | null;
};

export type StoredChatMessage = {
  role: "user" | "bot";
  text: string;
  products?: StoredChatProduct[];
};

export function getChatScope(): string {
  if (typeof window === "undefined") return "guest";
  const userId = getAccessTokenSubject();
  return userId ? `user:${userId}` : "guest";
}

function getChatStorage(scope: string): Storage {
  return scope === "guest" ? sessionStorage : localStorage;
}

export function getOrCreateChatSession(scope: string): { id: string; isNew: boolean } {
  const storage = getChatStorage(scope);
  const sessionKey = `${SESSION_PREFIX}${scope}`;
  const freshKey = `${FRESH_PREFIX}${scope}`;
  let id = storage.getItem(sessionKey);

  if (!id) {
    // Only authenticated conversations can reuse the old persistent session key.
    if (scope !== "guest") id = storage.getItem(LEGACY_SESSION_KEY);
    if (!id) {
      id = crypto.randomUUID?.() ?? `web-${Date.now()}-${Math.random().toString(36).slice(2)}`;
      storage.setItem(freshKey, "1");
    }
    storage.setItem(sessionKey, id);
  }

  return { id, isNew: storage.getItem(freshKey) === "1" };
}

export function markChatSessionUsed(scope: string): void {
  getChatStorage(scope).removeItem(`${FRESH_PREFIX}${scope}`);
}

export function clearChatConversation(scope: string): void {
  if (typeof window === "undefined") return;
  const storage = getChatStorage(scope);
  storage.removeItem(`${SESSION_PREFIX}${scope}`);
  storage.removeItem(`${FRESH_PREFIX}${scope}`);
  storage.removeItem(`${MESSAGES_PREFIX}${scope}`);

  // Do not let data from the pre-scoped storage format revive a conversation
  // after the user has explicitly ended an authenticated session.
  if (scope.startsWith("user:")) {
    localStorage.removeItem(LEGACY_SESSION_KEY);
  }
}

export function loadChatMessages(scope: string): StoredChatMessage[] {
  try {
    if (scope === "guest") {
      // Discard guest conversations persisted by earlier versions of the widget.
      localStorage.removeItem(`${SESSION_PREFIX}${scope}`);
      localStorage.removeItem(`${FRESH_PREFIX}${scope}`);
      localStorage.removeItem(`${MESSAGES_PREFIX}${scope}`);
    }
    const parsed: unknown = JSON.parse(getChatStorage(scope).getItem(`${MESSAGES_PREFIX}${scope}`) ?? "[]");
    if (!Array.isArray(parsed)) return [];

    return parsed
      .filter(
        (item): item is StoredChatMessage =>
          Boolean(item) &&
          typeof item === "object" &&
          ((item as StoredChatMessage).role === "user" || (item as StoredChatMessage).role === "bot") &&
          typeof (item as StoredChatMessage).text === "string",
      )
      .slice(-MAX_STORED_MESSAGES);
  } catch {
    return [];
  }
}

export function saveChatMessages(scope: string, messages: StoredChatMessage[]): void {
  const completed = messages.filter((message) => message.text.trim().length > 0);
  getChatStorage(scope).setItem(`${MESSAGES_PREFIX}${scope}`, JSON.stringify(completed.slice(-MAX_STORED_MESSAGES)));
}
