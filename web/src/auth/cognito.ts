// Cognito sign-in for live mode: USER_SRP_AUTH against the modisa-identity user pool, with no
// hosted UI and no client secret. SRP itself is done by amazon-cognito-identity-js.
//
// Tokens live only in this module's memory: the library's default storage is localStorage, so
// the pool and user are given an in-memory store instead. A reload means signing in again.
// Nothing here logs, stores or returns the password.
import "./globalShim";
import {
  AuthenticationDetails,
  CognitoUser,
  CognitoUserPool,
  type CognitoUserSession,
  type ICognitoStorage,
} from "amazon-cognito-identity-js";
import type { CognitoConfig } from "../config";

export type SignInFailure =
  | "wrong_credentials"
  | "new_password_required"
  | "password_reset_required"
  | "not_confirmed"
  | "too_many_attempts"
  | "unsupported_challenge"
  | "network"
  | "not_configured"
  | "unknown";

export type SignInResult = { ok: true; username: string } | { ok: false; reason: SignInFailure };

export interface CognitoAuth {
  signIn: (username: string, password: string) => Promise<SignInResult>;
  /** The current access token, refreshed first when it expires within the margin; null when signed out. */
  getAccessToken: () => Promise<string | null>;
  signOut: () => void;
  isSignedIn: () => boolean;
  /** False when the build lacks the pool id, client id or region. */
  configured: boolean;
}

/** Refresh this long before the access token's own expiry. */
export const REFRESH_MARGIN_S = 60;

class MemoryStorage implements ICognitoStorage {
  private readonly data = new Map<string, string>();
  setItem(key: string, value: string) {
    this.data.set(key, value);
  }
  getItem(key: string) {
    return this.data.get(key) ?? null;
  }
  removeItem(key: string) {
    this.data.delete(key);
  }
  clear() {
    this.data.clear();
  }
}

export function isConfigured(cfg: CognitoConfig): boolean {
  return cfg.userPoolId !== "" && cfg.clientId !== "" && cfg.region !== "" && cfg.userPoolId.startsWith(`${cfg.region}_`);
}

function failureFrom(error: unknown): SignInFailure {
  const e = (error ?? {}) as { code?: string; name?: string; message?: string };
  const code = e.code ?? e.name ?? "";
  if (code === "NotAuthorizedException") {
    return /attempts exceeded/i.test(e.message ?? "") ? "too_many_attempts" : "wrong_credentials";
  }
  if (code === "UserNotFoundException") return "wrong_credentials";
  if (code === "PasswordResetRequiredException") return "password_reset_required";
  if (code === "UserNotConfirmedException") return "not_confirmed";
  if (code === "TooManyRequestsException" || code === "LimitExceededException") return "too_many_attempts";
  if (code === "NetworkError" || error instanceof TypeError) return "network";
  return "unknown";
}

export function createCognitoAuth(cfg: CognitoConfig, now: () => number = Date.now): CognitoAuth {
  const storage = new MemoryStorage();
  const pool = isConfigured(cfg) ? new CognitoUserPool({ UserPoolId: cfg.userPoolId, ClientId: cfg.clientId, Storage: storage }) : null;
  let user: CognitoUser | null = null;
  let session: CognitoUserSession | null = null;
  let refreshing: Promise<CognitoUserSession | null> | null = null;

  const clear = () => {
    try {
      user?.signOut();
    } catch {
      // signing out locally only clears the in-memory store
    }
    storage.clear();
    user = null;
    session = null;
    refreshing = null;
  };

  const refresh = (current: CognitoUserSession, who: CognitoUser) =>
    new Promise<CognitoUserSession | null>((resolve) => {
      who.refreshSession(current.getRefreshToken(), (error: unknown, next: CognitoUserSession | null) => {
        resolve(error || !next ? null : next);
      });
    });

  return {
    signIn(username, password) {
      if (!pool) return Promise.resolve({ ok: false, reason: "not_configured" });
      clear();
      const who = new CognitoUser({ Username: username, Pool: pool, Storage: storage });
      who.setAuthenticationFlowType("USER_SRP_AUTH");
      const details = new AuthenticationDetails({ Username: username, Password: password });
      return new Promise<SignInResult>((resolve) => {
        const refuse = (reason: SignInFailure) => {
          storage.clear();
          resolve({ ok: false, reason });
        };
        who.authenticateUser(details, {
          onSuccess(next) {
            user = who;
            session = next;
            resolve({ ok: true, username });
          },
          onFailure(error) {
            refuse(failureFrom(error));
          },
          newPasswordRequired() {
            refuse("new_password_required");
          },
          mfaRequired() {
            refuse("unsupported_challenge");
          },
          totpRequired() {
            refuse("unsupported_challenge");
          },
          customChallenge() {
            refuse("unsupported_challenge");
          },
          mfaSetup() {
            refuse("unsupported_challenge");
          },
          selectMFAType() {
            refuse("unsupported_challenge");
          },
        });
      });
    },

    async getAccessToken() {
      if (!session || !user) return null;
      const expiresAt = session.getAccessToken().getExpiration();
      if (expiresAt - REFRESH_MARGIN_S > now() / 1000) return session.getAccessToken().getJwtToken();
      const current = session;
      const who = user;
      refreshing ??= refresh(current, who);
      const next = await refreshing;
      refreshing = null;
      if (session !== current) return session ? session.getAccessToken().getJwtToken() : null;
      if (!next) {
        clear();
        return null;
      }
      session = next;
      return next.getAccessToken().getJwtToken();
    },

    signOut: clear,
    isSignedIn: () => session !== null,
    configured: pool !== null,
  };
}
