"use client";

import { useEffect, useRef, useState } from "react";
import type { LiveCommentDTO } from "@/lib/commerce-api";
import { formatCommentTimeVi } from "@/lib/live-helpers";
import { MessageSquareIcon, SendIcon } from "@/components/live/LiveIcons";

function initials(name: string): string {
  const cleaned = name.trim();
  if (!cleaned) return "K";
  const parts = cleaned.split(/\s+/);
  if (parts.length >= 2) {
    return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
  }
  return cleaned.slice(0, 2).toUpperCase();
}

const AVATAR_TONES = [
  "bg-blue-50 text-[#2563EB]",
  "bg-emerald-50 text-[#168269]",
  "bg-rose-50 text-[#E11D48]",
  "bg-amber-50 text-amber-700",
  "bg-indigo-50 text-indigo-700",
  "bg-cyan-50 text-cyan-700",
];

function avatarTone(name: string): string {
  let h = 0;
  for (let i = 0; i < name.length; i += 1) h = (h * 31 + name.charCodeAt(i)) % AVATAR_TONES.length;
  return AVATAR_TONES[Math.abs(h) % AVATAR_TONES.length];
}

export type LiveChatItem = LiveCommentDTO & {
  isSimulated?: boolean;
};

export function LiveChat({
  comments,
  sending,
  disabled,
  onSend,
}: {
  comments: LiveChatItem[];
  sending: boolean;
  disabled: boolean;
  onSend: (message: string) => Promise<boolean>;
}) {
  const [draft, setDraft] = useState("");
  const [atBottom, setAtBottom] = useState(true);
  const [seenCount, setSeenCount] = useState(comments.length);
  const listRef = useRef<HTMLDivElement>(null);

  const hasUnread = !atBottom && comments.length > seenCount;

  const scrollToBottom = (smooth = true) => {
    const el = listRef.current;
    if (!el) return;
    el.scrollTo({
      top: el.scrollHeight,
      behavior: smooth ? "smooth" : "auto",
    });
    setAtBottom(true);
    setSeenCount(comments.length);
  };

  useEffect(() => {
    if (!atBottom) return;
    const el = listRef.current;
    if (el) {
      el.scrollTo({ top: el.scrollHeight, behavior: "auto" });
    }
  }, [atBottom, comments.length]);

  const handleScroll = () => {
    const el = listRef.current;
    if (!el) return;
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
    setAtBottom(nearBottom);
    if (nearBottom) setSeenCount(comments.length);
  };

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const text = draft.trim();
    if (!text || sending || disabled) return;
    const ok = await onSend(text);
    if (ok) {
      setDraft("");
      setAtBottom(true);
      requestAnimationFrame(() => scrollToBottom(true));
    }
  }

  return (
    <section
      aria-label="Bình luận phiên LIVE"
      className="flex h-full min-h-[320px] flex-col overflow-hidden rounded-xl border border-slate-200/70 bg-white shadow-[0_2px_10px_rgba(15,23,42,0.04)] lg:min-h-0"
    >
      <div className="flex items-center justify-between border-b border-slate-100 px-3.5 py-2.5">
        <div className="flex items-center gap-2">
          <MessageSquareIcon size={15} className="text-[#2563EB]" />
          <h2 className="text-sm font-bold text-[#172033]">Bình luận trực tiếp</h2>
        </div>
        <span className="rounded-full bg-[#F5F6F9] px-2 py-0.5 text-[11px] font-semibold text-[#64748B]">
          {comments.length}
        </span>
      </div>

      <div className="relative flex-1 overflow-hidden">
        <div
          ref={listRef}
          onScroll={handleScroll}
          className="fs-thin-scroll h-full space-y-2 overflow-y-auto px-3 py-2.5"
        >
          {comments.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center py-8 text-center">
              <div className="flex h-10 w-10 items-center justify-center rounded-full bg-[#F5F6F9] text-[#64748B]">
                <MessageSquareIcon size={18} />
              </div>
              <p className="mt-2.5 text-xs font-semibold text-[#172033]">
                Chưa có bình luận nào
              </p>
              <p className="mt-1 max-w-[200px] text-[11px] text-[#64748B]">
                Hãy đặt câu hỏi về sản phẩm, kích cỡ hoặc ưu đãi trong phiên.
              </p>
            </div>
          ) : (
            comments.map((c) => (
              <div key={c.id} className="flex items-start gap-2">
                <div
                  aria-hidden="true"
                  className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[10px] font-bold ${avatarTone(c.author_name)}`}
                >
                  {initials(c.author_name)}
                </div>
                <div className="min-w-0 flex-1 rounded-xl bg-[#F5F6F9]/85 px-2.5 py-1.5">
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="truncate text-[11px] font-semibold text-[#172033]">
                      {c.author_name}
                    </span>
                    <time
                      dateTime={c.created_at}
                      className="shrink-0 text-[10px] text-[#64748B]"
                    >
                      {formatCommentTimeVi(c.created_at)}
                    </time>
                  </div>
                  <p className="mt-0.5 break-words text-xs leading-snug text-[#172033]/90">
                    {c.message}
                  </p>
                </div>
              </div>
            ))
          )}
        </div>

        {hasUnread && (
          <button
            type="button"
            onClick={() => scrollToBottom(true)}
            className="absolute bottom-2.5 left-1/2 -translate-x-1/2 rounded-full bg-[#2563EB] px-3 py-1 text-[11px] font-semibold text-white shadow-md transition-transform duration-150 hover:bg-[#1D4ED8]"
          >
            Bình luận mới
          </button>
        )}
      </div>

      <form
        onSubmit={handleSubmit}
        className="flex items-center gap-2 border-t border-slate-100 bg-white p-2.5"
      >
        <input
          type="text"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          disabled={disabled || sending}
          maxLength={300}
          placeholder={disabled ? "Phiên LIVE đã kết thúc" : "Nhập bình luận của bạn..."}
          aria-label="Nhập bình luận trong phiên LIVE"
          className="h-9 min-w-0 flex-1 rounded-lg border border-slate-200 bg-[#F5F6F9] px-3 text-xs text-[#172033] placeholder-[#64748B] transition-colors focus:border-[#2563EB] focus:bg-white focus:outline-none disabled:opacity-60"
        />
        <button
          type="submit"
          disabled={disabled || sending || !draft.trim()}
          aria-label="Gửi bình luận"
          className="inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-[#2563EB] px-3 text-xs font-semibold text-white transition-colors duration-150 hover:bg-[#1D4ED8] disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-400"
        >
          <SendIcon size={14} />
          <span>{sending ? "Đang gửi" : "Gửi"}</span>
        </button>
      </form>
    </section>
  );
}
