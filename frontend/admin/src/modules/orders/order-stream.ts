import { buildApiUrl } from "@/modules/api/common";
import { adminEndpoints } from "@/modules/api/endpoints";
import { ensureOperationsSession } from "@/modules/auth/refresh";

export async function streamOrderChanges(signal: AbortSignal, onChange: () => void): Promise<void> {
  const token = (await ensureOperationsSession())?.accessToken;
  if (!token) throw new Error("No operations session");

  // Use an Authorization header so the privileged access token never appears in the stream URL.
  const connect = (accessToken: string) => fetch(buildApiUrl(adminEndpoints.orderStream), {
    headers: { Accept: "text/event-stream", Authorization: `Bearer ${accessToken}` },
    cache: "no-store",
    signal,
  });
  let response = await connect(token);
  if (response.status === 401) {
    await response.body?.cancel();
    const session = await ensureOperationsSession(undefined, token);
    if (!session) throw new Error("No operations session");
    response = await connect(session.accessToken);
  }
  if (!response.ok || !response.body || !response.headers.get("content-type")?.includes("text/event-stream")) {
    await response.body?.cancel();
    throw new Error("Order stream unavailable");
  }

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (!signal.aborted) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        if (signal.aborted) return;
        const event = frame.split(/\r?\n/).find((line) => line.startsWith("event:"))?.slice(6).trim();
        if (event === "ready" || event === "order-changed") onChange();
      }
    }
  } finally {
    reader.releaseLock();
  }
}
