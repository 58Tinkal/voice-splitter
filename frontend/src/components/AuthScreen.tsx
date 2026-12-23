import { useState, type FormEvent } from "react";

import { api, getErrorMessage } from "../api/client";
import type { User } from "../types";
import { AlertIcon, BrandMark, LockIcon, SparklesIcon, UsersIcon } from "./Icons";

type AuthMode = "login" | "signup";

interface AuthScreenProps {
  onAuthenticated: (user: User) => void;
  invitePending?: boolean;
}

export function AuthScreen({ onAuthenticated, invitePending = false }: AuthScreenProps) {
  const [mode, setMode] = useState<AuthMode>("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const isSignup = mode === "signup";

  const switchMode = (nextMode: AuthMode) => {
    setMode(nextMode);
    setError(null);
    setPassword("");
    setConfirmPassword("");
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmedName = name.trim();
    const trimmedEmail = email.trim();
    if (isSignup && !trimmedName) {
      setError("Enter your name so friends can find you when creating a group.");
      return;
    }
    if (isSignup && trimmedName.length > 80) {
      setError("Your name is too long (80 characters max).");
      return;
    }
    if (!trimmedEmail) {
      setError("Enter your email address.");
      return;
    }
    if (!password) {
      setError("Enter your password.");
      return;
    }
    if (isSignup && password.length < 8) {
      setError("Use at least 8 characters for your password.");
      return;
    }
    if (isSignup && password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const user = isSignup
        ? await api.signup({ name: trimmedName, email: trimmedEmail, password })
        : await api.login({ email: trimmedEmail, password });
      onAuthenticated(user);
    } catch (caught) {
      setError(getErrorMessage(caught));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-5xl flex-col justify-center px-4 py-6 sm:px-6 sm:py-10">
      <div className="grid animate-fade-in gap-5 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)] lg:items-stretch">
        <section className="card relative order-2 flex flex-col justify-between overflow-hidden p-6 sm:p-8 lg:order-1">
          <div className="pointer-events-none absolute -right-16 -top-20 h-56 w-56 rounded-full bg-sun/20 blur-2xl" />
          <div className="pointer-events-none absolute -bottom-24 -left-16 h-56 w-56 rounded-full bg-sea-300/20 blur-2xl" />
          <div className="relative">
            <div className="flex items-center gap-2.5">
              <BrandMark className="h-10 w-10" />
              <div>
                <p className="text-base font-bold leading-none tracking-tight text-ink">
                  Voice Splitter
                </p>
                <p className="mt-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-ink/40">
                  Speak the bill · settle in paise
                </p>
              </div>
            </div>
            <h1 className="mt-7 text-3xl font-bold tracking-tight text-ink sm:text-4xl">
              Split bills by voice. Keep every paise honest.
            </h1>
            <p className="mt-3 max-w-lg text-sm leading-relaxed text-ink/60 sm:text-base">
              Sign in to open your groups, add bills in Hinglish or English, and track who
              owes whom. Your account decides which bills you can change.
            </p>
            <ul className="mt-6 space-y-3 text-sm text-ink/70">
              <li className="flex items-start gap-2.5">
                <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-sea-100 text-sea-700">
                  <SparklesIcon className="h-3.5 w-3.5" />
                </span>
                <span>Voice or text capture extracts names and item amounts only.</span>
              </li>
              <li className="flex items-start gap-2.5">
                <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-sea-100 text-sea-700">
                  <LockIcon className="h-3.5 w-3.5" />
                </span>
                <span>
                  Only the person who created a bill can edit, correct, or delete it.
                </span>
              </li>
              <li className="flex items-start gap-2.5">
                <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-sun-soft text-amber-800">
                  <SparklesIcon className="h-3.5 w-3.5" />
                </span>
                <span>
                  All totals, remainders, and settlements are computed by the backend in
                  integer paise.
                </span>
              </li>
            </ul>
          </div>
          <p className="relative mt-8 text-xs leading-relaxed text-ink/40">
            Sessions use a secure HttpOnly cookie. Passwords are stored only as salted
            scrypt hashes.
          </p>
        </section>

        <section className="card order-1 p-6 sm:p-8 lg:order-2">
          <div className="flex items-center gap-2.5 lg:hidden">
            <BrandMark className="h-8 w-8" />
            <span className="text-sm font-bold tracking-tight text-ink">Voice Splitter</span>
          </div>
          <p className="eyebrow mt-5 lg:mt-0">
            {isSignup ? "Create account" : "Welcome back"}
          </p>
          <h2 className="mt-1 text-2xl font-bold tracking-tight text-ink sm:text-3xl">
            {isSignup ? "Start splitting" : "Sign in to continue"}
          </h2>
          <p className="mt-1.5 text-sm leading-relaxed text-ink/55">
            {isSignup
              ? "Create an account so your bills stay tied to you."
              : "Use the email and password you signed up with."}
          </p>

          {invitePending ? (
            <div className="mt-4 flex items-start gap-2.5 rounded-2xl border border-sea-200 bg-sea-50 px-4 py-3 text-sm text-sea-900">
              <UsersIcon className="mt-0.5 h-4 w-4 shrink-0" />
              <span>
                You opened a group invite link. Sign in or create an account and the
                group will open automatically.
              </span>
            </div>
          ) : null}

          <form onSubmit={handleSubmit} className="mt-6 space-y-4" noValidate>
            {isSignup ? (
              <div>
                <label htmlFor="auth-name" className="mb-1.5 block text-sm font-semibold text-ink/80">
                  Your name
                </label>
                <input
                  id="auth-name"
                  type="text"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  placeholder="e.g. Aarav Sharma"
                  autoComplete="name"
                  maxLength={80}
                  disabled={submitting}
                  className="field"
                />
              </div>
            ) : null}

            <div>
              <label htmlFor="auth-email" className="mb-1.5 block text-sm font-semibold text-ink/80">
                Email
              </label>
              <input
                id="auth-email"
                type="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                placeholder="you@example.com"
                autoComplete="email"
                autoCapitalize="none"
                spellCheck={false}
                maxLength={254}
                disabled={submitting}
                className="field"
              />
            </div>

            <div>
              <label
                htmlFor="auth-password"
                className="mb-1.5 block text-sm font-semibold text-ink/80"
              >
                Password
              </label>
              <input
                id="auth-password"
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                placeholder={isSignup ? "At least 8 characters" : "Your password"}
                autoComplete={isSignup ? "new-password" : "current-password"}
                maxLength={128}
                disabled={submitting}
                className="field"
              />
            </div>

            {isSignup ? (
              <div>
                <label
                  htmlFor="auth-confirm-password"
                  className="mb-1.5 block text-sm font-semibold text-ink/80"
                >
                  Confirm password
                </label>
                <input
                  id="auth-confirm-password"
                  type="password"
                  value={confirmPassword}
                  onChange={(event) => setConfirmPassword(event.target.value)}
                  placeholder="Repeat your password"
                  autoComplete="new-password"
                  maxLength={128}
                  disabled={submitting}
                  className="field"
                />
              </div>
            ) : null}

            {error ? (
              <div
                role="alert"
                className="flex items-start gap-2.5 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
              >
                <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
                <span className="min-w-0">{error}</span>
              </div>
            ) : null}

            <button type="submit" disabled={submitting} className="btn-primary w-full py-3.5">
              {submitting ? (
                <>
                  <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
                  {isSignup ? "Creating account…" : "Signing in…"}
                </>
              ) : isSignup ? (
                "Create account"
              ) : (
                "Sign in"
              )}
            </button>
          </form>

          <p className="mt-5 text-center text-sm text-ink/55">
            {isSignup ? "Already have an account?" : "New to Voice Splitter?"}{" "}
            <button
              type="button"
              onClick={() => switchMode(isSignup ? "login" : "signup")}
              disabled={submitting}
              className="font-semibold text-sea-700 underline decoration-sea-300 underline-offset-4 transition hover:text-sea-900 disabled:opacity-50"
            >
              {isSignup ? "Sign in" : "Create one"}
            </button>
          </p>
        </section>
      </div>
    </main>
  );
}
