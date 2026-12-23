import { useEffect, useRef, useState, type FormEvent } from "react";

import { api, getErrorMessage } from "../api/client";
import type { GroupCreatePayload, MemberSuggestion } from "../types";
import {
  AlertIcon,
  BrandMark,
  CheckIcon,
  PlusIcon,
  SparklesIcon,
  TrashIcon,
  UsersIcon,
} from "./Icons";

interface MemberDraft {
  id: number;
  name: string;
  upiId: string;
  userId: string | null;
  emailHint: string | null;
}

interface GroupSetupProps {
  onCreate: (payload: GroupCreatePayload) => Promise<void>;
  onCancel?: () => void;
}

const UPI_ID_PATTERN = /^[A-Za-z0-9._-]+@[A-Za-z0-9.-]+$/;
const MAX_MEMBERS = 50;
const SUGGESTION_DEBOUNCE_MS = 200;

function validateDraft(groupName: string, members: MemberDraft[]): string | null {
  if (!groupName.trim()) {
    return "Give your group a name.";
  }
  if (groupName.trim().length > 120) {
    return "Group name is too long (120 characters max).";
  }
  if (members.length === 0) {
    return "Add at least one member.";
  }
  const seen = new Set<string>();
  const seenUserIds = new Set<string>();
  for (const [index, member] of members.entries()) {
    const name = member.name.trim();
    if (!name) {
      return `Add a name for member ${index + 1}.`;
    }
    if (name.length > 80) {
      return `Member ${index + 1}'s name is too long (80 characters max).`;
    }
    const key = name.toLowerCase();
    if (seen.has(key)) {
      return `Member names must be unique — "${name}" appears twice.`;
    }
    seen.add(key);
    if (member.userId) {
      if (seenUserIds.has(member.userId)) {
        return `Each registered user can only be added once — "${name}" is already in the group.`;
      }
      seenUserIds.add(member.userId);
    }
    const upi = member.upiId.trim();
    if (upi && !UPI_ID_PATTERN.test(upi)) {
      return `UPI ID for ${name} should look like name@bank.`;
    }
  }
  return null;
}

export function GroupSetup({ onCreate, onCancel }: GroupSetupProps) {
  const nextDraftId = useRef(1);
  const makeDraft = (): MemberDraft => {
    const id = nextDraftId.current;
    nextDraftId.current += 1;
    return { id, name: "", upiId: "", userId: null, emailHint: null };
  };

  const [groupName, setGroupName] = useState("");
  const [members, setMembers] = useState<MemberDraft[]>(() => [makeDraft(), makeDraft()]);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [activeSuggestionId, setActiveSuggestionId] = useState<number | null>(null);
  const [suggestionQuery, setSuggestionQuery] = useState("");
  const [suggestions, setSuggestions] = useState<MemberSuggestion[]>([]);
  const [loadingSuggestions, setLoadingSuggestions] = useState(false);
  const suggestionRequestRef = useRef(0);

  const closeSuggestions = () => {
    suggestionRequestRef.current += 1;
    setActiveSuggestionId(null);
    setSuggestionQuery("");
    setSuggestions([]);
    setLoadingSuggestions(false);
  };

  useEffect(() => {
    if (activeSuggestionId === null) {
      suggestionRequestRef.current += 1;
      return;
    }
    const query = suggestionQuery.trim();
    if (!query) {
      suggestionRequestRef.current += 1;
      setSuggestions([]);
      setLoadingSuggestions(false);
      return;
    }

    const requestId = ++suggestionRequestRef.current;
    setLoadingSuggestions(true);
    const timer = window.setTimeout(() => {
      api
        .searchMemberSuggestions(query)
        .then((results) => {
          if (requestId !== suggestionRequestRef.current) {
            return;
          }
          setSuggestions(results);
        })
        .catch(() => {
          if (requestId !== suggestionRequestRef.current) {
            return;
          }
          setSuggestions([]);
        })
        .finally(() => {
          if (requestId === suggestionRequestRef.current) {
            setLoadingSuggestions(false);
          }
        });
    }, SUGGESTION_DEBOUNCE_MS);

    return () => {
      window.clearTimeout(timer);
    };
  }, [activeSuggestionId, suggestionQuery]);

  useEffect(() => {
    if (
      activeSuggestionId !== null &&
      !members.some((member) => member.id === activeSuggestionId)
    ) {
      closeSuggestions();
    }
  }, [activeSuggestionId, members]);

  const updateMember = (id: number, field: "upiId", value: string) => {
    setMembers((current) =>
      current.map((member) => (member.id === id ? { ...member, [field]: value } : member)),
    );
  };

  const updateMemberName = (id: number, value: string) => {
    setMembers((current) =>
      current.map((member) =>
        member.id === id
          ? { ...member, name: value, userId: null, emailHint: null }
          : member,
      ),
    );
    setActiveSuggestionId(id);
    setSuggestionQuery(value);
  };

  const selectSuggestion = (memberId: number, suggestion: MemberSuggestion) => {
    setMembers((current) =>
      current.map((member) =>
        member.id === memberId
          ? {
              ...member,
              name: suggestion.name,
              upiId: member.upiId.trim() || suggestion.upi_id || "",
              userId: suggestion.user_id,
              emailHint: suggestion.email_hint,
            }
          : member,
      ),
    );
    setError(null);
    closeSuggestions();
  };

  const addMember = () => {
    if (members.length >= MAX_MEMBERS) {
      setError(`Groups can have up to ${MAX_MEMBERS} members.`);
      return;
    }
    setError(null);
    setMembers((current) => [...current, makeDraft()]);
  };

  const removeMember = (id: number) => {
    if (id === activeSuggestionId) {
      closeSuggestions();
    }
    setMembers((current) => (current.length > 1 ? current.filter((member) => member.id !== id) : current));
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const validationError = validateDraft(groupName, members);
    if (validationError) {
      setError(validationError);
      return;
    }

    const payload: GroupCreatePayload = {
      name: groupName.trim(),
      members: members.map((member) => ({
        name: member.name.trim(),
        upi_id: member.upiId.trim() || null,
        user_id: member.userId,
      })),
    };

    setSubmitting(true);
    setError(null);
    closeSuggestions();
    try {
      await onCreate(payload);
    } catch (caught) {
      setError(getErrorMessage(caught));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="mx-auto w-full max-w-3xl px-4 py-6 sm:px-6 sm:py-10">
      <div className="animate-fade-in space-y-5">
        <section className="card overflow-hidden p-6 sm:p-8">
          <div className="flex items-start justify-between gap-4">
            <div>
              <div className="flex items-center gap-2.5">
                <BrandMark className="h-8 w-8" />
                <span className="eyebrow">New group</span>
              </div>
              <h1 className="mt-4 text-3xl font-bold tracking-tight text-ink sm:text-4xl">
                Who&apos;s splitting?
              </h1>
              <p className="mt-2 max-w-lg text-sm leading-relaxed text-ink/60 sm:text-base">
                Name your group and add the people sharing bills. Type a name to pick a
                registered user — they join the group automatically. Add a UPI ID to turn
                every settlement into a one-tap payment link.
              </p>
            </div>
            {onCancel ? (
              <button type="button" onClick={onCancel} className="btn-ghost shrink-0">
                Cancel
              </button>
            ) : null}
          </div>

          <form onSubmit={handleSubmit} className="mt-7 space-y-6" noValidate>
            <div>
              <label htmlFor="group-name" className="mb-2 block text-sm font-semibold text-ink/80">
                Group name
              </label>
              <input
                id="group-name"
                type="text"
                value={groupName}
                onChange={(event) => setGroupName(event.target.value)}
                placeholder="e.g. Goa Trip"
                autoComplete="off"
                maxLength={120}
                disabled={submitting}
                className="field"
              />
            </div>

            <div>
              <div className="mb-3 flex items-center justify-between gap-3">
                <div>
                  <p className="text-sm font-semibold text-ink/80">Members</p>
                  <p className="mt-0.5 text-xs text-ink/50">
                    UPI IDs are optional and only used to build payment links.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={addMember}
                  disabled={submitting || members.length >= MAX_MEMBERS}
                  className="btn-secondary px-3 py-2 text-xs"
                >
                  <PlusIcon className="h-4 w-4" />
                  Add member
                </button>
              </div>

              <div className="space-y-3">
                {members.map((member, index) => (
                  <div
                    key={member.id}
                    className="rounded-2xl border border-ink/10 bg-white/65 p-3 transition focus-within:border-sea-500/40 focus-within:bg-white"
                  >
                    <div className="flex items-center gap-2.5">
                      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-sea-100 text-xs font-bold text-sea-700">
                        {index + 1}
                      </span>
                      <span className="text-xs font-bold uppercase tracking-wide text-ink/50">
                        Member {index + 1}
                      </span>
                      <button
                        type="button"
                        onClick={() => removeMember(member.id)}
                        disabled={members.length <= 1 || submitting}
                        className="ml-auto rounded-full p-1.5 text-ink/35 transition hover:bg-rose-50 hover:text-rose-600 disabled:cursor-not-allowed disabled:opacity-30"
                        aria-label={`Remove member ${index + 1}`}
                      >
                        <TrashIcon className="h-4 w-4" />
                      </button>
                    </div>
                    <div className="mt-3 grid gap-2.5 sm:grid-cols-2">
                      <div className="relative">
                        <label htmlFor={`member-name-${member.id}`} className="sr-only">
                          Member {index + 1} name
                        </label>
                        <input
                          id={`member-name-${member.id}`}
                          type="text"
                          value={member.name}
                          onChange={(event) => updateMemberName(member.id, event.target.value)}
                          onFocus={() => {
                            if (member.name.trim() && !member.userId) {
                              setActiveSuggestionId(member.id);
                              setSuggestionQuery(member.name);
                            }
                          }}
                          onBlur={closeSuggestions}
                          onKeyDown={(event) => {
                            if (event.key === "Escape") {
                              closeSuggestions();
                            }
                          }}
                          placeholder="Name"
                          autoComplete="off"
                          maxLength={80}
                          disabled={submitting}
                          aria-autocomplete="list"
                          aria-expanded={
                            activeSuggestionId === member.id && Boolean(suggestionQuery.trim())
                          }
                          className="field py-2.5"
                        />
                        {member.userId ? (
                          <p className="mt-1.5 flex items-center gap-1.5 text-[11px] font-medium text-sea-700">
                            <CheckIcon className="h-3.5 w-3.5 shrink-0" />
                            <span className="truncate">
                              Registered user
                              {member.emailHint ? ` · ${member.emailHint}` : ""} — added
                              automatically
                            </span>
                          </p>
                        ) : null}
                        {activeSuggestionId === member.id && suggestionQuery.trim() ? (
                          <div className="absolute left-0 right-0 z-20 mt-1.5 overflow-hidden rounded-2xl border border-ink/10 bg-white shadow-xl">
                            {loadingSuggestions ? (
                              <p className="px-3.5 py-2.5 text-xs text-ink/50">
                                Searching registered users…
                              </p>
                            ) : suggestions.length > 0 ? (
                              <ul className="max-h-56 overflow-y-auto py-1" role="listbox">
                                {suggestions.map((suggestion) => (
                                  <li key={suggestion.key}>
                                    <button
                                      type="button"
                                      role="option"
                                      aria-selected={false}
                                      onMouseDown={(event) => event.preventDefault()}
                                      onClick={() => selectSuggestion(member.id, suggestion)}
                                      className="flex w-full items-center justify-between gap-3 px-3.5 py-2 text-left transition hover:bg-sea-50"
                                    >
                                      <span className="min-w-0">
                                        <span className="block truncate text-sm font-semibold text-ink">
                                          {suggestion.name}
                                        </span>
                                        <span className="block truncate text-[11px] text-ink/50">
                                          {suggestion.kind === "user"
                                            ? `Registered user${suggestion.email_hint ? ` · ${suggestion.email_hint}` : ""}`
                                            : `Saved contact${suggestion.upi_id ? ` · ${suggestion.upi_id}` : ""}`}
                                        </span>
                                      </span>
                                      <span className="shrink-0 text-[11px] font-bold uppercase tracking-wide text-sea-700">
                                        {suggestion.kind === "user" ? "Add & share" : "Use"}
                                      </span>
                                    </button>
                                  </li>
                                ))}
                              </ul>
                            ) : (
                              <p className="px-3.5 py-2.5 text-xs leading-relaxed text-ink/50">
                                No matching registered user — this name will be added as a new
                                member.
                              </p>
                            )}
                          </div>
                        ) : null}
                      </div>
                      <div>
                        <label htmlFor={`member-upi-${member.id}`} className="sr-only">
                          Member {index + 1} UPI ID (optional)
                        </label>
                        <input
                          id={`member-upi-${member.id}`}
                          type="text"
                          value={member.upiId}
                          onChange={(event) => updateMember(member.id, "upiId", event.target.value)}
                          placeholder="UPI ID, e.g. name@upi (optional)"
                          autoComplete="off"
                          autoCapitalize="none"
                          spellCheck={false}
                          maxLength={120}
                          disabled={submitting}
                          className="field py-2.5"
                        />
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {error ? (
              <div
                role="alert"
                className="flex items-start gap-2.5 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
              >
                <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
            ) : null}

            <button type="submit" disabled={submitting} className="btn-primary w-full py-3.5">
              {submitting ? (
                <>
                  <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
                  Creating group…
                </>
              ) : (
                <>
                  <UsersIcon className="h-4 w-4" />
                  Create group &amp; start splitting
                </>
              )}
            </button>
          </form>
        </section>

        <section className="card flex items-start gap-3 p-4 sm:p-5">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-2xl bg-sun-soft text-amber-800">
            <SparklesIcon className="h-5 w-5" />
          </span>
          <div className="min-w-0">
            <p className="text-sm font-semibold text-ink">Speak naturally — Hinglish works</p>
            <p className="mt-1 text-sm leading-relaxed text-ink/60">
              Try: “Rahul ne 1200 rupees diye. Paneer tikka 400, biryani 500, beer 300.
              Aman ko beer se exclude karo. Rahul, Priya, Aman share karenge.”
            </p>
            <p className="mt-2 text-xs leading-relaxed text-ink/45">
              Voice and text are only used to extract names and item amounts. All totals,
              remainders and settlements are calculated deterministically in integer paise
              by the backend.
            </p>
          </div>
        </section>
      </div>
    </div>
  );
}
