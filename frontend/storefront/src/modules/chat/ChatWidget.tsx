"use client";

import { useEffect, useRef, useState } from "react";
import { MessageCircle, X, Send, Bot } from "lucide-react";
import Link from "next/link";
import { readChatStream } from "@/modules/chat/chatStream";
import { API_BASE } from "@/lib/api";
import { getAccessToken } from "@/lib/session";
import { onSessionChange } from "@/lib/session";
import {
  clearChatConversation,
  getChatScope,
  getOrCreateChatSession,
  loadChatMessages,
  markChatSessionUsed,
  saveChatMessages,
  type StoredChatMessage,
} from "@/modules/chat/chatStorage";

const CHATBOT_BASE = (process.env.NEXT_PUBLIC_CHATBOT_API_BASE_URL ?? API_BASE).replace(/\/$/, "");
const WELCOME =
  "Xin chào 👋 Mình là trợ lý của Điểm Đến Thể Thao. Mình có thể giúp bạn tìm sản phẩm, xem giá và hướng dẫn chọn size tham khảo. Bạn đang cần tìm gì?";

type Message = StoredChatMessage & { pending?: boolean };

function formatPrice(p?: number | null): string {
  return typeof p === "number" && p > 0 ? `${p.toLocaleString("vi-VN")}đ` : "";
}

function botText(text: string) {
  // Render the backend's limited bold syntax as React text, never as HTML.
  return text.split(/(\*\*[^*\n]+\*\*)/g).map((part, index) =>
    part.startsWith("**") && part.endsWith("**")
      ? <strong key={index}>{part.slice(2, -2)}</strong>
      : part,
  );
}

export function ChatWidget() {
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState<Message[]>([{ role: "bot", text: WELCOME }]);
  const [storageScope, setStorageScope] = useState("");
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const activeScopeRef = useRef("");
  const activeRequestRef = useRef<AbortController | null>(null);
  const currentTurnRef = useRef<AbortController | null>(null);
  const busyRef = useRef(false);

  useEffect(() => {
    const restore = () => {
      activeRequestRef.current?.abort();
      activeRequestRef.current = null;
      currentTurnRef.current = null;
      busyRef.current = false;
      setLoading(false);
      setInput("");
      const scope = getChatScope();
      const stored = loadChatMessages(scope);
      activeScopeRef.current = scope;
      setStorageScope(scope);
      setMessages(stored.length ? stored : [{ role: "bot", text: WELCOME }]);
    };

    restore();
    const unsubscribe = onSessionChange(() => {
      const previousScope = activeScopeRef.current;
      const nextScope = getChatScope();

      if (previousScope !== nextScope) {
        // Logging out ends the authenticated conversation. Logging in starts a
        // new one even when this account previously chatted in this browser.
        if (previousScope.startsWith("user:")) clearChatConversation(previousScope);
        if (nextScope.startsWith("user:")) clearChatConversation(nextScope);
      }

      restore();
    });
    return () => {
      unsubscribe();
      activeRequestRef.current?.abort();
      activeRequestRef.current = null;
      currentTurnRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (!storageScope) return;
    const timer = window.setTimeout(() => saveChatMessages(storageScope, messages.filter((message) => !message.pending)), 120);
    return () => window.clearTimeout(timer);
  }, [messages, storageScope]);

  useEffect(() => {
    if (open) {
      scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
      inputRef.current?.focus();
    }
  }, [messages, open, loading]);

  useEffect(() => {
    const openFromContact = (event: Event) => {
      const detail = (event as CustomEvent<{ message?: string }>).detail;
      setOpen(true);
      if (detail?.message) setInput(detail.message);
    };
    window.addEventListener("storefront:open-chat", openFromContact);
    return () => window.removeEventListener("storefront:open-chat", openFromContact);
  }, []);

  async function send() {
    const text = input.trim();
    if (!text || busyRef.current) return;
    busyRef.current = true;
    const controller = new AbortController();
    activeRequestRef.current = controller;
    currentTurnRef.current = controller;
    const scope = getChatScope();
    const isCurrent = () => currentTurnRef.current === controller && activeScopeRef.current === scope;
    const updateBot = (update: (message: Message) => Message) => setMessages((current) => {
      if (!isCurrent()) return current;
      const next = [...current];
      const last = next[next.length - 1];
      if (last?.role === "bot") next[next.length - 1] = update(last);
      return next;
    });
    setInput("");
    // add the user message + an empty bot bubble we stream into
    setMessages((m) => [...m, { role: "user", text }, { role: "bot", text: "", pending: true }]);
    setLoading(true);
    let gotAny = false;
    try {
      const token = getAccessToken();
      const session = getOrCreateChatSession(scope);
      const res = await fetch(`${CHATBOT_BASE}/chat/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(45_000)]),
        body: JSON.stringify({
          sessionId: session.id,
          message: text,
          channel: "web",
          isNewSession: session.isNew,
          ...(token ? { accessToken: token } : {}),
        }),
      });
      if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`);

      await readChatStream(res.body, (payload) => {
        if (!isCurrent()) return;
        if (payload.delta) {
          gotAny = true;
          const delta = payload.delta;
          updateBot((last) => ({ ...last, text: last.text + delta }));
        }
        if (payload.done) {
          const products = Array.isArray(payload.products) ? payload.products : [];
          updateBot((last) => ({ ...last, text: payload.reply ?? last.text, products, pending: false }));
          markChatSessionUsed(scope);
        }
      });
    } catch {
      if (!isCurrent()) return;
      const msg = gotAny
        ? "Phản hồi vừa bị gián đoạn và chưa hoàn tất. Bạn gửi lại câu hỏi giúp mình nhé."
        : "Xin lỗi, hiện mình chưa kết nối được với trợ lý. Bạn vui lòng thử lại sau nhé.";
      updateBot(() => ({ role: "bot", text: msg, pending: false }));
    } finally {
      if (activeRequestRef.current === controller) {
        activeRequestRef.current = null;
        busyRef.current = false;
        setLoading(false);
      }
    }
  }

  function onKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send();
    }
  }

  return (
    <>
      {/* Panel */}
      {open && (
        <div role="dialog" aria-label="Trợ lý mua sắm" className="fixed bottom-24 right-5 z-[120] flex h-[70vh] max-h-[560px] w-[calc(100vw-2.5rem)] max-w-[380px] flex-col overflow-hidden rounded-2xl border border-ivy-hairline bg-white shadow-2xl">
          {/* Header */}
          <div className="flex items-center gap-3 bg-ivy-dark px-4 py-3.5 text-white">
            <span className="flex size-9 items-center justify-center rounded-full bg-white/15">
              <Bot className="size-5" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-[14px] font-semibold leading-tight">Trợ lý Điểm Đến Thể Thao</p>
              <p className="text-[11px] text-white/70">Thường trả lời trong vài giây</p>
            </div>
            <button
              type="button"
              onClick={() => setOpen(false)}
              aria-label="Đóng chat"
              className="rounded-full p-1.5 transition-colors hover:bg-white/15"
            >
              <X className="size-5" />
            </button>
          </div>

          {/* Messages */}
          <div ref={scrollRef} role="log" aria-live="polite" aria-busy={loading} className="flex-1 space-y-3 overflow-y-auto bg-[#fafafa] px-4 py-4">
            {messages.map((m, i) =>
              m.role === "bot" && m.text === "" ? (
                // Empty bot bubble = waiting for the first streamed token → typing dots.
                <div key={i} className="flex justify-start">
                  <div className="flex items-center gap-1.5 rounded-2xl rounded-bl-sm border border-ivy-hairline bg-white px-4 py-3">
                    <span className="size-2 animate-bounce rounded-full bg-ivy-text-muted [animation-delay:-0.3s]" />
                    <span className="size-2 animate-bounce rounded-full bg-ivy-text-muted [animation-delay:-0.15s]" />
                    <span className="size-2 animate-bounce rounded-full bg-ivy-text-muted" />
                  </div>
                </div>
              ) : (
                <div key={i} className={`flex flex-col ${m.role === "user" ? "items-end" : "items-start"}`}>
                  <div
                    className={`max-w-[80%] whitespace-pre-wrap rounded-2xl px-3.5 py-2.5 text-[13.5px] leading-relaxed ${
                      m.role === "user"
                        ? "rounded-br-sm bg-ivy-dark text-white"
                        : "rounded-bl-sm border border-ivy-hairline bg-white text-ivy-text"
                    }`}
                  >
                    {m.role === "bot" ? botText(m.text) : m.text}
                  </div>
                  {m.products && m.products.length > 0 && (
                    <div className="mt-2 flex w-full max-w-[90%] flex-col gap-2">
                      {m.products.map((p) => (
                        <Link
                          key={p.slug}
                          href={`/sanpham/${encodeURIComponent(p.slug)}`}
                          className="flex items-center gap-2.5 rounded-xl border border-ivy-hairline bg-white p-2 transition-colors hover:border-ivy-dark"
                        >
                          {/* eslint-disable-next-line @next/next/no-img-element */}
                          <img
                            src={p.image || "/images/logo-v2.png"}
                            alt={p.name}
                            loading="lazy"
                            className="size-14 shrink-0 rounded-lg bg-[#f3f3f3] object-cover"
                          />
                          <div className="min-w-0 flex-1">
                            <p className="line-clamp-2 text-[12.5px] font-medium leading-snug text-ivy-dark">{p.name}</p>
                            {formatPrice(p.price) && (
                              <p className="mt-1 text-[12.5px] font-semibold text-ivy-dark">{formatPrice(p.price)}</p>
                            )}
                          </div>
                        </Link>
                      ))}
                    </div>
                  )}
                </div>
              ),
            )}
          </div>

          {/* Input */}
          <div className="flex items-end gap-2 border-t border-ivy-hairline bg-white px-3 py-3">
            <textarea
              ref={inputRef}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={onKeyDown}
              rows={1}
              placeholder="Nhập tin nhắn..."
              aria-label="Tin nhắn cho trợ lý"
              className="max-h-28 min-h-[42px] flex-1 resize-none rounded-xl border border-ivy-hairline px-3.5 py-2.5 text-[13.5px] text-ivy-dark outline-none focus:border-ivy-dark"
            />
            <button
              type="button"
              onClick={send}
              disabled={loading || !input.trim()}
              aria-label="Gửi"
              className="flex size-[42px] shrink-0 items-center justify-center rounded-xl bg-ivy-dark text-white transition-opacity hover:opacity-90 disabled:opacity-40"
            >
              <Send className="size-[18px]" />
            </button>
          </div>
        </div>
      )}

      {/* Floating button */}
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-label={open ? "Đóng trợ lý" : "Mở trợ lý chat"}
        className="fixed bottom-[max(1.25rem,env(safe-area-inset-bottom))] right-3 z-[120] flex size-12 items-center justify-center rounded-full bg-ivy-dark text-white shadow-xl transition-transform hover:scale-105 md:right-5 md:size-14"
      >
        {open ? <X className="size-6" /> : <MessageCircle className="size-6" />}
      </button>
    </>
  );
}
