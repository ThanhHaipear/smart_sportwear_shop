import type { StoredChatProduct } from "./chatStorage";

export type ChatStreamEvent = {
  delta?: string;
  done?: boolean;
  reply?: string;
  error?: string;
  products?: StoredChatProduct[];
};

/** Read both LF/CRLF SSE, including UTF-8 split across network chunks. */
export async function readChatStream(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: ChatStreamEvent) => void,
): Promise<void> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let completed = false;
  function consume(frame: string) {
    const data = frame.split("\n").filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trimStart()).join("\n");
    if (!data) return;
    const value: unknown = JSON.parse(data);
    if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("Invalid chat event");
    const event = value as ChatStreamEvent;
    if (event.error) throw new Error("Chat stream failed");
    if (event.delta !== undefined && typeof event.delta !== "string") throw new Error("Invalid chat delta");
    if (event.done) {
      if (typeof event.reply !== "string") throw new Error("Missing final chat reply");
      completed = true;
    }
    onEvent(event);
  }
  try {
    while (!completed) {
      const next = await reader.read();
      buffer += next.done ? decoder.decode() : decoder.decode(next.value, { stream: true });
      buffer = buffer.replace(/\r\n/g, "\n");
      let boundary: number;
      while (!completed && (boundary = buffer.indexOf("\n\n")) >= 0) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        consume(frame);
      }
      if (next.done) {
        if (!completed && buffer.trim()) consume(buffer);
        break;
      }
    }
    if (!completed) throw new Error("Incomplete chat stream");
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
