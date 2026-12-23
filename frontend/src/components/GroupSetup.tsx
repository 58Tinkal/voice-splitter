import { useRef, useState, type FormEvent } from "react";

import { getErrorMessage } from "../api/client";
import type { GroupCreatePayload } from "../types";
import { AlertIcon, BrandMark, PlusIcon, SparklesIcon, TrashIcon, UsersIcon } from "./Icons";

interface MemberDraft {
  id: number;
  name: string;
  upiId: string;
}

interface GroupSetupProps {
  onCreate: (payload: GroupCreatePayload) => Promise<void>;
  onCancel?: () => void;
}

const UPI_ID_PATTERN = /^[A-Za-z0-9._-]+@[A-Za-z0-9.-]+$/;
const MAX_MEMBERS = 50;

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
    return { id, name: "", upiId: "" };
  };

  const [groupName, setGroupName] = useState("");
  const [members, setMembers] = useState<MemberDraft[]>(() => [makeDraft(), makeDraft()]);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const updateMember = (id: number, field: "name" | "upiId", value: string) => {
    setMembers((current) =>
      current.map((member) => (member.id === id ? { ...member, [field]: value } : member)),
    );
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
      })),
    };

    setSubmitting(true);
    setError(null);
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
                Name your group and add the people sharing bills. Add a UPI ID to turn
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
                      <div>
                        <label htmlFor={`member-name-${member.id}`} className="sr-only">
                          Member {index + 1} name
                        </label>
                        <input
                          id={`member-name-${member.id}`}
                          type="text"
                          value={member.name}
                          onChange={(event) => updateMember(member.id, "name", event.target.value)}
                          placeholder="Name"
                          autoComplete="off"
                          maxLength={80}
                          disabled={submitting}
                          className="field py-2.5"
                        />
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
