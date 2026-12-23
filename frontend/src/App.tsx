import { useCallback, useEffect, useRef, useState } from "react";

import { api, ApiError, getErrorMessage } from "./api/client";
import type { VoiceAttempt, VoiceExpenseSubmission } from "./api/voice";
import { AuditDrawer } from "./components/AuditDrawer";
import { BalancesPanel } from "./components/BalancesPanel";
import { ExpenseList } from "./components/ExpenseList";
import { GroupSetup } from "./components/GroupSetup";
import {
  AlertIcon,
  BrandMark,
  ChevronDownIcon,
  HistoryIcon,
  PlusIcon,
  RefreshIcon,
} from "./components/Icons";
import { LatestSplitCard } from "./components/LatestSplitCard";
import { Toast } from "./components/Toast";
import { VoicePanel } from "./components/VoicePanel";
import { initials } from "./lib/format";
import {
  loadActiveGroupId,
  loadSavedGroups,
  mergeSavedGroup,
  saveActiveGroupId,
  saveSavedGroups,
  type SavedGroup,
} from "./lib/storage";
import type {
  GroupCreatePayload,
  GroupState,
  ToastState,
  ToastTone,
  VoiceExpenseResponse,
} from "./types";

function LoadingScreen() {
  return (
    <div className="flex flex-col items-center justify-center px-4 py-24 text-center">
      <span className="h-10 w-10 animate-spin rounded-full border-2 border-sea-600/20 border-t-sea-600" />
      <p className="mt-4 text-sm font-medium text-ink/55">Loading your group…</p>
    </div>
  );
}

function ErrorScreen({
  message,
  onRetry,
  onNewGroup,
}: {
  message: string;
  onRetry: () => void;
  onNewGroup: () => void;
}) {
  return (
    <section className="mx-auto w-full max-w-lg px-4 py-16 sm:px-6">
      <div className="card p-6 text-center sm:p-8">
        <span className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-rose-50 text-rose-700">
          <AlertIcon className="h-6 w-6" />
        </span>
        <h1 className="mt-4 text-xl font-bold tracking-tight text-ink">
          Could not load this group
        </h1>
        <p className="mt-2 text-sm leading-relaxed text-ink/55">{message}</p>
        <div className="mt-5 flex flex-col gap-2 sm:flex-row sm:justify-center">
          <button type="button" onClick={onRetry} className="btn-primary justify-center">
            <RefreshIcon className="h-4 w-4" />
            Try again
          </button>
          <button type="button" onClick={onNewGroup} className="btn-secondary justify-center">
            <PlusIcon className="h-4 w-4" />
            Create a new group
          </button>
        </div>
      </div>
    </section>
  );
}

function GroupHeader({
  group,
  savedGroups,
  onSelectGroup,
}: {
  group: GroupState;
  savedGroups: SavedGroup[];
  onSelectGroup: (groupId: string) => void;
}) {
  const switcherGroups = savedGroups.some((saved) => saved.id === group.id)
    ? savedGroups
    : [{ id: group.id, name: group.name, lastOpenedAt: 0 }, ...savedGroups];

  return (
    <section className="flex flex-col gap-4 rounded-3xl border border-white/70 bg-white/65 p-5 shadow-soft backdrop-blur-sm sm:flex-row sm:items-end sm:justify-between sm:p-6">
      <div className="min-w-0">
        <p className="eyebrow">Active group</p>
        <h1 className="mt-1 text-3xl font-bold tracking-tight text-ink sm:text-4xl">
          {group.name}
        </h1>
        <div className="mt-3 flex flex-wrap gap-2">
          {group.members.map((member) => (
            <span
              key={member.id}
              className="inline-flex max-w-full items-center gap-2 rounded-full border border-ink/10 bg-white/80 px-2.5 py-1.5 text-sm font-medium text-ink/80"
            >
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-sea-100 text-[10px] font-bold text-sea-700">
                {initials(member.name)}
              </span>
              <span className="truncate">{member.name}</span>
              {member.upi_id ? (
                <span className="max-w-[9rem] truncate text-xs text-ink/40 sm:max-w-[12rem]">
                  · {member.upi_id}
                </span>
              ) : (
                <span className="text-xs text-ink/35">· no UPI</span>
              )}
            </span>
          ))}
        </div>
      </div>

      {switcherGroups.length > 1 ? (
        <label className="flex shrink-0 flex-col gap-1.5 text-[11px] font-bold uppercase tracking-[0.14em] text-ink/50">
          Switch group
          <span className="relative block">
            <select
              value={group.id}
              onChange={(event) => onSelectGroup(event.target.value)}
              className="w-full min-w-44 appearance-none rounded-2xl border border-ink/10 bg-white/85 py-2.5 pl-3.5 pr-9 text-sm font-semibold text-ink shadow-sm outline-none transition focus:border-sea-500 focus:ring-4 focus:ring-sea-500/10"
            >
              {switcherGroups.map((saved) => (
                <option key={saved.id} value={saved.id}>
                  {saved.name}
                </option>
              ))}
            </select>
            <ChevronDownIcon className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink/45" />
          </span>
        </label>
      ) : null}
    </section>
  );
}

export default function App() {
  const [savedGroups, setSavedGroups] = useState<SavedGroup[]>(() => loadSavedGroups());
  const [activeGroupId, setActiveGroupId] = useState<string | null>(() => loadActiveGroupId());
  const initialActiveGroupRef = useRef(activeGroupId);
  const [group, setGroup] = useState<GroupState | null>(null);
  const [loadingGroup, setLoadingGroup] = useState<boolean>(() => activeGroupId !== null);
  const [groupError, setGroupError] = useState<string | null>(null);
  const [setupOpen, setSetupOpen] = useState(false);
  const [auditOpen, setAuditOpen] = useState(false);
  const [latestResult, setLatestResult] = useState<VoiceExpenseResponse | null>(null);
  const [latestReplayed, setLatestReplayed] = useState(false);
  const [toast, setToast] = useState<ToastState | null>(null);

  const groupRequestRef = useRef(0);
  const toastIdRef = useRef(0);

  const showToast = useCallback((message: string, tone: ToastTone = "info") => {
    toastIdRef.current += 1;
    setToast({ id: toastIdRef.current, message, tone });
  }, []);

  const dismissToast = useCallback(() => setToast(null), []);

  const applyGroupState = useCallback((state: GroupState) => {
    setGroup(state);
    setActiveGroupId(state.id);
    saveActiveGroupId(state.id);
    setSavedGroups((previous) => {
      const next = mergeSavedGroup(previous, {
        id: state.id,
        name: state.name,
        lastOpenedAt: Date.now(),
      });
      saveSavedGroups(next);
      return next;
    });
  }, []);

  const refreshGroup = useCallback(
    async (groupId: string, options?: { silent?: boolean }): Promise<GroupState | null> => {
      const requestId = ++groupRequestRef.current;
      if (!options?.silent) {
        setLoadingGroup(true);
      }
      try {
        const state = await api.getGroup(groupId);
        if (requestId === groupRequestRef.current) {
          applyGroupState(state);
          setGroupError(null);
        }
        return state;
      } catch (caught) {
        if (requestId === groupRequestRef.current) {
          if (caught instanceof ApiError && caught.status === 404) {
            setSavedGroups((previous) => {
              const next = previous.filter((saved) => saved.id !== groupId);
              saveSavedGroups(next);
              return next;
            });
            setActiveGroupId(null);
            saveActiveGroupId(null);
            setGroup(null);
            setGroupError(null);
            setSetupOpen(false);
            setLatestResult(null);
            setLatestReplayed(false);
            setAuditOpen(false);
            showToast("That group no longer exists. Create a new one to continue.", "info");
          } else {
            setGroupError(getErrorMessage(caught));
          }
        }
        return null;
      } finally {
        if (requestId === groupRequestRef.current) {
          setLoadingGroup(false);
        }
      }
    },
    [applyGroupState, showToast],
  );

  useEffect(() => {
    const initialId = initialActiveGroupRef.current;
    if (initialId) {
      void refreshGroup(initialId);
    }
  }, [refreshGroup]);

  const currentGroupId = group?.id ?? null;

  useEffect(() => {
    if (!currentGroupId) {
      return;
    }
    const refreshSilently = () => {
      if (document.visibilityState === "visible") {
        void refreshGroup(currentGroupId, { silent: true });
      }
    };
    const timer = window.setInterval(refreshSilently, 15000);
    document.addEventListener("visibilitychange", refreshSilently);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refreshSilently);
    };
  }, [currentGroupId, refreshGroup]);

  const handleSelectGroup = useCallback(
    (groupId: string) => {
      if (groupId === group?.id) {
        return;
      }
      setGroup(null);
      setLatestResult(null);
      setLatestReplayed(false);
      setGroupError(null);
      setAuditOpen(false);
      setActiveGroupId(groupId);
      saveActiveGroupId(groupId);
      void refreshGroup(groupId);
    },
    [group?.id, refreshGroup],
  );

  const handleCreateGroup = useCallback(
    async (payload: GroupCreatePayload) => {
      const created = await api.createGroup(payload);
      setSavedGroups((previous) => {
        const next = mergeSavedGroup(previous, {
          id: created.id,
          name: created.name,
          lastOpenedAt: Date.now(),
        });
        saveSavedGroups(next);
        return next;
      });
      setActiveGroupId(created.id);
      saveActiveGroupId(created.id);
      setLatestResult(null);
      setLatestReplayed(false);
      setGroupError(null);
      setGroup(null);
      setSetupOpen(false);
      const state = await refreshGroup(created.id);
      if (state) {
        showToast("Group created. Hold the mic to add your first bill.", "success");
      }
    },
    [refreshGroup, showToast],
  );

  const handleExpenseCreated = useCallback(
    (submission: VoiceExpenseSubmission, attempt: VoiceAttempt) => {
      if (!group || attempt.groupId !== group.id) {
        return;
      }
      const data = submission.data;
      setGroup((previous) =>
        previous && previous.id === group.id
          ? {
              ...previous,
              balances: data.balances,
              settlements: data.settlements,
            }
          : previous,
      );
      setLatestResult(data);
      setLatestReplayed(submission.replayed);
      if (submission.replayed) {
        showToast("Already saved — restored the original split.", "success");
      } else if (data.expense.is_correction) {
        showToast(`Correction saved — now version ${data.expense.version}.`, "success");
      } else {
        showToast("Bill split and saved.", "success");
      }
      void refreshGroup(group.id, { silent: true });
    },
    [group, refreshGroup, showToast],
  );

  const handleRetryInitial = useCallback(() => {
    if (activeGroupId) {
      setGroupError(null);
      void refreshGroup(activeGroupId);
    }
  }, [activeGroupId, refreshGroup]);

  const showSetupScreen = setupOpen || (!activeGroupId && !group);
  const handleCloseAudit = useCallback(() => setAuditOpen(false), []);

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="sticky top-0 z-30 border-b border-white/50 bg-paper/80 backdrop-blur-xl">
        <div className="mx-auto flex w-full max-w-6xl items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex min-w-0 items-center gap-2.5">
            <BrandMark className="h-9 w-9 shrink-0" />
            <div className="min-w-0">
              <p className="text-[15px] font-bold leading-none tracking-tight text-ink">
                Voice Splitter
              </p>
              <p className="mt-1 hidden text-[11px] font-semibold uppercase tracking-[0.14em] text-ink/40 sm:block">
                Speak the bill · settle in paise
              </p>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            {group && !showSetupScreen ? (
              <button
                type="button"
                onClick={() => setAuditOpen(true)}
                className="btn-ghost px-2.5 sm:px-3"
                aria-label="Open correction history"
              >
                <HistoryIcon className="h-4 w-4" />
                <span className="hidden sm:inline">History</span>
              </button>
            ) : null}
            {!showSetupScreen ? (
              <button
                type="button"
                onClick={() => setSetupOpen(true)}
                className="btn-secondary px-3 py-2 text-xs sm:text-sm"
              >
                <PlusIcon className="h-4 w-4" />
                New group
              </button>
            ) : null}
          </div>
        </div>
      </header>

      <main className="flex-1">
        {showSetupScreen ? (
          <GroupSetup
            onCreate={handleCreateGroup}
            onCancel={group || savedGroups.length > 0 ? () => setSetupOpen(false) : undefined}
          />
        ) : loadingGroup && !group ? (
          <LoadingScreen />
        ) : !group ? (
          <ErrorScreen
            message={groupError ?? "Something went wrong while loading this group."}
            onRetry={handleRetryInitial}
            onNewGroup={() => setSetupOpen(true)}
          />
        ) : (
          <div className="mx-auto w-full max-w-6xl px-4 py-5 sm:px-6 sm:py-7">
            <div className="space-y-5">
              <GroupHeader
                group={group}
                savedGroups={savedGroups}
                onSelectGroup={handleSelectGroup}
              />

              <div className="grid gap-5 lg:grid-cols-[minmax(0,1.12fr)_minmax(0,0.88fr)] lg:items-start">
                <div className="space-y-5">
                  <VoicePanel group={group} onExpenseCreated={handleExpenseCreated} />

                  {latestResult && latestResult.expense.group_id === group.id ? (
                    <LatestSplitCard
                      result={latestResult}
                      replayed={latestReplayed}
                      onDismiss={() => setLatestResult(null)}
                    />
                  ) : null}

                  <ExpenseList expenses={group.expenses} />
                </div>

                <aside className="space-y-5 lg:sticky lg:top-24">
                  <BalancesPanel
                    group={group}
                    refreshing={loadingGroup}
                    onRefresh={() => {
                      void refreshGroup(group.id);
                    }}
                    onToast={showToast}
                  />
                </aside>
              </div>
            </div>
          </div>
        )}
      </main>

      {!showSetupScreen && group ? (
        <footer className="mx-auto w-full max-w-6xl px-4 pb-6 pt-2 text-center text-[11px] leading-relaxed text-ink/35 sm:px-6">
          Splits and remainders are calculated by the backend in integer paise — never by
          the LLM or this interface.
        </footer>
      ) : null}

      {group ? (
        <AuditDrawer open={auditOpen} group={group} onClose={handleCloseAudit} />
      ) : null}

      <Toast toast={toast} onDismiss={dismissToast} />
    </div>
  );
}
