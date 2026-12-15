import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import "../i18n";
import { ApiError } from "../api/client";
import { siteQueryCache } from "../lib/siteQueryCache";

const apiFetchMock = vi.fn();

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return {
    ...actual,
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

import { DiagnosisPage } from "./DiagnosisPage";

type Finding = Record<string, unknown> & { id: string };

function finding(partial: Partial<Finding> = {}): Finding {
  return {
    id: partial.id ?? "f-1",
    rule_id: "R1-TECH-001",
    causal_layer: 1,
    severity: "medium",
    title: (partial.title as string) ?? "风险信号 L1",
    detail: "详情",
    evidence: { clicks: 12 },
    status: "open",
    blocked_reason: null,
    rule_disabled: false,
    ...partial,
  };
}

const RUN_LIST = {
  site_id: "site-1",
  items: [
    {
      id: "run-1",
      site_id: "site-1",
      status: "complete",
      created_at: "2026-12-12T00:00:00Z",
      completed_at: "2026-12-12T00:01:00Z",
      ruleset_version: "ruleset-1.0.0",
      config_version: "cfg-1",
      finding_counts: { open: 1 },
    },
  ],
  next_cursor: null,
};

function runDetail(findings: Finding[]) {
  return {
    id: "run-1",
    site_id: "site-1",
    status: "complete",
    created_at: "2026-12-12T00:00:00Z",
    started_at: null,
    completed_at: "2026-12-12T00:01:00Z",
    ruleset_version: "ruleset-1.0.0",
    config_version: "cfg-1",
    last_error: null,
    evidence_readonly: { fingerprint: "fp-1", versions: { ruleset_version: "ruleset-1.0.0" } },
    findings,
  };
}

const EMPTY_TASKS = { site_id: "site-1", items: [], next_cursor: null };

function route(getFindings: () => Finding[], getTasks: () => unknown = () => EMPTY_TASKS) {
  return async (path: string, options?: { method?: string }) => {
    const method = options?.method ?? "GET";
    if (method === "GET" && path.endsWith("/diagnosis/runs")) {
      return RUN_LIST;
    }
    if (method === "GET" && path.includes("/diagnosis/runs/run-1")) {
      return runDetail(getFindings());
    }
    if (method === "GET" && path.includes("/agent/tasks")) {
      return getTasks();
    }
    return {};
  };
}

beforeEach(() => {
  apiFetchMock.mockReset();
  apiFetchMock.mockImplementation(route(() => [finding()]));
});

// vitest globals:false → RTL 自动 cleanup 不生效，须显式清理
afterEach(() => {
  cleanup();
  siteQueryCache.clear();
});

describe("DiagnosisPage", () => {
  it("renders causal-chain groups with blocked/insufficient_data markers", async () => {
    apiFetchMock.mockImplementation(
      route(() => [
        finding({ id: "f-1", title: "风险信号 L1", causal_layer: 1, severity: "high" }),
        finding({
          id: "f-2",
          title: "外链阻断风险",
          causal_layer: 6,
          status: "blocked",
          blocked_reason: "lpv_stale",
          severity: "medium",
        }),
        finding({ id: "f-3", title: "数据不足观察", causal_layer: 4, status: "insufficient_data", severity: "low" }),
      ]),
    );
    render(<DiagnosisPage />);

    await waitFor(() => {
      expect(screen.getByText("风险信号 L1")).toBeTruthy();
    });
    expect(screen.getByText("层 1 · 技术可达")).toBeTruthy();
    expect(screen.getByText("层 6 · 外链（未实现）")).toBeTruthy();
    expect(screen.getByText("数据门禁阻断")).toBeTruthy();
    expect(screen.getByText("阻断原因: lpv_stale")).toBeTruthy();
    expect(screen.getByText("数据不足")).toBeTruthy();
  });

  it("shows layer 6 not_implemented placeholder when no layer-6 findings", async () => {
    render(<DiagnosisPage />);
    await waitFor(() => {
      expect(screen.getByText("风险信号 L1")).toBeTruthy();
    });
    expect(
      screen.getByText("外链诊断暂未实现（not_implemented 占位，非「没有问题」）。"),
    ).toBeTruthy();
  });

  it("evidence expands frozen snapshot values", async () => {
    render(<DiagnosisPage />);
    await waitFor(() => {
      expect(screen.getByText("风险信号 L1")).toBeTruthy();
    });
    await userEvent.click(screen.getByText("展开证据"));
    expect(screen.getByText(/"clicks": 12/)).toBeTruthy();
  });

  it("trigger diagnosis shows 409 diagnosis_running message", async () => {
    render(<DiagnosisPage />);
    await waitFor(() => {
      expect(screen.getByText("风险信号 L1")).toBeTruthy();
    });

    apiFetchMock.mockImplementation(async (_path: string, options?: { method?: string }) => {
      if ((options?.method ?? "GET") === "POST" && _path.endsWith("/diagnosis/runs")) {
        throw new ApiError(
          409,
          { error: { code: "diagnosis_running", message: "..." } },
          "fail",
        );
      }
      return {};
    });

    await userEvent.click(screen.getByText("触发诊断"));
    await waitFor(() => {
      expect(screen.getByText("该站点已有进行中的诊断，请稍候。")).toBeTruthy();
    });
  });

  it("requestSuggestion conflict (409) surfaces suggestion_conflict message", async () => {
    render(<DiagnosisPage />);
    await waitFor(() => {
      expect(screen.getByText("风险信号 L1")).toBeTruthy();
    });

    apiFetchMock.mockImplementation(async (path: string, options?: { method?: string }) => {
      if ((options?.method ?? "GET") === "POST" && path.includes("/suggestion")) {
        throw new ApiError(
          409,
          { error: { code: "suggestion_conflict", message: "..." } },
          "fail",
        );
      }
      return {};
    });

    await userEvent.click(screen.getByText("生成建议"));
    await waitFor(() => {
      expect(screen.getByText("该发现已有有效建议任务，不能重复生成。")).toBeTruthy();
    });
  });

  it("agent task list renders proposed task and approve posts transition", async () => {
    const tasks = {
      site_id: "site-1",
      items: [
        {
          id: "task-1",
          site_id: "site-1",
          task_type: "suggestion_brief",
          status: "proposed",
          generation_status: "succeeded",
          generation_error: null,
          title: "建议任务",
          brief: { action_steps: ["步骤 1"], risk_notes: "r", user_experience_field: "" },
          finding: { id: "f-1", rule_id: "R1-TECH-001", causal_layer: 1, severity: "high" },
          audit: {
            approved_by: null,
            approved_at: null,
            dismissed_reason: null,
            completed_at: null,
            reopened_at: null,
          },
          created_at: "2026-12-12T00:02:00Z",
        },
      ],
      next_cursor: null,
    };
    apiFetchMock.mockImplementation(async (path: string, options?: { method?: string }) => {
      const method = options?.method ?? "GET";
      if (method === "GET" && path.includes("/agent/tasks")) {
        return tasks;
      }
      if (method === "POST" && path.includes("/agent/tasks/task-1/approve")) {
        return { site_id: "site-1", task_id: "task-1", status: "approved" };
      }
      return route(() => [finding()])(path, options);
    });

    render(<DiagnosisPage />);
    await waitFor(() => {
      expect(screen.getByText("建议任务")).toBeTruthy();
    });
    expect(screen.getByText("待审批")).toBeTruthy();
    expect(screen.getByText("步骤 1")).toBeTruthy();

    await userEvent.click(screen.getByText("批准"));
    await waitFor(() => {
      expect(apiFetchMock).toHaveBeenCalledWith(
        "/api/v1/sites/site-1/agent/tasks/task-1/approve",
        expect.objectContaining({ body: {} }),
      );
    });
  });
});
