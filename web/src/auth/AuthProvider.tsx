import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { createApiClient, type ApiClient } from "../api/client";
import { apiFetch } from "../api/transport";
import { isRefusal, type Me } from "../api/types";
import { config } from "../config";
import { createCognitoAuth, type CognitoAuth, type SignInResult } from "./cognito";

export type AuthMode = "demo" | "cognito";

export interface AuthValue {
  mode: AuthMode;
  /** Live mode: whether the build carries the Cognito settings. Always true in demo mode. */
  configured: boolean;
  status: "signed-out" | "signed-in";
  /** Changes every time a session ends: per-session state (the conversation) is keyed on it. */
  epoch: number;
  /** Why the last session ended without the technician pressing Sign out. */
  endedReason: "expired" | null;
  me: Me | null;
  client: ApiClient;
  /** Demo mode only. */
  signInDemo: () => void;
  /** Live mode only: Cognito USER_SRP_AUTH. */
  signIn: (username: string, password: string) => Promise<SignInResult>;
  signOut: () => void;
  getAccessToken: () => Promise<string | null>;
}

const KEY = "modisa.demo.signed-in";
const AuthContext = createContext<AuthValue | null>(null);

function readStored(): boolean {
  try {
    return sessionStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}

function writeStored(value: boolean) {
  try {
    if (value) sessionStorage.setItem(KEY, "1");
    else sessionStorage.removeItem(KEY);
  } catch {
    // storage can be blocked; the sign-in then lasts until reload
  }
}

interface Props {
  children: ReactNode;
  /** Defaults to the build's auth mode; tests pass their own. */
  mode?: AuthMode;
  /** Defaults to a Cognito client for the build's pool; tests pass one built on a mocked library. */
  cognito?: CognitoAuth;
  fetch?: typeof fetch;
}

/**
 * Demo mode: a demo sign-in with no token; the demo engine answers for the demo technician.
 * Live mode: Cognito tokens kept in memory, refreshed before they expire, sent as the Bearer
 * token; a 401 from the API or a failed refresh signs the technician out.
 */
export function AuthProvider({ children, mode = config.auth, cognito, fetch = apiFetch }: Props) {
  const live = mode === "cognito";
  const [cognitoAuth] = useState<CognitoAuth | null>(() => (live ? (cognito ?? createCognitoAuth(config.cognito)) : null));

  const [status, setStatus] = useState<AuthValue["status"]>(() => (!live && readStored() ? "signed-in" : "signed-out"));
  const [endedReason, setEndedReason] = useState<AuthValue["endedReason"]>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [epoch, setEpoch] = useState(0);

  const endSession = useCallback(
    (reason: AuthValue["endedReason"]) => {
      if (live) cognitoAuth?.signOut();
      else writeStored(false);
      setMe(null);
      setEndedReason(reason);
      setStatus("signed-out");
      setEpoch((n) => n + 1);
    },
    [live, cognitoAuth],
  );
  const signOut = useCallback(() => endSession(null), [endSession]);

  const getAccessToken = useCallback(async () => {
    const auth = cognitoAuth;
    if (!live || !auth) return null;
    const signedIn = auth.isSignedIn();
    const token = await auth.getAccessToken();
    if (!token && signedIn) endSession("expired");
    return token;
  }, [live, cognitoAuth, endSession]);

  const client = useMemo(
    () =>
      createApiClient({
        fetch,
        baseUrl: config.apiBaseUrl,
        getAccessToken,
        onUnauthorized: live ? () => endSession("expired") : undefined,
      }),
    [fetch, getAccessToken, live, endSession],
  );

  useEffect(() => {
    if (status !== "signed-in") return;
    let current = true;
    client
      .me()
      .then((r) => {
        if (current && !isRefusal(r)) setMe(r);
      })
      .catch(() => {
        // the shell shows no name until the profile loads; requests that matter report their own errors
      });
    return () => {
      current = false;
    };
  }, [status, client]);

  const signInDemo = useCallback(() => {
    if (live) return;
    writeStored(true);
    setEndedReason(null);
    setStatus("signed-in");
  }, [live]);

  const signIn = useCallback(
    async (username: string, password: string): Promise<SignInResult> => {
      const auth = cognitoAuth;
      if (!live || !auth) return { ok: false, reason: "not_configured" };
      const result = await auth.signIn(username, password);
      if (result.ok) {
        setEndedReason(null);
        setStatus("signed-in");
      }
      return result;
    },
    [live, cognitoAuth],
  );

  const configured = !live || (cognitoAuth?.configured ?? false);
  const value = useMemo(
    () => ({ mode, configured, epoch, status, endedReason, me, client, signInDemo, signIn, signOut, getAccessToken }),
    [mode, configured, epoch, status, endedReason, me, client, signInDemo, signIn, signOut, getAccessToken],
  );
  return <AuthContext value={value}>{children}</AuthContext>;
}

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth needs AuthProvider");
  return ctx;
}
