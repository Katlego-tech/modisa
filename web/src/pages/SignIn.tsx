import { useRef } from "react";
import { useNavigate } from "react-router";
import { useAuth } from "../auth/AuthProvider";
import { Mark } from "../components/Mark";

export default function SignIn() {
  const { signInDemo } = useAuth();
  const navigate = useNavigate();
  const note = useRef<HTMLParagraphElement>(null);

  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-[400px] flex-col justify-center gap-6 p-4">
      <title>Sign in · Modisa</title>
      <Mark />
      <h1 className="text-h1 font-semibold text-ink">Sign in to Modisa</h1>
      <div>
        <button
          type="button"
          aria-disabled="true"
          aria-describedby="campus-note"
          onClick={() => note.current?.focus()}
          className="h-11 w-full rounded-control border border-control bg-surface px-4 text-body font-medium text-muted"
        >
          Campus sign-in
        </button>
        <p id="campus-note" ref={note} tabIndex={-1} className="mt-2 text-meta text-muted outline-none">
          Not available in this build: the Cognito sign-in is not connected yet.
        </p>
      </div>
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
    </main>
  );
}
