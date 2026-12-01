import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { createApiClient, type ApiClient } from "../api/client";
import { apiFetch } from "../api/transport";
import { isRefusal, type Me } from "../api/types";
import { config } from "../config";

export interface AuthValue {
  status: "signed-out" | "signed-in";
  me: Me | null;
  client: ApiClient;
  signInDemo: () => void;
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

/** Demo sign-in only. There is no token: the demo engine answers for the demo technician. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthValue["status"]>(() => (readStored() ? "signed-in" : "signed-out"));
  const [me, setMe] = useState<Me | null>(null);
  const getAccessToken = useCallback(async () => null, []);
  const client = useMemo(
    () => createApiClient({ fetch: apiFetch, baseUrl: config.apiBaseUrl, getAccessToken }),
    [getAccessToken],
  );

  const signOut = useCallback(() => {
    writeStored(false);
    setMe(null);
    setStatus("signed-out");
  }, []);

  useEffect(() => {
    if (status !== "signed-in") return;
    let live = true;
    client
      .me()
      .then((r) => {
        if (live && !isRefusal(r)) setMe(r);
      })
      .catch(() => {
        // the shell shows no name until the profile loads; requests that matter report their own errors
      });
    return () => {
      live = false;
    };
  }, [status, client]);

  const signInDemo = useCallback(() => {
    writeStored(true);
    setStatus("signed-in");
  }, []);

  const value = useMemo(
    () => ({ status, me, client, signInDemo, signOut, getAccessToken }),
    [status, me, client, signInDemo, signOut, getAccessToken],
  );
  return <AuthContext value={value}>{children}</AuthContext>;
}

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth needs AuthProvider");
  return ctx;
}
