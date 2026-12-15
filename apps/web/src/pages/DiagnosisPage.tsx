import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { apiFetch } from "../api/client";
import { useCachedQuery } from "../api/hooks";
import type {
  AgentTaskList,
  AgentTaskOut,
  DiagnosisFindingOut,
  DiagnosisRunDetail,
  DiagnosisRunList,
} from "../api/types";
import { useAuth } from "../auth/AuthContext";
import {
  agentTasksCacheKey,
  diagnosisRunCacheKey,
  diagnosisRunsCacheKey,
} from "../lib/cacheKeys";
import { apiErrorMessage } from "../lib/apiErrorMessage";
import {
  blockedReasonKey,
  evidenceLabelKey,
  formatEvidenceValue,
  isKnownBlockedReason,
  ruleNameKey,
} from "../lib/diagnosisDisplay";
import { useSite } from "../site/SiteContext";

// 因果链层（设计原则 2：顺序固定，报告按层排序）
const CAUSAL_LAYERS = [1, 2, 3, 4, 5, 6] as const;

const LAYER_LABEL_KEYS: Record<number, string> = {
  1: "diagnosis.layer1",
  2: "diagnosis.layer2",
  3: "diagnosis.layer3",
  4: "diagnosis.layer4",
  5: "diagnosis.layer5",
  6: "diagnosis.layer6",
};

export function DiagnosisPage() {
  const { t } = useTranslation("common");
  const { token } = useAuth();
  const { siteId } = useSite();
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionInfo, setActionInfo] = useState<string | null>(null);
  const [triggering, setTriggering] = useState(false);
  const [dismissTaskId, setDismissTaskId] = useState<string | null>(null);
  const [dismissReason, setDismissReason] = useState("");

  const runsKey = siteId ? diagnosisRunsCacheKey(siteId) : null;
  const runsPath = siteId ? `/api/v1/sites/${siteId}/diagnosis/runs` : null;
  const runs = useCachedQuery<DiagnosisRunList>(runsKey, runsPath, token);

  const effectiveRunId =
    selectedRunId ?? (runs.data && runs.data.items.length > 0 ? runs.data.items[0].id : null);
  const detailKey =
    siteId && effectiveRunId ? diagnosisRunCacheKey(siteId, effectiveRunId) : null;
  const detailPath = siteId && effectiveRunId
    ? `/api/v1/sites/${siteId}/diagnosis/runs/${effectiveRunId}`
    : null;
  const detail = useCachedQuery<DiagnosisRunDetail>(detailKey, detailPath, token);

  const tasksKey = siteId ? agentTasksCacheKey(siteId) : null;
  const tasksPath = siteId
    ? `/api/v1/sites/${siteId}/agent/tasks?limit=100`
    : null;
  const tasks = useCachedQuery<AgentTaskList>(tasksKey, tasksPath, token);

  const byLayer = useMemo(() => {
    const map = new Map<number, DiagnosisFindingOut[]>();
    for (const f of detail.data?.findings ?? []) {
      const list = map.get(f.causal_layer) ?? [];
      list.push(f);
      map.set(f.causal_layer, list);
    }
    return map;
  }, [detail.data]);

  if (!siteId) {
    return (
      <div className="panel">
        <h1>{t("diagnosis.title")}</h1>
        <p>
          {t("common.selectSiteFirst")} <Link to="/sites">{t("nav.sites")}</Link>
        </p>
      </div>
    );
  }

  async function runAction(path: string, body?: unknown, method = "POST") {
    setActionError(null);
    setActionInfo(null);
    try {
      await apiFetch(path, { token, body, method });
      runs.refetch();
      detail.refetch();
      tasks.refetch();
    } catch (err) {
      setActionError(apiErrorMessage(err, t));
    }
  }

  async function triggerDiagnosis() {
    setTriggering(true);
    setActionError(null);
    setActionInfo(null);
    try {
      await apiFetch(`/api/v1/sites/${siteId}/diagnosis/runs`, { token, body: {}, method: "POST" });
      setActionInfo(t("diagnosis.runQueued"));
      runs.refetch();
    } catch (err) {
      setActionError(apiErrorMessage(err, t));
    } finally {
      setTriggering(false);
    }
  }

  async function requestSuggestion(findingId: string) {
    setActionError(null);
    setActionInfo(null);
    try {
      await apiFetch(`/api/v1/sites/${siteId}/diagnosis/findings/${findingId}/suggestion`, {
        token,
        body: { task_type: "suggestion_brief" },
        method: "POST",
      });
      setActionInfo(t("diagnosis.suggestionQueued"));
      tasks.refetch();
    } catch (err) {
      setActionError(apiErrorMessage(err, t));
    }
  }

  async function taskTransition(taskId: string, action: string, reason?: string) {
    setActionError(null);
    setActionInfo(null);
    try {
      await apiFetch(`/api/v1/sites/${siteId}/agent/tasks/${taskId}/${action}`, {
        token,
        body: reason !== undefined ? { reason } : {},
        method: "POST",
      });
      setActionInfo(t("diagnosis.taskUpdated"));
      tasks.refetch();
    } catch (err) {
      setActionError(apiErrorMessage(err, t));
    }
  }

  return (
    <div className="stack">
      <header className="page-header">
        <h1>{t("diagnosis.title")}</h1>
        <p className="muted">{t("diagnosis.intro")}</p>
      </header>

      <div className="panel">
        <div style={{ display: "flex", gap: "0.75rem", alignItems: "center" }}>
          <button type="button" onClick={triggerDiagnosis} disabled={triggering}>
            {triggering ? t("diagnosis.triggering") : t("diagnosis.trigger")}
          </button>
          {actionInfo ? <span className="muted">{actionInfo}</span> : null}
        </div>
        {actionError ? <p className="error">{actionError}</p> : null}
        {runs.error ? <p className="error">{apiErrorMessage(runs.error, t)}</p> : null}
        <ul className="run-list">
          {(runs.data?.items ?? []).map((run) => (
            <li key={run.id}>
              <button
                type="button"
                onClick={() => setSelectedRunId(run.id)}
                className={run.id === effectiveRunId ? "active" : undefined}
              >
                {new Date(run.created_at).toLocaleString()} · {t(`diagnosis.runStatus.${run.status}`)}
                {run.completed_at
                  ? ` · ${t("diagnosis.findingsLabel")} ${Object.values(run.finding_counts).reduce((a, b) => a + b, 0)}`
                  : ""}
              </button>
            </li>
          ))}
        </ul>
        {runs.data && runs.data.items.length === 0 ? (
          <p className="muted">{t("diagnosis.noRuns")}</p>
        ) : null}
      </div>

      {detail.loading ? <p className="muted">{t("common.loading")}</p> : null}
      {detail.error ? <p className="error">{apiErrorMessage(detail.error, t)}</p> : null}

      {detail.data ? (
        <>
          <div className="panel">
            <h2>
              {t("diagnosis.reportTitle")} ·{" "}
              {t(`diagnosis.runStatus.${detail.data.status}`)}
            </h2>
            <p className="muted">
              {t("diagnosis.rulesetVersion")}: {detail.data.ruleset_version} ·{" "}
              {t("diagnosis.fingerprint")}: {detail.data.evidence_readonly.fingerprint ?? "—"}
            </p>
            {detail.data.last_error ? (
              <p className="error">
                {t("diagnosis.ruleErrors")}: {detail.data.last_error}
              </p>
            ) : null}
          </div>

          {CAUSAL_LAYERS.map((layer) => {
            const findings = byLayer.get(layer) ?? [];
            return (
              <section key={layer} className="panel">
                <h3>{t(LAYER_LABEL_KEYS[layer])}</h3>
                {layer === 6 && findings.length === 0 ? (
                  <p className="muted">{t("diagnosis.layerNotImplemented")}</p>
                ) : null}
                {findings.map((f) => (
                  <FindingCard
                    key={f.id}
                    finding={f}
                    onSuggestion={() => requestSuggestion(f.id)}
                    onAck={() =>
                      runAction(
                        `/api/v1/sites/${siteId}/diagnosis/findings/${f.id}/acknowledge`,
                        {},
                      )
                    }
                    onDismiss={() =>
                      runAction(
                        `/api/v1/sites/${siteId}/diagnosis/findings/${f.id}/dismiss`,
                        {},
                      )
                    }
                  />
                ))}
                {findings.length === 0 && layer !== 6 ? (
                  <p className="muted">{t("diagnosis.noFindingsInLayer")}</p>
                ) : null}
              </section>
            );
          })}

          <section className="panel">
            <h3>{t("diagnosis.agentTasks")}</h3>
            <p className="muted">{t("diagnosis.agentTasksHint")}</p>
            {tasks.error ? (
              <p className="error">{apiErrorMessage(tasks.error, t)}</p>
            ) : null}
            <ul className="task-list">
              {(tasks.data?.items ?? []).map((task) => (
                <li key={task.id} className="task-item">
                  <div>
                    <strong>{task.title}</strong>{" "}
                    <span className={`badge severity-${task.finding.severity}`}>
                      {t(`diagnosis.severity.${task.finding.severity}`)}
                    </span>{" "}
                    <span className="badge">
                      {task.status ? t(`diagnosis.taskStatus.${task.status}`) : t(`diagnosis.generationStatus.${task.generation_status}`)}
                    </span>
                  </div>
                  {task.generation_error ? (
                    <p className="error">
                      {t("diagnosis.generationError")}: {task.generation_error}
                    </p>
                  ) : null}
                  {typeof task.brief === "object" && Array.isArray(task.brief.action_steps) ? (
                    <ol>
                      {(task.brief.action_steps as string[]).map((step, i) => (
                        <li key={i}>{step}</li>
                      ))}
                    </ol>
                  ) : null}
                  <TaskActions
                    task={task}
                    onTransition={(action, reason) =>
                      taskTransition(task.id, action, reason)
                    }
                    dismissTaskId={dismissTaskId}
                    setDismissTaskId={setDismissTaskId}
                    dismissReason={dismissReason}
                    setDismissReason={setDismissReason}
                  />
                </li>
              ))}
            </ul>
            {(tasks.data?.items ?? []).length === 0 ? (
              <p className="muted">{t("diagnosis.noAgentTasks")}</p>
            ) : null}
          </section>
        </>
      ) : null}
    </div>
  );
}

function FindingCard({
  finding,
  onSuggestion,
  onAck,
  onDismiss,
}: {
  finding: DiagnosisFindingOut;
  onSuggestion: () => void;
  onAck: () => void;
  onDismiss: () => void;
}) {
  const { t } = useTranslation("common");
  const [expanded, setExpanded] = useState(false);
  const nameKey = ruleNameKey(finding.rule_id);
  const ruleName = nameKey ? t(nameKey) : null;
  const isBlocked = finding.status === "blocked";
  const blockedReason = isBlocked && finding.blocked_reason ? finding.blocked_reason : null;
  const reasonKnown = blockedReason != null && isKnownBlockedReason(blockedReason);

  return (
    <article className={`finding severity-${finding.severity}`}>
      <div className="finding-head">
        <span className={`badge severity-${finding.severity}`}>
          {t(`diagnosis.severity.${finding.severity}`)}
        </span>
        <strong>{finding.title}</strong>
        {ruleName ? (
          <span className="badge" title={finding.rule_id}>
            {ruleName}
          </span>
        ) : (
          <span className="badge">{finding.rule_id}</span>
        )}
        {finding.status !== "open" ? (
          <span className={`badge status-${finding.status}`}>
            {t(`diagnosis.findingStatus.${finding.status}`)}
          </span>
        ) : null}
        {blockedReason ? (
          <span className="badge status-blocked" title={blockedReason}>
            {t("diagnosis.blockedReason")}
            {": "}
            {reasonKnown ? t(blockedReasonKey(blockedReason)) : blockedReason}
          </span>
        ) : null}
      </div>
      <p>{finding.detail}</p>
      {isBlocked ? (
        <p className="muted finding-blocked-explainer">
          {t("diagnosis.blockedExplainer")}
        </p>
      ) : null}
      <button type="button" onClick={() => setExpanded(!expanded)}>
        {expanded ? t("diagnosis.hideEvidence") : t("diagnosis.showEvidence")}
      </button>
      {expanded ? (
        <EvidenceView evidence={finding.evidence} />
      ) : null}
      <div className="finding-actions">
        {finding.status === "open" ? (
          <>
            <button type="button" onClick={onSuggestion}>
              {t("diagnosis.requestSuggestion")}
            </button>
            <button type="button" onClick={onAck}>
              {t("diagnosis.acknowledge")}
            </button>
            <button type="button" onClick={onDismiss}>
              {t("diagnosis.dismissFinding")}
            </button>
          </>
        ) : null}
      </div>
    </article>
  );
}

function EvidenceView({ evidence }: { evidence: Record<string, unknown> }) {
  const { t } = useTranslation("common");
  const entries = Object.entries(evidence ?? {});
  if (entries.length === 0) {
    return <p className="muted">{t("diagnosis.evidenceEmpty")}</p>;
  }
  return (
    <div className="evidence-block">
      <dl className="evidence-kv">
        {entries.map(([key, value]) => {
          const labelKey = evidenceLabelKey(key);
          return (
            <div key={key} className="evidence-row">
              <dt>{labelKey ? t(labelKey) : key}</dt>
              <dd>{formatEvidenceValue(value)}</dd>
            </div>
          );
        })}
      </dl>
      <details>
        <summary>{t("diagnosis.rawEvidence")}</summary>
        <pre className="evidence-json">{JSON.stringify(evidence, null, 2)}</pre>
      </details>
    </div>
  );
}

function TaskActions({
  task,
  onTransition,
  dismissTaskId,
  setDismissTaskId,
  dismissReason,
  setDismissReason,
}: {
  task: AgentTaskOut;
  onTransition: (action: string, reason?: string) => void;
  dismissTaskId: string | null;
  setDismissTaskId: (id: string | null) => void;
  dismissReason: string;
  setDismissReason: (v: string) => void;
}) {
  const { t } = useTranslation("common");
  const status = task.status;
  if (status === null) return null;

  return (
    <div className="task-actions">
      {status === "proposed" ? (
        <button type="button" onClick={() => onTransition("approve")}>
          {t("diagnosis.approve")}
        </button>
      ) : null}
      {status === "approved" || status === "blocked" ? (
        <button type="button" onClick={() => onTransition("complete")}>
          {t("diagnosis.completeConfirm")}
        </button>
      ) : null}
      {status === "approved" ? (
        <button type="button" onClick={() => onTransition("block", "blocked")}>
          {t("diagnosis.block")}
        </button>
      ) : null}
      {status === "proposed" || status === "approved" || status === "blocked" ? (
        <button type="button" onClick={() => setDismissTaskId(task.id)}>
          {t("diagnosis.dismissTask")}
        </button>
      ) : null}
      {status === "dismissed" ? (
        <button type="button" onClick={() => onTransition("reopen")}>
          {t("diagnosis.reopen")}
        </button>
      ) : null}
      {dismissTaskId === task.id ? (
        <div className="dismiss-form">
          <input
            type="text"
            value={dismissReason}
            placeholder={t("diagnosis.dismissReasonPlaceholder")}
            onChange={(e) => setDismissReason(e.target.value)}
          />
          <button
            type="button"
            onClick={() => {
              onTransition("dismiss", dismissReason || "—");
              setDismissTaskId(null);
              setDismissReason("");
            }}
          >
            {t("diagnosis.confirmDismiss")}
          </button>
        </div>
      ) : null}
      {task.audit.completed_at ? (
        <span className="muted">
          {t("diagnosis.completedAt")}: {new Date(task.audit.completed_at).toLocaleString()}
        </span>
      ) : null}
    </div>
  );
}

export { CAUSAL_LAYERS };
