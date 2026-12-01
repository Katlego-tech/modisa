// The live sign-in with amazon-cognito-identity-js mocked: no network, no real pool.
import { beforeEach, describe, expect, it, vi } from "vitest";

type Callbacks = {
  onSuccess: (session: FakeSession) => void;
  onFailure: (error: unknown) => void;
  newPasswordRequired: () => void;
  mfaRequired: () => void;
};

interface FakeSession {
  getAccessToken: () => { getJwtToken: () => string; getExpiration: () => number };
  getRefreshToken: () => { token: string };
}

function session(jwt: string, exp: number): FakeSession {
  return {
    getAccessToken: () => ({ getJwtToken: () => jwt, getExpiration: () => exp }),
    getRefreshToken: () => ({ token: `refresh-${jwt}` }),
  };
}

const lib = vi.hoisted(() => ({
  authenticate: null as null | ((cb: Callbacks, username: string, password: string) => void),
  refresh: null as null | ((cb: (e: unknown, s: unknown) => void) => void),
  pools: [] as Array<Record<string, unknown>>,
  users: [] as Array<{ flow?: string; storage: unknown; signedOut: boolean }>,
}));

vi.mock("amazon-cognito-identity-js", () => {
  class CognitoUserPool {
    constructor(data: Record<string, unknown>) {
      lib.pools.push(data);
    }
  }
  class AuthenticationDetails {
    readonly username: string;
    readonly password: string;
    constructor(data: { Username: string; Password: string }) {
      this.username = data.Username;
      this.password = data.Password;
    }
  }
  class CognitoUser {
    readonly record: { flow?: string; storage: unknown; signedOut: boolean };
    constructor(data: { Storage: unknown }) {
      this.record = { storage: data.Storage, signedOut: false };
      lib.users.push(this.record);
    }
    setAuthenticationFlowType(flow: string) {
      this.record.flow = flow;
    }
    authenticateUser(details: AuthenticationDetails, cb: Callbacks) {
      lib.authenticate!(cb, details.username, details.password);
    }
    refreshSession(_token: unknown, cb: (e: unknown, s: unknown) => void) {
      lib.refresh!(cb);
    }
    signOut() {
      this.record.signedOut = true;
    }
  }
  return { CognitoUserPool, CognitoUser, AuthenticationDetails };
});

import { createCognitoAuth, isConfigured, REFRESH_MARGIN_S } from "../../src/auth/cognito";

const CFG = { userPoolId: "eu-north-1_Example", clientId: "exampleclientid", region: "eu-north-1" };
const NOW_S = 1_800_000_000;

function okWith(jwt: string, exp = NOW_S + 900) {
  lib.authenticate = (cb, username, password) =>
    username === "tech-1" && password === "right" ? cb.onSuccess(session(jwt, exp)) : cb.onFailure({ code: "NotAuthorizedException", message: "Incorrect username or password." });
}

beforeEach(() => {
  lib.authenticate = null;
  lib.refresh = null;
  lib.pools.length = 0;
  lib.users.length = 0;
  localStorage.clear();
});

describe("cognito", () => {
  it("cognito: signs in with USER_SRP_AUTH and returns the access token, keeping nothing in localStorage", async () => {
    okWith("access-1");
    const auth = createCognitoAuth(CFG, () => NOW_S * 1000);
    expect(await auth.signIn("tech-1", "right")).toEqual({ ok: true, username: "tech-1" });
    expect(lib.users[0]!.flow).toBe("USER_SRP_AUTH");
    expect(lib.pools[0]!.Storage).toBeDefined();
    expect(lib.pools[0]!.Storage).not.toBe(window.localStorage);
    expect(lib.users[0]!.storage).not.toBe(window.localStorage);
    expect(auth.isSignedIn()).toBe(true);
    expect(await auth.getAccessToken()).toBe("access-1");
    expect(localStorage.length).toBe(0);
  });

  it("cognito: a wrong password is reported as wrong credentials and leaves the user signed out", async () => {
    okWith("access-1");
    const auth = createCognitoAuth(CFG, () => NOW_S * 1000);
    expect(await auth.signIn("tech-1", "wrong")).toEqual({ ok: false, reason: "wrong_credentials" });
    expect(auth.isSignedIn()).toBe(false);
    expect(await auth.getAccessToken()).toBeNull();
  });

  it("cognito: an unknown user, a lockout and a required password change each get their own reason", async () => {
    const auth = createCognitoAuth(CFG, () => NOW_S * 1000);
    lib.authenticate = (cb) => cb.onFailure({ code: "UserNotFoundException" });
    expect(await auth.signIn("tech-9", "x")).toEqual({ ok: false, reason: "wrong_credentials" });
    lib.authenticate = (cb) => cb.onFailure({ code: "NotAuthorizedException", message: "Password attempts exceeded" });
    expect(await auth.signIn("tech-1", "x")).toEqual({ ok: false, reason: "too_many_attempts" });
    lib.authenticate = (cb) => cb.newPasswordRequired();
    expect(await auth.signIn("tech-2", "temporary")).toEqual({ ok: false, reason: "new_password_required" });
    lib.authenticate = (cb) => cb.mfaRequired();
    expect(await auth.signIn("tech-2", "x")).toEqual({ ok: false, reason: "unsupported_challenge" });
    expect(auth.isSignedIn()).toBe(false);
  });

  it("cognito: refreshes the access token once when it is about to expire", async () => {
    let now = NOW_S * 1000;
    okWith("access-1", NOW_S + 900);
    const auth = createCognitoAuth(CFG, () => now);
    await auth.signIn("tech-1", "right");
    const refresh = vi.fn((cb: (e: unknown, s: unknown) => void) => cb(null, session("access-2", NOW_S + 1800)));
    lib.refresh = refresh;

    now = (NOW_S + 900 - REFRESH_MARGIN_S - 5) * 1000; // still outside the margin
    expect(await auth.getAccessToken()).toBe("access-1");
    expect(refresh).not.toHaveBeenCalled();

    now = (NOW_S + 900 - REFRESH_MARGIN_S + 1) * 1000; // inside the margin: refresh before expiry
    const [a, b] = await Promise.all([auth.getAccessToken(), auth.getAccessToken()]);
    expect([a, b]).toEqual(["access-2", "access-2"]);
    expect(refresh).toHaveBeenCalledTimes(1);
  });

  it("cognito: a failed refresh signs out and returns no token", async () => {
    let now = NOW_S * 1000;
    okWith("access-1", NOW_S + 900);
    const auth = createCognitoAuth(CFG, () => now);
    await auth.signIn("tech-1", "right");
    lib.refresh = (cb) => cb({ code: "NotAuthorizedException", message: "Refresh Token has expired" }, null);
    now = (NOW_S + 3600) * 1000;
    expect(await auth.getAccessToken()).toBeNull();
    expect(auth.isSignedIn()).toBe(false);
    expect(lib.users[0]!.signedOut).toBe(true);
  });

  it("cognito: sign-out drops the session", async () => {
    okWith("access-1");
    const auth = createCognitoAuth(CFG, () => NOW_S * 1000);
    await auth.signIn("tech-1", "right");
    auth.signOut();
    expect(auth.isSignedIn()).toBe(false);
    expect(await auth.getAccessToken()).toBeNull();
  });

  it("cognito: a build without pool settings refuses to sign in and never builds a pool", async () => {
    expect(isConfigured({ userPoolId: "", clientId: "", region: "" })).toBe(false);
    expect(isConfigured({ ...CFG, region: "us-east-1" })).toBe(false);
    const auth = createCognitoAuth({ userPoolId: "", clientId: "", region: "" });
    expect(auth.configured).toBe(false);
    expect(await auth.signIn("tech-1", "right")).toEqual({ ok: false, reason: "not_configured" });
    expect(lib.pools).toHaveLength(0);
  });
});
