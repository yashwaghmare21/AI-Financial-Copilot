/**
 * components/chat/ChatWindow.tsx
 *
 * Production-grade streaming chat interface for the AI financial assistant.
 *
 * Features
 * ────────
 *  • SSE token streaming  — tokens render word-by-word as they arrive
 *  • Tool-call indicators — live "Querying spending data…" pills mid-stream
 *  • Markdown rendering   — bold, inline code, bullet lists, and blockquotes
 *  • Intent badges        — shows which analytics module was used
 *  • Source attribution   — lists data sources queried per response
 *  • Suggested questions  — fetched from backend, shown on first load
 *  • Auto-resize textarea — expands up to 5 lines then scrolls
 *  • Copy message         — one-click clipboard copy on hover
 *  • Smooth scroll        — auto-scroll to new content as it streams
 *  • Keyboard shortcuts   — Enter to send, Shift+Enter for newline
 *  • Error recovery       — shows inline retry on failure
 *
 * Backend endpoints used
 * ──────────────────────
 *  POST /api/chat/stream             → SSE event stream
 *  GET  /api/chat/suggested-questions → string[]
 */
"use client";

import React, {
  useCallback, useEffect, useRef, useState,
} from "react";
import Cookies from "js-cookie";
import { cn } from "@/lib/utils";

// ─────────────────────────────────────────────────────────────────────────────
// Types
// ─────────────────────────────────────────────────────────────────────────────

interface ChatMessage {
  id:        string;
  role:      "user" | "assistant";
  content:   string;
  intent?:   string;
  sources?:  string[];
  tools?:    string[];
  status?:   "sending" | "streaming" | "done" | "error";
  error?:    string;
  createdAt: Date;
}

interface ToolStatus {
  name:   string;
  status: "calling" | "done";
}

type SSEEvent =
  | { type: "text";    delta: string }
  | { type: "tool";    name: string; status: "calling" | "done" }
  | { type: "sources"; sources: string[]; tools: string[] }
  | { type: "done" }
  | { type: "error";   message: string };

// ─────────────────────────────────────────────────────────────────────────────
// Helpers
// ─────────────────────────────────────────────────────────────────────────────

function uid(): string {
  return Math.random().toString(36).slice(2, 10);
}

const API_BASE =
  typeof window !== "undefined"
    ? (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000")
    : "http://localhost:8000";

const INTENT_META: Record<string, { label: string; colour: string }> = {
  spending:       { label: "Spending",       colour: "#f97316" },
  transactions:   { label: "Transactions",   colour: "#3b82f6" },
  subscriptions:  { label: "Subscriptions",  colour: "#06b6d4" },
  health:         { label: "Health",         colour: "#22c55e" },
  fraud:          { label: "Fraud",          colour: "#ef4444" },
  forecast:       { label: "Forecast",       colour: "#8b5cf6" },
  general:        { label: "General",        colour: "#94a3b8" },
};

const TOOL_LABELS: Record<string, string> = {
  get_spending_summary:       "Querying spending data",
  get_category_detail:        "Analysing category",
  get_monthly_trends:         "Loading monthly trends",
  get_top_merchants:          "Finding top merchants",
  get_financial_health_score: "Computing health score",
  get_subscriptions:          "Checking subscriptions",
  get_recent_transactions:    "Fetching transactions",
  get_fraud_summary:          "Scanning for fraud",
};

// ─────────────────────────────────────────────────────────────────────────────
// Markdown renderer  (lightweight, no external dependency)
// ─────────────────────────────────────────────────────────────────────────────

function renderMarkdown(text: string): React.ReactNode[] {
  const lines = text.split("\n");
  const nodes: React.ReactNode[] = [];
  let listBuffer: string[] = [];

  const flushList = (key: string) => {
    if (listBuffer.length > 0) {
      nodes.push(
        <ul key={`ul-${key}`} className="my-1.5 space-y-0.5 pl-3">
          {listBuffer.map((item, i) => (
            <li key={i} className="flex items-start gap-1.5 text-sm">
              <span className="text-[#22c55e] mt-1 shrink-0 text-xs">▸</span>
              <span>{inlineMarkdown(item)}</span>
            </li>
          ))}
        </ul>
      );
      listBuffer = [];
    }
  };

  lines.forEach((line, idx) => {
    const key = `${idx}`;

    // Bullet list item
    if (/^[-*•]\s/.test(line)) {
      listBuffer.push(line.slice(2));
      return;
    }
    flushList(key);

    // Horizontal rule
    if (/^---+$/.test(line.trim())) {
      nodes.push(<div key={key} className="my-2 border-t border-[#1e2a3a]" />);
      return;
    }

    // Blockquote
    if (line.startsWith("> ")) {
      nodes.push(
        <blockquote key={key} className="my-1 pl-3 border-l-2 border-[#22c55e]/40 text-[#94a3b8] text-sm italic">
          {inlineMarkdown(line.slice(2))}
        </blockquote>
      );
      return;
    }

    // Empty line
    if (line.trim() === "") {
      nodes.push(<div key={key} className="h-1.5" />);
      return;
    }

    // Normal paragraph
    nodes.push(
      <p key={key} className="text-sm leading-relaxed">
        {inlineMarkdown(line)}
      </p>
    );
  });

  flushList("end");
  return nodes;
}

function inlineMarkdown(text: string): React.ReactNode {
  // Process **bold**, `code`, and plain text
  const parts: React.ReactNode[] = [];
  const regex = /\*\*(.+?)\*\*|`(.+?)`/g;
  let last = 0;
  let match: RegExpExecArray | null;

  while ((match = regex.exec(text)) !== null) {
    if (match.index > last) {
      parts.push(text.slice(last, match.index));
    }
    if (match[1] !== undefined) {
      parts.push(<strong key={match.index} className="font-semibold text-slate-100">{match[1]}</strong>);
    } else if (match[2] !== undefined) {
      parts.push(
        <code key={match.index} className="px-1.5 py-0.5 rounded-md bg-[#1a2235] text-[#22c55e] text-xs font-mono border border-[#2a3a54]">
          {match[2]}
        </code>
      );
    }
    last = match.index + match[0].length;
  }
  if (last < text.length) {
    parts.push(text.slice(last));
  }
  return parts.length === 1 ? parts[0] : <>{parts}</>;
}

// ─────────────────────────────────────────────────────────────────────────────
// Sub-components
// ─────────────────────────────────────────────────────────────────────────────

function TypingDots() {
  return (
    <span className="inline-flex items-center gap-[3px] ml-1">
      {[0, 1, 2].map(i => (
        <span
          key={i}
          className="w-1 h-1 rounded-full bg-[#22c55e] opacity-70"
          style={{ animation: `typingDot 1.2s ${i * 0.2}s ease-in-out infinite` }}
        />
      ))}
    </span>
  );
}

function ToolPill({ tool, status }: { tool: ToolStatus; status: "calling" | "done" }) {
  const label = TOOL_LABELS[tool.name] ?? tool.name.replace(/_/g, " ");
  return (
    <div className={cn(
      "inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-mono border transition-all duration-300",
      status === "calling"
        ? "bg-blue-500/10 border-blue-500/25 text-blue-400"
        : "bg-[#22c55e]/8 border-[#22c55e]/20 text-[#22c55e]/70"
    )}>
      {status === "calling" ? (
        <span className="w-2.5 h-2.5 border border-blue-400 border-t-transparent rounded-full animate-spin" />
      ) : (
        <svg className="w-2.5 h-2.5" viewBox="0 0 10 10" fill="none">
          <path d="M2 5.5l2 2L8 3" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"/>
        </svg>
      )}
      {label}
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    navigator.clipboard.writeText(text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  };
  return (
    <button
      onClick={copy}
      className="opacity-0 group-hover:opacity-100 transition-opacity p-1 rounded-lg hover:bg-[#1a2235] text-[#3d5068] hover:text-slate-400"
      title="Copy message"
    >
      {copied ? (
        <svg className="w-3.5 h-3.5 text-[#22c55e]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
        </svg>
      ) : (
        <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M8 16H6a2 2 0 01-2-2V6a2 2 0 012-2h8a2 2 0 012 2v2m-6 12h8a2 2 0 002-2v-8a2 2 0 00-2-2h-8a2 2 0 00-2 2v8a2 2 0 002 2z" />
        </svg>
      )}
    </button>
  );
}

function IntentBadge({ intent }: { intent: string }) {
  const meta = INTENT_META[intent] ?? INTENT_META.general;
  return (
    <span
      className="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-mono border ml-2"
      style={{
        color:       meta.colour,
        background:  `${meta.colour}12`,
        borderColor: `${meta.colour}28`,
      }}
    >
      {meta.label}
    </span>
  );
}

function SourcesBar({ sources, tools }: { sources: string[]; tools: string[] }) {
  if (!sources.length && !tools.length) return null;
  return (
    <div className="flex items-center flex-wrap gap-1.5 mt-2 pt-2 border-t border-[#1e2a3a]">
      <span className="text-[10px] text-[#3d5068] font-mono">sources:</span>
      {sources.map(s => (
        <span key={s} className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#1a2235] border border-[#2a3a54] text-[#3d5068]">
          {s.replace(/_/g, " ")}
        </span>
      ))}
    </div>
  );
}

function AssistantAvatar() {
  return (
    <div className="w-7 h-7 rounded-xl bg-[#14532d] border border-[#166534] flex items-center justify-center shrink-0 mt-0.5">
      <svg className="w-3.5 h-3.5 text-[#22c55e]" viewBox="0 0 24 24" fill="none" stroke="currentColor">
        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.8}
          d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z" />
      </svg>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Message bubble
// ─────────────────────────────────────────────────────────────────────────────

function MessageBubble({
  message,
  activeTools,
}: {
  message: ChatMessage;
  activeTools: ToolStatus[];
}) {
  const isUser      = message.role === "user";
  const isStreaming = message.status === "streaming";
  const isError     = message.status === "error";

  if (isUser) {
    return (
      <div className="flex justify-end pl-10 group">
        <div className="flex items-end gap-2">
          <CopyButton text={message.content} />
          <div className="max-w-[80%] bg-[#22c55e]/15 border border-[#22c55e]/25 rounded-2xl rounded-br-sm px-4 py-2.5">
            <p className="text-sm text-slate-100 leading-relaxed whitespace-pre-wrap break-words">
              {message.content}
            </p>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex gap-3 group" style={{ animationDelay: "0ms" }}>
      <AssistantAvatar />
      <div className="flex-1 min-w-0 space-y-1.5">
        {/* Tool call indicators — shown during streaming */}
        {isStreaming && activeTools.length > 0 && (
          <div className="flex flex-wrap gap-1.5 mb-2">
            {activeTools.map(t => (
              <ToolPill key={t.name} tool={t} status={t.status} />
            ))}
          </div>
        )}

        {/* Message body */}
        {(message.content || isStreaming) && (
          <div className={cn(
            "max-w-[85%] rounded-2xl rounded-tl-sm px-4 py-3 border relative",
            isError
              ? "bg-red-950/20 border-red-900/30"
              : "bg-[#0f1929] border-[#1a2a40]",
          )}>
            {isError ? (
              <p className="text-sm text-red-400">{message.error ?? "Something went wrong."}</p>
            ) : (
              <div className="text-slate-300 space-y-0.5">
                {renderMarkdown(message.content)}
                {isStreaming && !message.content && <TypingDots />}
                {isStreaming && message.content && <TypingDots />}
              </div>
            )}
          </div>
        )}

        {/* Empty streaming state */}
        {isStreaming && !message.content && activeTools.length === 0 && (
          <div className="flex items-center gap-2 px-4 py-3 bg-[#0f1929] border border-[#1a2a40] rounded-2xl rounded-tl-sm max-w-[85%]">
            <TypingDots />
          </div>
        )}

        {/* Footer: intent badge + sources + copy */}
        {message.status === "done" && (
          <div className="flex items-center gap-1 pl-1">
            {message.intent && message.intent !== "general" && (
              <IntentBadge intent={message.intent} />
            )}
            <div className="flex-1">
              {message.sources && message.tools && (
                <SourcesBar sources={message.sources} tools={message.tools} />
              )}
            </div>
            <CopyButton text={message.content} />
          </div>
        )}
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Suggested questions
// ─────────────────────────────────────────────────────────────────────────────

const DEFAULT_SUGGESTIONS = [
  "How much did I spend this month?",
  "What's my financial health score?",
  "Show me my top spending categories.",
  "What subscriptions am I paying for?",
  "Are there any suspicious transactions?",
  "Which merchant do I spend the most at?",
];

// ─────────────────────────────────────────────────────────────────────────────
// Main component
// ─────────────────────────────────────────────────────────────────────────────

interface ChatWindowProps {
  className?: string;
}

export default function ChatWindow({ className }: ChatWindowProps) {
  const [messages,    setMessages]    = useState<ChatMessage[]>([]);
  const [input,       setInput]       = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [suggestions, setSuggestions] = useState<string[]>(DEFAULT_SUGGESTIONS);
  const [activeTools, setActiveTools] = useState<ToolStatus[]>([]);
  const [streamingId, setStreamingId] = useState<string | null>(null);

  const bottomRef    = useRef<HTMLDivElement>(null);
  const textareaRef  = useRef<HTMLTextAreaElement>(null);
  const abortRef     = useRef<AbortController | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  // ── Fetch suggestions ─────────────────────────────────────────────────────
  useEffect(() => {
    const token = Cookies.get("access_token");
    if (!token) return;

    fetch(`${API_BASE}/api/chat/suggested-questions`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then(r => r.json())
      .then(d => {
        if (d?.questions?.length) setSuggestions(d.questions.slice(0, 6));
      })
      .catch(() => {});
  }, []);

  // ── Auto-scroll ───────────────────────────────────────────────────────────
  useEffect(() => {
    if (bottomRef.current) {
      bottomRef.current.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [messages, isStreaming]);

  // ── Auto-resize textarea ──────────────────────────────────────────────────
  useEffect(() => {
    const ta = textareaRef.current;
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = `${Math.min(ta.scrollHeight, 120)}px`;
  }, [input]);

  // ── Send message via SSE streaming ───────────────────────────────────────
  const sendMessage = useCallback(async (text?: string) => {
    const message = (text ?? input).trim();
    if (!message || isStreaming) return;

    setInput("");
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }

    const userMsg: ChatMessage = {
      id:        uid(),
      role:      "user",
      content:   message,
      status:    "done",
      createdAt: new Date(),
    };

    const assistantId = uid();
    const assistantMsg: ChatMessage = {
      id:        assistantId,
      role:      "assistant",
      content:   "",
      status:    "streaming",
      createdAt: new Date(),
    };

    setMessages(prev => [...prev, userMsg, assistantMsg]);
    setIsStreaming(true);
    setStreamingId(assistantId);
    setActiveTools([]);

    // Build history from current messages (excluding the ones we just added)
    const history = messages.slice(-18).map(m => ({
      role:    m.role,
      content: m.content,
    }));

    abortRef.current = new AbortController();

    try {
      const token = Cookies.get("access_token");
      const resp = await fetch(`${API_BASE}/api/chat/stream`, {
        method:  "POST",
        headers: {
          "Content-Type":  "application/json",
          Authorization:   token ? `Bearer ${token}` : "",
        },
        body:   JSON.stringify({ message, history }),
        signal: abortRef.current.signal,
      });

      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);

      const reader  = resp.body!.getReader();
      const decoder = new TextDecoder();
      let buffer    = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";

        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          const raw = line.slice(6).trim();
          if (!raw) continue;

          let evt: SSEEvent;
          try { evt = JSON.parse(raw); }
          catch { continue; }

          switch (evt.type) {
            case "text":
              setMessages(prev => prev.map(m =>
                m.id === assistantId
                  ? { ...m, content: m.content + evt.delta }
                  : m
              ));
              break;

            case "tool":
              setActiveTools(prev => {
                const existing = prev.find(t => t.name === evt.name);
                if (existing) {
                  return prev.map(t =>
                    t.name === evt.name ? { ...t, status: evt.status } : t
                  );
                }
                return [...prev, { name: evt.name, status: evt.status }];
              });
              break;

            case "sources":
              setMessages(prev => prev.map(m =>
                m.id === assistantId
                  ? {
                      ...m,
                      sources: (evt as any).sources,
                      tools:   (evt as any).tools,
                    }
                  : m
              ));
              break;

            case "done":
              setMessages(prev => prev.map(m =>
                m.id === assistantId
                  ? { ...m, status: "done" }
                  : m
              ));
              break;

            case "error":
              setMessages(prev => prev.map(m =>
                m.id === assistantId
                  ? { ...m, status: "error", error: (evt as any).message }
                  : m
              ));
              break;
          }
        }
      }
    } catch (err: any) {
      if (err?.name === "AbortError") {
        setMessages(prev => prev.map(m =>
          m.id === assistantId ? { ...m, status: "done", content: m.content || "(stopped)" } : m
        ));
      } else {
        setMessages(prev => prev.map(m =>
          m.id === assistantId
            ? { ...m, status: "error", error: "Connection lost. Please try again." }
            : m
        ));
      }
    } finally {
      setIsStreaming(false);
      setStreamingId(null);
      setActiveTools([]);
    }
  }, [input, isStreaming, messages]);

  const stopStreaming = () => {
    abortRef.current?.abort();
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  };

  const isEmpty     = messages.length === 0;
  const inputLen    = input.length;
  const maxLen      = 2000;
  const nearLimit   = inputLen > maxLen * 0.85;

  // ── Render ────────────────────────────────────────────────────────────────
  return (
    <div
      className={cn(
        "flex flex-col h-full bg-[#06101c] border border-[#1a2a40] rounded-2xl overflow-hidden",
        className,
      )}
    >
      {/* ── Header ─────────────────────────────────────────────────────── */}
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-[#1a2a40] bg-[#07111f] shrink-0">
        <div className="flex items-center gap-3">
          <div className="relative">
            <div className="w-8 h-8 rounded-xl bg-[#14532d] border border-[#166534] flex items-center justify-center">
              <svg className="w-4 h-4 text-[#22c55e]" viewBox="0 0 24 24" fill="none" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.8}
                  d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z" />
              </svg>
            </div>
            <span className="absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 bg-[#22c55e] rounded-full border-2 border-[#07111f]" />
          </div>
          <div>
            <p className="text-sm font-semibold text-slate-100" style={{ fontFamily: "'Syne', sans-serif" }}>
              FinCopilot AI
            </p>
            <p className="text-[11px] text-[#22c55e] font-mono">
              {isStreaming ? "Thinking…" : "Online · Ask anything"}
            </p>
          </div>
        </div>

        {/* Clear button */}
        {messages.length > 0 && (
          <button
            onClick={() => setMessages([])}
            disabled={isStreaming}
            className="text-[10px] font-mono text-[#3d5068] hover:text-slate-400 transition-colors disabled:opacity-40 flex items-center gap-1"
          >
            <svg className="w-3 h-3" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
            </svg>
            Clear
          </button>
        )}
      </div>

      {/* ── Message list ───────────────────────────────────────────────── */}
      <div ref={containerRef} className="flex-1 overflow-y-auto px-4 py-4 space-y-4 scrollbar-none">

        {/* Empty state */}
        {isEmpty && (
          <div className="flex flex-col items-center justify-center h-full min-h-[200px] text-center px-4 space-y-5 animate-fade-in">
            <div className="w-14 h-14 rounded-2xl bg-[#14532d]/50 border border-[#166534]/50 flex items-center justify-center">
              <svg className="w-6 h-6 text-[#22c55e]/70" viewBox="0 0 24 24" fill="none" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5}
                  d="M8 10h.01M12 10h.01M16 10h.01M9 16H5a2 2 0 01-2-2V6a2 2 0 012-2h14a2 2 0 012 2v8a2 2 0 01-2 2h-5l-5 5v-5z" />
              </svg>
            </div>
            <div>
              <p className="text-sm font-semibold text-slate-300" style={{ fontFamily: "'Syne', sans-serif" }}>
                Your financial assistant
              </p>
              <p className="text-xs text-[#3d5068] mt-1 max-w-xs leading-relaxed">
                Ask about spending, subscriptions, health score, or any financial question.
                I query your real data to give precise answers.
              </p>
            </div>
          </div>
        )}

        {/* Messages */}
        {messages.map(msg => (
          <div key={msg.id} className="animate-slide-up">
            <MessageBubble
              message={msg}
              activeTools={msg.id === streamingId ? activeTools : []}
            />
          </div>
        ))}

        <div ref={bottomRef} className="h-1" />
      </div>

      {/* ── Suggestions ────────────────────────────────────────────────── */}
      {isEmpty && suggestions.length > 0 && (
        <div className="px-4 pb-3 shrink-0">
          <div className="flex flex-wrap gap-1.5">
            {suggestions.slice(0, 4).map(s => (
              <button
                key={s}
                onClick={() => sendMessage(s)}
                disabled={isStreaming}
                className="text-[11px] font-mono px-3 py-1.5 rounded-xl border border-[#1a2a40] bg-[#07111f] text-[#3d5068] hover:text-slate-300 hover:border-[#2a3a54] transition-all disabled:opacity-40 text-left"
              >
                {s}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* ── Input area ─────────────────────────────────────────────────── */}
      <div className="px-4 pb-4 pt-2 border-t border-[#1a2a40] shrink-0">
        <div className={cn(
          "flex items-end gap-2 rounded-2xl border transition-all duration-150 px-3 py-2.5",
          isStreaming
            ? "border-blue-500/30 bg-[#07111f]"
            : input.trim()
            ? "border-[#22c55e]/30 bg-[#07111f]"
            : "border-[#1a2a40] bg-[#07111f] focus-within:border-[#2a3a54]",
        )}>
          <textarea
            ref={textareaRef}
            value={input}
            onChange={e => setInput(e.target.value.slice(0, maxLen))}
            onKeyDown={handleKeyDown}
            disabled={isStreaming}
            placeholder={isStreaming ? "Waiting for response…" : "Ask about your finances…"}
            rows={1}
            className="flex-1 bg-transparent resize-none text-sm text-slate-200 placeholder:text-[#3d5068] focus:outline-none leading-relaxed min-h-[22px] max-h-[120px] disabled:opacity-50"
            style={{ fontFamily: "'DM Sans', sans-serif" }}
          />

          {/* Character count (near limit) */}
          {nearLimit && (
            <span className={cn(
              "text-[10px] font-mono shrink-0 self-end pb-0.5",
              inputLen >= maxLen ? "text-red-400" : "text-[#3d5068]",
            )}>
              {maxLen - inputLen}
            </span>
          )}

          {/* Send / stop button */}
          {isStreaming ? (
            <button
              onClick={stopStreaming}
              className="shrink-0 w-8 h-8 rounded-xl bg-red-500/15 border border-red-500/25 flex items-center justify-center text-red-400 hover:bg-red-500/25 transition-all"
              title="Stop generation"
            >
              <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="currentColor">
                <rect x="6" y="6" width="12" height="12" rx="2" />
              </svg>
            </button>
          ) : (
            <button
              onClick={() => sendMessage()}
              disabled={!input.trim()}
              className={cn(
                "shrink-0 w-8 h-8 rounded-xl flex items-center justify-center transition-all duration-150",
                input.trim()
                  ? "bg-[#22c55e] hover:bg-[#16a34a] text-white"
                  : "bg-[#1a2a40] text-[#3d5068] cursor-not-allowed",
              )}
              title="Send (Enter)"
            >
              <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M12 19V5m0 0l-7 7m7-7l7 7" />
              </svg>
            </button>
          )}
        </div>

        {/* Hints row */}
        <div className="flex items-center justify-between mt-1.5 px-1">
          <span className="text-[10px] text-[#2a3a54] font-mono">
            Enter to send · Shift+Enter for newline
          </span>
          <span className="text-[10px] text-[#2a3a54] font-mono">
            Powered by Claude
          </span>
        </div>
      </div>

      {/* Inline keyframe styles */}
      <style jsx global>{`
        @keyframes typingDot {
          0%, 60%, 100% { transform: translateY(0); opacity: 0.5; }
          30%            { transform: translateY(-3px); opacity: 1; }
        }
      `}</style>
    </div>
  );
}
