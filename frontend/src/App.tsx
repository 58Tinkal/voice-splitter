import { useCallback, useEffect, useRef, useState } from "react";

import { api, ApiError, getErrorMessage } from "./api/client";
import type { VoiceAttempt, VoiceExpenseSubmission } from "./api/voice";
import { AuditDrawer } from "./components/AuditDrawer";
import { AuthScreen } from "./components/AuthScreen";
import { BalancesPanel } from "./components/BalancesPanel";
import { DeleteExpenseDialog } from "./components/DeleteExpenseDialog";
import { EditExpenseDialog } from "./components/EditExpenseDialog";
import { EditUpiDialog } from "./components/EditUpiDialog";
import { ExpenseList } from "./components/ExpenseList";
import { GroupSetup } from "./components/GroupSetup";
import { MarkPaidDialog, type PaymentConfirmation } from "./components/MarkPaidDialog";
import { NetAcrossGroups } from "./components/NetAcrossGroups";
import { ProfileMenu } from "./components/ProfileMenu";
import {
  AlertIcon,
  BrandMark,
  ChevronDownIcon,
  CopyIcon,
  HistoryIcon,
  PlusIcon,
  RefreshIcon,
} from "./components/Icons";
import { LatestSplitCard } from "./components/LatestSplitCard";
import { Toast } from "./components/Toast";
import { VoicePanel } from "./components/VoicePanel";
import { initials } from "./lib/format";
import {
  buildInviteUrl,
  clearInviteFromUrl,
  copyTextToClipboard,
  hasRawInviteParam,
  parseInviteGroupId,
} from "./lib/invite";
import {
  loadActiveGroupId,
  loadSavedGroups,
  mergeSavedGroup,
  saveActiveGroupId,
  saveSavedGroups,
  type SavedGroup,
} from "./lib/storage";
import type {
  ExpenseSummary,
  GroupCreatePayload,
  GroupState,
  Member,
  MyBalances,
  Settlement,
  SettlementPayment,
  ToastState,
  ToastTone,
  User,
  VoiceExpenseResponse,
} from "./types";

function LoadingScreen({ label = "Loading your group…" }: { label?: string }) {
  return (
    <div className="flex flex-col items-center justify-center px-4 py-24 text-center">
      <span className="h-10 w-10 animate-spin rounded-full border-2 border-sea-600/20 border-t-sea-600" />
      <p className="mt-4 text-sm font-medium text-ink/55">{label}</p>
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
  onCopyInvite,
}: {
  group: GroupState;
  savedGroups: SavedGroup[];
  onSelectGroup: (groupId: string) => void;
  onCopyInvite: () => void;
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

      <div className="flex shrink-0 flex-wrap items-end gap-2">
        <button
          type="button"
          onClick={onCopyInvite}
          className="btn-secondary px-3 py-2.5 text-xs sm:text-sm"
          title="Copy a private link that lets another signed-in user join this group"
        >
          <CopyIcon className="h-4 w-4" />
          Invite link
        </button>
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
      </div>
    </section>
  );
}

export default function App() {
  const [savedGroups, setSavedGroups] = useState<SavedGroup[]>(() => loadSavedGroups());
  const [activeGroupId, setActiveGroupId] = useState<string | null>(() => loadActiveGroupId());
  const [group, setGroup] = useState<GroupState | null>(null);
  const [loadingGroup, setLoadingGroup] = useState<boolean>(() => activeGroupId !== null);
  const [groupError, setGroupError] = useState<string | null>(null);
  const [setupOpen, setSetupOpen] = useState(false);
  const [auditOpen, setAuditOpen] = useState(false);
  const [latestResult, setLatestResult] = useState<VoiceExpenseResponse | null>(null);
  const [latestReplayed, setLatestReplayed] = useState(false);
  const [toast, setToast] = useState<ToastState | null>(null);
  const [currentUser, setCurrentUser] = useState<User | null>(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [loadingGroups, setLoadingGroups] = useState(false);
  const [pendingInviteGroupId, setPendingInviteGroupId] = useState<string | null>(() =>
    parseInviteGroupId(typeof window === "undefined" ? "" : window.location.search),
  );
  const [loggingOut, setLoggingOut] = useState(false);
  const [editingExpense, setEditingExpense] = useState<ExpenseSummary | null>(null);
  const [deletingExpense, setDeletingExpense] = useState<ExpenseSummary | null>(null);
  const [markingPaid, setMarkingPaid] = useState<Settlement | null>(null);
  const [editingMember, setEditingMember] = useState<Member | null>(null);
  const [netSummary, setNetSummary] = useState<MyBalances | null>(null);
  const [netLoading, setNetLoading] = useState(false);

  const groupRequestRef = useRef(0);
  const groupEtagRef = useRef<string | null>(null);
  const toastIdRef = useRef(0);
  const currentUserRef = useRef<User | null>(null);
  const initialLoadDoneRef = useRef(false);

  const showToast = useCallback((message: string, tone: ToastTone = "info") => {
    toastIdRef.current += 1;
    setToast({ id: toastIdRef.current, message, tone });
  }, []);

  const dismissToast = useCallback(() => setToast(null), []);

  const clearSessionState = useCallback((clearStoredGroups: boolean) => {
    groupRequestRef.current += 1;
    currentUserRef.current = null;
    initialLoadDoneRef.current = false;
    setCurrentUser(null);
    setGroup(null);
    setGroupError(null);
    setLoadingGroup(false);
    setLoadingGroups(false);
    setSetupOpen(false);
    setAuditOpen(false);
    setLatestResult(null);
    setLatestReplayed(false);
    setEditingExpense(null);
    setDeletingExpense(null);
    setMarkingPaid(null);
    setEditingMember(null);
    setActiveGroupId(null);
    saveActiveGroupId(null);
    if (clearStoredGroups) {
      setSavedGroups([]);
      saveSavedGroups([]);
    }
  }, []);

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

  const refreshNetSummary = useCallback(async () => {
    setNetLoading(true);
    try {
      setNetSummary(await api.myBalances());
    } catch {
      // Best effort: keep the last known summary and let a retry refresh it.
    } finally {
      setNetLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!currentUser) {
      setNetSummary(null);
      return;
    }
    void refreshNetSummary();
  }, [
    currentUser,
    group?.id,
    group?.payments.length,
    group?.expenses.length,
    refreshNetSummary,
  ]);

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
          if (caught instanceof ApiError && caught.status === 401) {
            // The API client dispatches the unauthorized event that locks the UI.
            return null;
          }
          if (caught instanceof ApiError && (caught.status === 404 || caught.status === 403)) {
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
            showToast(
              caught.status === 403
                ? "You no longer have access to that group."
                : "That group no longer exists. Create a new one to continue.",
              "info",
            );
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
    if (hasRawInviteParam() && parseInviteGroupId(window.location.search) === null) {
      clearInviteFromUrl();
    }
  }, []);

  const syncGroupId = group?.id ?? null;
  useEffect(() => {
    // Background sync: poll the open group with its ETag so other members'
    // expenses, edits, and completed payments appear without a manual refresh.
    groupEtagRef.current = null;
    if (!syncGroupId) {
      return;
    }
    let active = true;
    let timer: number | null = null;
    const poll = async () => {
      if (document.visibilityState === "visible") {
        try {
          const result = await api.pollGroup(syncGroupId, groupEtagRef.current);
          if (!active) {
            return;
          }
          if (result.etag) {
            groupEtagRef.current = result.etag;
          }
          if (!result.notModified && result.state) {
            applyGroupState(result.state);
          }
        } catch {
          // Background sync is best-effort; the manual refresh still works.
        }
      }
      if (active) {
        timer = window.setTimeout(poll, 15_000);
      }
    };
    timer = window.setTimeout(poll, 15_000);
    return () => {
      active = false;
      if (timer !== null) {
        window.clearTimeout(timer);
      }
    };
  }, [applyGroupState, syncGroupId]);

  useEffect(() => {
    let active = true;
    api
      .me()
      .then((user) => {
        if (!active) {
          return;
        }
        currentUserRef.current = user;
        setLoadingGroups(true);
        setCurrentUser(user);
      })
      .catch((caught) => {
        if (!active) {
          return;
        }
        if (caught instanceof ApiError && caught.status === 401) {
          clearSessionState(true);
          return;
        }
        currentUserRef.current = null;
        setCurrentUser(null);
      })
      .finally(() => {
        if (active) {
          setAuthChecking(false);
        }
      });
    return () => {
      active = false;
    };
  }, [clearSessionState]);

  useEffect(() => {
    const handleUnauthorized = () => {
      if (currentUserRef.current === null) {
        return;
      }
      clearSessionState(true);
      showToast("Session expired — please sign in again.", "info");
    };
    window.addEventListener("voice-splitter:unauthorized", handleUnauthorized);
    return () => {
      window.removeEventListener("voice-splitter:unauthorized", handleUnauthorized);
    };
  }, [clearSessionState, showToast]);

  useEffect(() => {
    if (authChecking || !currentUser || initialLoadDoneRef.current) {
      return;
    }
    initialLoadDoneRef.current = true;
    const userId = currentUser.id;
    const inviteId = pendingInviteGroupId;

    const loadGroups = async () => {
      try {
        let joinedFromInvite: Awaited<ReturnType<typeof api.joinGroup>> | null =
          null;

        if (inviteId) {
          try {
            joinedFromInvite = await api.joinGroup(inviteId);
            if (currentUserRef.current?.id !== userId) {
              return;
            }
            setPendingInviteGroupId(null);
            clearInviteFromUrl();
          } catch (caught) {
            if (caught instanceof ApiError && caught.status === 401) {
              return;
            }
            if (currentUserRef.current?.id !== userId) {
              return;
            }
            if (caught instanceof ApiError && caught.status === 404) {
              setPendingInviteGroupId(null);
              clearInviteFromUrl();
              showToast(
                "That invite link is invalid or the group no longer exists.",
                "info",
              );
            } else if (caught instanceof ApiError && caught.status >= 400 && caught.status < 500) {
              setPendingInviteGroupId(null);
              clearInviteFromUrl();
              showToast("That invite link is no longer valid.", "info");
            } else {
              showToast(getErrorMessage(caught), "error");
            }
          }
        }

        let availableGroups: Awaited<ReturnType<typeof api.listGroups>> = [];
        let loadedGroups = false;
        try {
          availableGroups = await api.listGroups();
          loadedGroups = true;
        } catch (caught) {
          if (caught instanceof ApiError && caught.status === 401) {
            return;
          }
          showToast(getErrorMessage(caught), "error");
        }
        if (currentUserRef.current?.id !== userId) {
          return;
        }

        setSavedGroups((previous) => {
          const previousById = new Map(previous.map((saved) => [saved.id, saved]));
          const nextById = new Map<string, SavedGroup>();
          if (loadedGroups) {
            for (const available of availableGroups) {
              const existing = previousById.get(available.id);
              nextById.set(available.id, {
                id: available.id,
                name: available.name,
                lastOpenedAt:
                  existing?.lastOpenedAt ?? (Date.parse(available.created_at) || 0),
              });
            }
          } else {
            for (const saved of previous) {
              nextById.set(saved.id, saved);
            }
          }
          if (joinedFromInvite && !nextById.has(joinedFromInvite.id)) {
            nextById.set(joinedFromInvite.id, {
              id: joinedFromInvite.id,
              name: joinedFromInvite.name,
              lastOpenedAt: Date.now(),
            });
          }
          const next = [...nextById.values()].sort(
            (left, right) => right.lastOpenedAt - left.lastOpenedAt,
          );
          saveSavedGroups(next);
          return next;
        });

        if (joinedFromInvite) {
          setActiveGroupId(joinedFromInvite.id);
          saveActiveGroupId(joinedFromInvite.id);
          const state = await refreshGroup(joinedFromInvite.id);
          if (state && currentUserRef.current?.id === userId) {
            showToast(`Invite accepted — opened “${state.name}”.`, "success");
            return;
          }
        }

        const storedId = loadActiveGroupId();
        const fallbackGroups = joinedFromInvite
          ? availableGroups.filter((candidate) => candidate.id !== joinedFromInvite?.id)
          : availableGroups;
        const initialId = storedId ?? fallbackGroups[0]?.id ?? null;
        if (!initialId || initialId === joinedFromInvite?.id) {
          return;
        }
        const state = await refreshGroup(initialId);
        if (
          state === null &&
          fallbackGroups[0] &&
          fallbackGroups[0].id !== initialId &&
          currentUserRef.current?.id === userId
        ) {
          await refreshGroup(fallbackGroups[0].id);
        }
      } finally {
        if (currentUserRef.current?.id === userId) {
          setLoadingGroups(false);
        }
      }
    };

    void loadGroups();
  }, [authChecking, currentUser, pendingInviteGroupId, refreshGroup, showToast]);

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

  const handleAuthenticated = useCallback((user: User) => {
    currentUserRef.current = user;
    initialLoadDoneRef.current = false;
    setLoadingGroups(true);
    setCurrentUser(user);
    setGroup(null);
    setGroupError(null);
    setSetupOpen(false);
    setAuditOpen(false);
    setLatestResult(null);
    setLatestReplayed(false);
    setEditingExpense(null);
    setDeletingExpense(null);
    setMarkingPaid(null);
    setEditingMember(null);
    setSavedGroups([]);
    saveSavedGroups([]);
    setActiveGroupId(null);
    saveActiveGroupId(null);
  }, []);

  const handleLogout = useCallback(async () => {
    if (loggingOut) {
      return;
    }
    setLoggingOut(true);
    try {
      await api.logout();
    } catch {
      // Even if the server is unreachable, drop the local signed-in view.
    } finally {
      setLoggingOut(false);
      clearSessionState(true);
      showToast("Signed out.", "info");
    }
  }, [clearSessionState, loggingOut, showToast]);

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
      setEditingExpense(null);
      setDeletingExpense(null);
      setMarkingPaid(null);
      setEditingMember(null);
      setActiveGroupId(groupId);
      saveActiveGroupId(groupId);
      void refreshGroup(groupId);
    },
    [group?.id, refreshGroup],
  );

  const handleCopyInvite = useCallback(async () => {
    if (!group) {
      return;
    }
    const inviteUrl = buildInviteUrl(group.id, window.location.href);
    const copied = await copyTextToClipboard(inviteUrl);
    if (copied) {
      showToast(
        "Invite link copied. Anyone signed in with it can join this group.",
        "success",
      );
    } else {
      showToast(
        `Could not copy automatically. Share this link: ${inviteUrl}`,
        "error",
      );
    }
  }, [group, showToast]);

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

  const handleRequestEdit = useCallback((expense: ExpenseSummary) => {
    setEditingExpense(expense);
  }, []);

  const handleRequestDelete = useCallback((expense: ExpenseSummary) => {
    setDeletingExpense(expense);
  }, []);

  const closeEditDialog = useCallback(() => setEditingExpense(null), []);
  const closeDeleteDialog = useCallback(() => setDeletingExpense(null), []);
  const closeMarkPaidDialog = useCallback(() => setMarkingPaid(null), []);
  const closeUpiDialog = useCallback(() => setEditingMember(null), []);

  const handleRequestUpiEdit = useCallback(
    (memberId: string) => {
      const member = group?.members.find((candidate) => candidate.id === memberId);
      if (member) {
        setEditingMember(member);
      }
    },
    [group],
  );

  const handleSaveUpi = useCallback(
    async (upiId: string | null) => {
      if (!group || !editingMember) {
        return;
      }
      const state = await api.updateMember(group.id, editingMember.id, {
        upi_id: upiId,
      });
      setEditingMember(null);
      applyGroupState(state);
      showToast(upiId ? "UPI ID saved." : "UPI ID removed.", "success");
    },
    [applyGroupState, editingMember, group, showToast],
  );

  const handleConfirmPayment = useCallback(
    async (input: PaymentConfirmation) => {
      if (!group || !markingPaid) {
        return;
      }
      const groupId = group.id;
      const state = await api.recordPayment(groupId, {
        from_member_id: markingPaid.from_member_id,
        to_member_id: markingPaid.to_member_id,
        amount_paise: input.amountPaise,
        method: input.method,
        upi_ref: input.upiRef,
        note: input.note,
      });
      setMarkingPaid(null);
      applyGroupState(state);
      showToast(
        "Payment marked complete — remaining transfers simplified.",
        "success",
      );
    },
    [applyGroupState, group, markingPaid, showToast],
  );

  const handleUndoPayment = useCallback(
    async (payment: SettlementPayment) => {
      if (!group) {
        return;
      }
      const state = await api.undoPayment(group.id, payment.id);
      applyGroupState(state);
      showToast("Payment undone — balances and settlements restored.", "info");
    },
    [applyGroupState, group, showToast],
  );

  const handleSaveEdit = useCallback(
    async (transcript: string) => {
      if (!group || !editingExpense) {
        return;
      }
      const groupId = group.id;
      const expense = editingExpense;
      const data = await api.updateExpense(groupId, expense.id, {
        transcript,
        expected_version: expense.version,
      });
      setEditingExpense(null);
      setGroup((previous) =>
        previous && previous.id === groupId
          ? {
              ...previous,
              balances: data.balances,
              settlements: data.settlements,
            }
          : previous,
      );
      setLatestResult(data);
      setLatestReplayed(false);
      showToast(`Bill updated — now version ${data.expense.version}.`, "success");
      void refreshGroup(groupId, { silent: true });
    },
    [editingExpense, group, refreshGroup, showToast],
  );

  const handleConfirmDelete = useCallback(async () => {
    if (!group || !deletingExpense) {
      return;
    }
    const groupId = group.id;
    const state = await api.deleteExpense(groupId, deletingExpense.id);
    setDeletingExpense(null);
    setLatestResult(null);
    setLatestReplayed(false);
    applyGroupState(state);
    showToast("Bill deleted. Balances recalculated in paise.", "success");
  }, [applyGroupState, deletingExpense, group, showToast]);

  const handleRetryInitial = useCallback(() => {
    if (activeGroupId) {
      setGroupError(null);
      void refreshGroup(activeGroupId);
    }
  }, [activeGroupId, refreshGroup]);

  if (authChecking) {
    return (
      <div className="flex min-h-dvh flex-col">
        <main className="flex flex-1 items-center justify-center">
          <LoadingScreen label="Checking your session…" />
        </main>
      </div>
    );
  }

  if (!currentUser) {
    return (
      <>
        <AuthScreen
          onAuthenticated={handleAuthenticated}
          invitePending={pendingInviteGroupId !== null}
        />
        <Toast toast={toast} onDismiss={dismissToast} />
      </>
    );
  }

  const showSetupScreen = setupOpen || (!activeGroupId && !group && !loadingGroups);
  const handleCloseAudit = () => setAuditOpen(false);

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
            <ProfileMenu
              user={currentUser}
              linkedMemberName={
                group?.members.find((member) => member.user_id === currentUser.id)?.name ??
                null
              }
              onLogout={() => void handleLogout()}
              loggingOut={loggingOut}
            />
          </div>
        </div>
      </header>

      <main className="flex-1">
        {showSetupScreen ? (
          <GroupSetup
            onCreate={handleCreateGroup}
            onCancel={group || savedGroups.length > 0 ? () => setSetupOpen(false) : undefined}
          />
        ) : (loadingGroup || loadingGroups) && !group ? (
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
                onCopyInvite={() => void handleCopyInvite()}
              />

              <NetAcrossGroups
                summary={netSummary}
                loading={netLoading}
                onRefresh={() => void refreshNetSummary()}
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

                  <ExpenseList
                    expenses={group.expenses}
                    currentUserId={currentUser.id}
                    onEdit={handleRequestEdit}
                    onDelete={handleRequestDelete}
                  />
                </div>

                <aside className="space-y-5 lg:sticky lg:top-24">
                  <BalancesPanel
                    group={group}
                    inviteUrl={buildInviteUrl(group.id, window.location.href)}
                    refreshing={loadingGroup}
                    onRefresh={() => {
                      void refreshGroup(group.id);
                    }}
                    onMarkPaid={setMarkingPaid}
                    onUndoPayment={handleUndoPayment}
                    onEditUpi={handleRequestUpiEdit}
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

      {editingExpense && group ? (
        <EditExpenseDialog
          key={`${editingExpense.id}:${editingExpense.version}`}
          expense={editingExpense}
          onSave={handleSaveEdit}
          onClose={closeEditDialog}
        />
      ) : null}

      {deletingExpense && group ? (
        <DeleteExpenseDialog
          key={deletingExpense.id}
          expense={deletingExpense}
          onConfirm={handleConfirmDelete}
          onClose={closeDeleteDialog}
        />
      ) : null}

      {markingPaid && group ? (
        <MarkPaidDialog
          key={`${markingPaid.from_member_id}:${markingPaid.to_member_id}:${markingPaid.amount_paise}`}
          settlement={markingPaid}
          onConfirm={handleConfirmPayment}
          onClose={closeMarkPaidDialog}
        />
      ) : null}

      {editingMember && group ? (
        <EditUpiDialog
          key={editingMember.id}
          member={editingMember}
          onSave={handleSaveUpi}
          onClose={closeUpiDialog}
        />
      ) : null}

      <Toast toast={toast} onDismiss={dismissToast} />
    </div>
  );
}
