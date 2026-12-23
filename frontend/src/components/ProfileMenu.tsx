import { useEffect, useId, useRef, useState } from "react";

import { initials } from "../lib/format";
import type { User } from "../types";
import { LogOutIcon } from "./Icons";

interface ProfileMenuProps {
  user: User;
  linkedMemberName?: string | null;
  onLogout: () => void;
  loggingOut?: boolean;
}

function displayName(user: User): string {
  const name = user.name?.trim();
  if (name) {
    return name;
  }
  return user.email.split("@")[0] ?? user.email;
}

function avatarInitials(user: User): string {
  const name = user.name?.trim();
  if (name) {
    return initials(name);
  }
  const local = (user.email.split("@")[0] ?? "").replace(/[^a-zA-Z0-9]/g, "");
  return (local.slice(0, 2) || "?").toUpperCase();
}

function firstName(user: User): string {
  const name = displayName(user);
  return name.split(/\s+/)[0] ?? name;
}

export function ProfileMenu({
  user,
  linkedMemberName = null,
  onLogout,
  loggingOut = false,
}: ProfileMenuProps) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const menuId = useId();
  const name = displayName(user);

  useEffect(() => {
    if (!open) {
      return;
    }
    const handlePointerDown = (event: MouseEvent | TouchEvent) => {
      const target = event.target as Node | null;
      if (containerRef.current && target && !containerRef.current.contains(target)) {
        setOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("touchstart", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("touchstart", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((previous) => !previous)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={menuId}
        aria-label={`Account menu for ${name}`}
        title={`${name} · ${user.email}`}
        className="inline-flex min-h-[40px] items-center gap-2 rounded-2xl border border-ink/10 bg-white/70 py-1 pl-1 pr-2.5 text-left transition hover:border-sea-500/30 hover:bg-white focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-sea-500/20 sm:pr-3"
      >
        <span className="relative flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-sea-700 text-[11px] font-bold text-white sm:h-9 sm:w-9">
          {avatarInitials(user)}
          <span
            aria-hidden="true"
            className="absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full border-2 border-white bg-emerald-500"
          />
        </span>
        <span className="max-w-[96px] truncate text-sm font-semibold text-ink sm:max-w-[160px]">
          {firstName(user)}
        </span>
      </button>

      {open ? (
        <div
          id={menuId}
          role="menu"
          aria-label="Account"
          className="absolute right-0 top-[calc(100%+0.5rem)] z-40 w-72 animate-fade-in rounded-3xl border border-ink/10 bg-white p-4 shadow-xl"
        >
          <div className="flex items-start gap-3">
            <span className="relative flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-sea-700 text-xs font-bold text-white">
              {avatarInitials(user)}
              <span
                aria-hidden="true"
                className="absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full border-2 border-white bg-emerald-500"
              />
            </span>
            <div className="min-w-0">
              <p className="truncate text-sm font-bold text-ink">{name}</p>
              <p className="mt-0.5 truncate text-xs text-ink/50">{user.email}</p>
            </div>
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-1.5">
            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-bold text-emerald-700">
              <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
              Signed in
            </span>
            {linkedMemberName ? (
              <span className="inline-flex items-center rounded-full bg-sea-50 px-2 py-0.5 text-[11px] font-semibold text-sea-800">
                Member: {linkedMemberName}
              </span>
            ) : null}
          </div>

          <button
            type="button"
            role="menuitem"
            onClick={onLogout}
            disabled={loggingOut}
            className="mt-3 flex w-full items-center gap-2 rounded-2xl border border-ink/10 px-3 py-2 text-sm font-semibold text-ink/70 transition hover:border-rose-200 hover:bg-rose-50 hover:text-rose-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <LogOutIcon className="h-4 w-4" />
            {loggingOut ? "Signing out…" : "Sign out"}
          </button>
        </div>
      ) : null}
    </div>
  );
}
