import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { useAuth } from "../auth/AuthProvider";
import type { SignInFailure } from "../auth/cognito";
import { Mark } from "../components/Mark";

const FAILURE: Record<SignInFailure, string> = {
  wrong_credentials: "That username and password don't match. Check both and try again.",
  new_password_required:
    "This account needs a new password before it can sign in. Ask the Modisa admin to set one; this app does not change passwords.",
  password_reset_required: "This account's password was reset. Ask the Modisa admin for a new one.",
  not_confirmed: "This account is not confirmed yet. Ask the Modisa admin to confirm it.",
  too_many_attempts: "Too many sign-in attempts. Wait a few minutes, then try again.",
  unsupported_challenge: "This account asks for a second sign-in step that Modisa does not support. Ask the Modisa admin.",
  network: "Can't reach the sign-in service. Check your connection and try again.",
  not_configured:
    "This build has no Cognito settings. Set VITE_MODISA_USER_POOL_ID, VITE_MODISA_USER_POOL_CLIENT_ID and VITE_MODISA_REGION, then rebuild.",
  unknown: "Sign-in didn't complete. Try again.",
};

const FIELD =
  "h-11 w-full rounded-control border bg-surface px-3 text-body text-ink aria-[invalid=true]:border-refusal-ink disabled:bg-raised";

function LiveSignIn() {
  const { signIn, endedReason, configured } = useAuth();
  const navigate = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState<SignInFailure | null>(configured ? null : "not_configured");
  const userField = useRef<HTMLInputElement>(null);
  const passwordField = useRef<HTMLInputElement>(null);
  const [attempt, setAttempt] = useState(0);

  // After a failed attempt, once the fields are enabled again, put the cursor where the fix goes.
  useEffect(() => {
    if (attempt === 0 || pending || !failure) return;
    (failure === "wrong_credentials" ? passwordField : userField).current?.focus();
  }, [attempt, pending, failure]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (pending) return;
    if (!username.trim()) {
      userField.current?.focus();
      return;
    }
    if (!password) {
      passwordField.current?.focus();
      return;
    }
    setPending(true);
    setFailure(null);
    const result = await signIn(username.trim(), password);
    setPending(false);
    if (result.ok) {
      setPassword("");
      navigate("/tickets");
      return;
    }
    setPassword("");
    setFailure(result.reason);
    setAttempt((n) => n + 1);
  };

  const credentialsWrong = failure === "wrong_credentials";
  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-4" aria-describedby={failure ? "signin-error" : undefined}>
      {endedReason === "expired" && !failure ? (
        <p role="status" className="rounded-card bg-raised px-3 py-2 text-body text-ink">
          Your session ended. Sign in again to keep working.
        </p>
      ) : null}
      <div className="flex flex-col gap-1.5">
        <label htmlFor="signin-username" className="text-body font-medium text-ink">
          Username
        </label>
        <input
          id="signin-username"
          ref={userField}
          name="username"
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          required
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          aria-invalid={credentialsWrong}
          disabled={pending || !configured}
          className={`${FIELD} border-control`}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <label htmlFor="signin-password" className="text-body font-medium text-ink">
          Password
        </label>
        <input
          id="signin-password"
          ref={passwordField}
          name="password"
          type="password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          aria-invalid={credentialsWrong}
          disabled={pending || !configured}
          className={`${FIELD} border-control`}
        />
      </div>
      {failure ? (
        <p id="signin-error" role="alert" className="rounded-card bg-refusal-bg px-3 py-2 text-body text-refusal-ink">
          {FAILURE[failure]}
        </p>
      ) : null}
      <button
        type="submit"
        disabled={pending || !configured}
        aria-busy={pending}
        className="h-11 w-full rounded-control bg-primary px-4 text-body font-medium text-white disabled:opacity-70"
      >
        {pending ? "Signing in…" : "Sign in"}
      </button>
      <p className="text-meta text-muted">
        Technician accounts only. Modisa works on a synthetic lab fleet: no machine here is a real campus computer.
      </p>
    </form>
  );
}

function DemoSignIn() {
  const { signInDemo } = useAuth();
  const navigate = useNavigate();
  return (
    <div>
      <button
        type="button"
        onClick={() => {
          signInDemo();
          navigate("/tickets");
        }}
        className="h-11 w-full rounded-control bg-primary px-4 text-body font-medium text-white"
      >
        Continue as the demo technician
      </button>
      <p className="mt-2 text-meta text-muted">
        Technician One (synthetic), labs LAB-A and LAB-B. Demo data, not the live agent.
      </p>
    </div>
  );
}

export default function SignIn() {
  const { mode } = useAuth();
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-[400px] flex-col justify-center gap-6 p-4">
      <title>Sign in · Modisa</title>
      <Mark />
      <h1 className="text-h1 font-semibold text-ink">Sign in to Modisa</h1>
      {mode === "cognito" ? <LiveSignIn /> : <DemoSignIn />}
    </main>
  );
}
