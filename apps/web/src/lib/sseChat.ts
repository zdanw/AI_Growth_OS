/** SSE consumer for chat streaming (OPENAPI_PHASE2 §4 event protocol). */

export type ChatSseEvent =
  | { type: "message_start"; data: { message_id: string; session_id: string } }
  | { type: "delta"; data: { text: string } }
  | { type: "claims"; data: { claims: unknown[]; verify_status: string } }
  | { type: "done"; data: { seq: number; verify_status: string } }
  | { type: "error"; data: { code: string; message: string } }
  | { type: "heartbeat"; data: Record<string, never> };

/** Parses one complete SSE block ("event: X\n data: {...}"). */
export function parseSseBlock(block: string): ChatSseEvent | null {
  let event: string | null = null;
  let data: unknown = null;
  for (const line of block.split("\n")) {
    if (line.startsWith("event: ")) {
      event = line.slice(7).trim();
    } else if (line.startsWith("data: ")) {
      try {
        data = JSON.parse(line.slice(6));
      } catch {
        data = null;
      }
    }
  }
  if (event === null) return null;
  return { type: event as ChatSseEvent["type"], data: (data ?? {}) as never } as ChatSseEvent;
}

/**
 * POSTs a chat message and consumes the SSE response stream.
 * Calls onEvent for every parsed event; resolves when the stream ends.
 */
export async function streamChatMessage(
  path: string,
  options: {
    token: string;
    body: unknown;
    signal?: AbortSignal;
    apiBase: string;
    onEvent: (event: ChatSseEvent) => void;
  },
): Promise<void> {
  const res = await fetch(`${options.apiBase}${path}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${options.token}`,
    },
    body: JSON.stringify(options.body),
    signal: options.signal,
  });
  if (!res.ok || !res.body) {
    let code = "unknown";
    let message = `Request failed (${res.status})`;
    try {
      const body = (await res.json()) as { error?: { code?: string; message?: string } };
      code = body?.error?.code ?? code;
      message = body?.error?.message ?? message;
    } catch {
      // keep defaults
    }
    options.onEvent({ type: "error", data: { code, message } });
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx: number;
    while ((idx = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      const event = parseSseBlock(block);
      if (event !== null) {
        options.onEvent(event);
      }
    }
  }
  const rest = buffer.trim();
  if (rest) {
    const event = parseSseBlock(rest);
    if (event !== null) {
      options.onEvent(event);
    }
  }
}
