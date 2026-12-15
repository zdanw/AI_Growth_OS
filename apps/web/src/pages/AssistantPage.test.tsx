import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import "../i18n";
import { siteQueryCache } from "../lib/siteQueryCache";
import { parseSseBlock } from "../lib/sseChat";

const apiFetchMock = vi.fn();

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return {
    ...actual,
    API_BASE: "",
    apiFetch: (...args: unknown[]) => apiFetchMock(...args),
  };
});

vi.mock("../auth/AuthContext", () => ({
  useAuth: () => ({ token: "test-token" }),
}));

vi.mock("../site/SiteContext", () => ({
  useSite: () => ({
    siteId: "site-1",
    site: {
      id: "site-1",
      name: "S",
      domain: "s.com",
      timezone: "UTC",
      currency: "USD",
      allowed_hosts: [],
      created_at: "",
      updated_at: "",
    },
    setSite: vi.fn(),
  }),
}));

import { AssistantPage, ClaimsBadges } from "./AssistantPage";

const SESSIONS = {
  site_id: "site-1",
  items: [
    {
      session_id: "11111111-1111-1111-1111-111111111111",
      site_id: "site-1",
      title: "会话 A",
      created_at: "2026-12-12T00:00:00Z",
      last_message_at: null,
    },
  ],
  next_cursor: null,
};

const MESSAGES_EMPTY = { site_id: "site-1", session_id: SESSIONS.items[0].session_id, items: [] };

const MESSAGES_AFTER = {
  site_id: "site-1",
  session_id: SESSIONS.items[0].session_id,
  items: [
    {
      seq: 1,
      role: "user",
      content: "本周哪些页面价值下降？",
      claims: null,
      citations: null,
      verify_status: null,
      created_at: "2026-12-12T00:01:00Z",
      site_id: "site-1",
    },
    {
      seq: 2,
      role: "assistant",
      content: "首页本周商业价值下降。",
      claims: [{ claim: "首页价值下降", value: -35 }],
      citations: [],
      verify_status: "unverified",
      created_at: "2026-12-12T00:01:10Z",
      site_id: "site-1",
    },
  ],
};

function sseResponse(events: Array<[string, unknown]>): Response {
  const body = events
    .map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)
    .join("");
  return new Response(body, {
    status: 200,
    headers: { "content-type": "text/event-stream" },
  });
}

function sseRouter() {
  return async (path: string, options?: { method?: string }) => {
    const method = options?.method ?? "GET";
    if (method === "GET" && path.endsWith("/chat/sessions")) {
      return SESSIONS;
    }
    if (method === "GET" && path.includes("/messages")) {
      return MESSAGES_AFTER;
    }
    return {};
  };
}

beforeEach(() => {
  apiFetchMock.mockReset();
  apiFetchMock.mockImplementation(sseRouter());
});

afterEach(() => {
  cleanup();
  siteQueryCache.clear();
  vi.unstubAllGlobals();
});

// vitest globals:false → RTL 自动 cleanup 不生效，须显式清理
import { cleanup } from "@testing-library/react";

describe("parseSseBlock", () => {
  it("parses event and JSON data", () => {
    const event = parseSseBlock('event: delta\ndata: {"text":"你好"}');
    expect(event).toEqual({ type: "delta", data: { text: "你好" } });
  });

  it("returns null for non-event block", () => {
    expect(parseSseBlock("not an sse block")).toBeNull();
  });
});

describe("AssistantPage", () => {
  it("renders session list and history messages with unverified warning", async () => {
    render(<AssistantPage />);
    await waitFor(() => {
      expect(screen.getByText("会话 A")).toBeTruthy();
    });
    await waitFor(() => {
      expect(screen.getByText("首页本周商业价值下降。")).toBeTruthy();
    });
    // claims 徽标 + unverified 显著提示
    expect(screen.getByText("未验证（1 条数据断言）")).toBeTruthy();
    expect(
      screen.getByText("以下回答包含未经证据校验的数据断言，请勿直接作为决策依据。"),
    ).toBeTruthy();
  });

  it("streams SSE answer and shows verified badge while streaming", async () => {
    apiFetchMock.mockImplementation(async (path: string, options?: { method?: string }) => {
      if ((options?.method ?? "GET") === "GET" && path.endsWith("/chat/sessions")) {
        return SESSIONS;
      }
      if ((options?.method ?? "GET") === "GET" && path.includes("/messages")) {
        return MESSAGES_EMPTY;
      }
      return {};
    });

    // 不发 done：流式气泡保持挂载，可断言增量文本与 claims 徽标
    const fetchMock = vi.fn(async (_path: string, init?: RequestInit) => {
      // 校验发送体：content + client_request_id
      const body = JSON.parse(String(init?.body)) as { content: string; client_request_id: string };
      expect(body.content).toBe("主榜情况");
      expect(body.client_request_id).toMatch(/^[0-9a-f-]{36}$/);
      return sseResponse([
        ["message_start", { message_id: "m-1", session_id: SESSIONS.items[0].session_id }],
        ["delta", { text: "数据不足，无法回答。" }],
        [
          "claims",
          {
            claims: [{ claim: "样本断言", value: 1, evidence_refs: [] }],
            verify_status: "verified",
          },
        ],
      ]);
    });
    vi.stubGlobal("fetch", fetchMock as unknown as typeof fetch);

    render(<AssistantPage />);
    await waitFor(() => {
      expect(screen.getByText("会话 A")).toBeTruthy();
    });

    await userEvent.type(
      screen.getByPlaceholderText("例如：本周哪些页面价值下降了？"),
      "主榜情况",
    );
    await userEvent.click(screen.getByText("发送"));

    await waitFor(() => {
      expect(screen.getByText("数据不足，无法回答。")).toBeTruthy();
      expect(screen.getByText("已校验（1 条数据断言）")).toBeTruthy();
    });
    expect(screen.queryByText(/请勿直接作为决策依据/)).toBeNull();
    expect(fetchMock).toHaveBeenCalled();
  });

  it("SSE error event (llm_quota_exceeded) shows quota message", async () => {
    apiFetchMock.mockImplementation(async (path: string, options?: { method?: string }) => {
      if ((options?.method ?? "GET") === "GET" && path.endsWith("/chat/sessions")) {
        return SESSIONS;
      }
      if ((options?.method ?? "GET") === "GET" && path.includes("/messages")) {
        return MESSAGES_EMPTY;
      }
      return {};
    });

    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        sseResponse([["error", { code: "llm_quota_exceeded", message: "quota" }]]),
      ) as unknown as typeof fetch,
    );

    render(<AssistantPage />);
    await waitFor(() => {
      expect(screen.getByText("会话 A")).toBeTruthy();
    });

    await userEvent.type(
      screen.getByPlaceholderText("例如：本周哪些页面价值下降了？"),
      "hi",
    );
    await userEvent.click(screen.getByText("发送"));
    await waitFor(() => {
      expect(screen.getByText("今日 AI 用量已达上限，明天 0 点后恢复。")).toBeTruthy();
    });
  });
});

describe("ClaimsBadges", () => {
  it("renders verified badge without warning", () => {
    render(
      <ClaimsBadges
        claims={[{ claim: "a", value: 1 }]}
        verifyStatus="verified"
      />,
    );
    expect(screen.getByText("已校验（1 条数据断言）")).toBeTruthy();
    expect(screen.queryByText(/请勿直接作为决策依据/)).toBeNull();
  });

  it("renders nothing without claims (data-insufficient path is plain text)", () => {
    const { container } = render(<ClaimsBadges claims={null} verifyStatus={null} />);
    expect(container.textContent).toBe("");
  });
});
