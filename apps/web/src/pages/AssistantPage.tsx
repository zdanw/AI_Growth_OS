import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { API_BASE, apiFetch } from "../api/client";
import { useCachedQuery } from "../api/hooks";
import type {
  ChatMessageItem,
  ChatMessageList,
  ChatSessionList,
} from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { apiErrorMessage } from "../lib/apiErrorMessage";
import { chatMessagesCacheKey, chatSessionsCacheKey } from "../lib/cacheKeys";
import { siteQueryCache } from "../lib/siteQueryCache";
import { streamChatMessage, type ChatSseEvent } from "../lib/sseChat";
import { useSite } from "../site/SiteContext";

type StreamingState = {
  content: string;
  claims: Array<Record<string, unknown>> | null;
  verify_status: string | null;
} | null;

function newRequestUuid(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return crypto.randomUUID();
  }
  // jsdom fallback
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

export function AssistantPage() {
  const { t } = useTranslation("common");
  const { token } = useAuth();
  const { siteId } = useSite();
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const [stream, setStream] = useState<StreamingState>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  const sessionsKey = siteId ? chatSessionsCacheKey(siteId) : null;
  const sessionsPath = siteId ? `/api/v1/sites/${siteId}/chat/sessions` : null;
  const sessions = useCachedQuery<ChatSessionList>(sessionsKey, sessionsPath, token);

  const messagesKey = siteId && sessionId ? chatMessagesCacheKey(siteId, sessionId) : null;
  const messagesPath = siteId && sessionId
    ? `/api/v1/sites/${siteId}/chat/sessions/${sessionId}/messages`
    : null;
  const messages = useCachedQuery<ChatMessageList>(messagesKey, messagesPath, token);

  useEffect(() => {
    if (!sessionId && sessions.data && sessions.data.items.length > 0) {
      setSessionId(sessions.data.items[0].session_id);
    }
  }, [sessionId, sessions.data]);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight; // jsdom 无 scrollTo，直接赋值
    }
  }, [stream, messages.data]);

  if (!siteId) {
    return (
      <div className="panel">
        <h1>{t("assistant.title")}</h1>
        <p>
          {t("common.selectSiteFirst")} <Link to="/sites">{t("nav.sites")}</Link>
        </p>
      </div>
    );
  }

  async function createSession() {
    setSendError(null);
    try {
      const created = await apiFetch<{ session_id: string }>(
        `/api/v1/sites/${siteId}/chat/sessions`,
        { token, body: {}, method: "POST" },
      );
      sessions.refetch();
      setSessionId(created.session_id);
    } catch (err) {
      setSendError(apiErrorMessage(err, t));
    }
  }

  function handleSseEvent(event: ChatSseEvent) {
    if (event.type === "message_start") {
      setStream({ content: "", claims: null, verify_status: null });
    } else if (event.type === "delta") {
      setStream((prev) =>
        prev ? { ...prev, content: prev.content + event.data.text } : prev,
      );
    } else if (event.type === "claims") {
      setStream((prev) =>
        prev
          ? {
              ...prev,
              claims: event.data.claims as Array<Record<string, unknown>>,
              verify_status: event.data.verify_status,
            }
          : prev,
      );
    } else if (event.type === "done") {
      setStream(null);
      if (sessionId && siteId) {
        siteQueryCache.delete(chatMessagesCacheKey(siteId, sessionId));
        messages.refetch();
      }
    } else if (event.type === "error") {
      setStream(null);
      setSendError(
        event.data.code === "llm_quota_exceeded"
          ? t("assistant.quotaExceeded")
          : t("assistant.llmUnavailable"),
      );
    }
    // heartbeat: no-op
  }

  async function sendMessage() {
    const content = draft.trim();
    if (!content || !sessionId || !siteId) return;
    setSending(true);
    setSendError(null);
    setDraft("");
    try {
      await streamChatMessage(
        `/api/v1/sites/${siteId}/chat/sessions/${sessionId}/messages`,
        {
          token: token ?? "",
          body: { content, client_request_id: newRequestUuid() },
          apiBase: API_BASE,
          onEvent: handleSseEvent,
        },
      );
    } catch (err) {
      setStream(null);
      setSendError(apiErrorMessage(err, t));
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="stack">
      <header className="page-header">
        <h1>{t("assistant.title")}</h1>
        <p className="muted">{t("assistant.intro")}</p>
      </header>

      <div className="panel">
        <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
          <button type="button" onClick={createSession}>
            {t("assistant.newSession")}
          </button>
          <ul className="session-list">
            {(sessions.data?.items ?? []).map((s) => (
              <li key={s.session_id}>
                <button
                  type="button"
                  className={s.session_id === sessionId ? "active" : undefined}
                  onClick={() => setSessionId(s.session_id)}
                >
                  {s.title ?? `${t("assistant.sessionLabel")} ${s.session_id.slice(0, 8)}`}
                </button>
              </li>
            ))}
          </ul>
        </div>
        {sessions.error ? (
          <p className="error">{apiErrorMessage(sessions.error, t)}</p>
        ) : null}
        {sessions.data && sessions.data.items.length === 0 ? (
          <p className="muted">{t("assistant.noSessions")}</p>
        ) : null}
      </div>

      <div className="panel chat-panel" ref={scrollRef}>
        {messages.loading ? <p className="muted">{t("common.loading")}</p> : null}
        {messages.error ? (
          <p className="error">{apiErrorMessage(messages.error, t)}</p>
        ) : null}
        {(messages.data?.items ?? []).map((m) => (
          <MessageBubble key={m.seq} message={m} />
        ))}
        {stream ? <StreamingBubble stream={stream} /> : null}
      </div>

      <div className="panel chat-input">
        {sendError ? <p className="error">{sendError}</p> : null}
        <textarea
          value={draft}
          rows={3}
          placeholder={t("assistant.inputPlaceholder")}
          onChange={(e) => setDraft(e.target.value)}
        />
        <button
          type="button"
          onClick={sendMessage}
          disabled={sending || draft.trim().length === 0}
        >
          {sending ? t("assistant.sending") : t("assistant.send")}
        </button>
      </div>
    </div>
  );
}

export function ClaimsBadges({
  claims,
  verifyStatus,
}: {
  claims: Array<Record<string, unknown>> | null;
  verifyStatus: string | null;
}) {
  const { t } = useTranslation("common");
  if (!claims || claims.length === 0) return null;
  const verified = verifyStatus === "verified";
  return (
    <div className="claims-badges">
      <span className={`badge ${verified ? "claims-verified" : "claims-unverified"}`}>
        {verified
          ? t("assistant.claimsVerified", { count: claims.length })
          : t("assistant.claimsUnverified", { count: claims.length })}
      </span>
      {!verified ? <p className="error">{t("assistant.unverifiedWarning")}</p> : null}
    </div>
  );
}

function MessageBubble({ message }: { message: ChatMessageItem }) {
  const { t } = useTranslation("common");
  return (
    <div className={`chat-bubble role-${message.role}`}>
      <div className="chat-role">
        {message.role === "user" ? t("assistant.roleUser") : t("assistant.roleAssistant")}
      </div>
      <p className="chat-content">{message.content ?? ""}</p>
      <ClaimsBadges claims={message.claims} verifyStatus={message.verify_status} />
    </div>
  );
}

function StreamingBubble({ stream }: { stream: NonNullable<StreamingState> }) {
  const { t } = useTranslation("common");
  return (
    <div className="chat-bubble role-assistant streaming">
      <div className="chat-role">{t("assistant.roleAssistant")}</div>
      <p className="chat-content">{stream.content || t("assistant.thinking")}</p>
      <ClaimsBadges claims={stream.claims} verifyStatus={stream.verify_status} />
    </div>
  );
}
