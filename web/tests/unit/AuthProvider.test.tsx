// Live auth in the app: the sign-in form, the Bearer token on API calls, and sign-out on a 401.
// The Cognito client is a fake with the same interface; no network.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { AuthProvider, useAuth } from "../../src/auth/AuthProvider";
import type { CognitoAuth, SignInResult } from "../../src/auth/cognito";
import SignIn from "../../src/pages/SignIn";

function fakeCognito(password = "right"): CognitoAuth & { tokens: string[] } {
  let signedIn = false;
  const tokens = ["access-1"];
  return {
    tokens,
    configured: true,
    signIn: vi.fn(async (_u: string, p: string): Promise<SignInResult> => {
      if (p === "change-me") return { ok: false, reason: "new_password_required" };
      signedIn = p === password;
      return signedIn ? { ok: true, username: _u } : { ok: false, reason: "wrong_credentials" };
    }),
    getAccessToken: vi.fn(async () => (signedIn ? tokens[tokens.length - 1]! : null)),
    signOut: vi.fn(() => {
      signedIn = false;
    }),
    isSignedIn: () => signedIn,
  };
}

function Home() {
  const { client, me, status } = useAuth();
  return (
    <div>
      <p>Status: {status}</p>
      <p>Name: {me?.display_name ?? "none"}</p>
      <button type="button" onClick={() => void client.tickets().catch(() => undefined)}>
        Load tickets
      </button>
    </div>
  );
}

function Gate() {
  const { status } = useAuth();
  return status === "signed-in" ? <Home /> : <SignIn />;
}

function renderApp(cognito: CognitoAuth, fetch: typeof window.fetch) {
  return render(
    <MemoryRouter initialEntries={["/signin"]}>
      <AuthProvider mode="cognito" cognito={cognito} fetch={fetch}>
        <Routes>
          <Route path="*" element={<Gate />} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

describe("live auth", () => {
  it("live auth: the form signs in and API calls carry the access token as Bearer", async () => {
    const cognito = fakeCognito();
    const fetch = vi.fn<typeof window.fetch>(async () => json({ technician_id: "tech-1", display_name: "Technician One", labs: ["LAB-A"] }));
    renderApp(cognito, fetch);

    expect(screen.queryByRole("button", { name: "Continue as the demo technician" })).toBeNull();
    await userEvent.type(screen.getByLabelText("Username"), "tech-1");
    await userEvent.type(screen.getByLabelText("Password"), "right");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("Name: Technician One")).toBeInTheDocument();
    const [url, init] = fetch.mock.calls[0]!;
    expect(String(url)).toMatch(/\/api\/me$/);
    expect(new Headers(init!.headers).get("authorization")).toBe("Bearer access-1");
  });

  it("live auth: a wrong password shows a plain message, clears the password and stays signed out", async () => {
    const cognito = fakeCognito();
    const log = vi.spyOn(console, "log");
    renderApp(cognito, vi.fn());
    await userEvent.type(screen.getByLabelText("Username"), "tech-1");
    await userEvent.type(screen.getByLabelText("Password"), "nope");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("That username and password don't match");
    expect(screen.getByLabelText("Password")).toHaveValue("");
    expect(screen.getByLabelText("Password")).toHaveAttribute("aria-invalid", "true");
    expect(log).not.toHaveBeenCalled();
  });

  it("live auth: a required password change says so instead of failing silently", async () => {
    renderApp(fakeCognito(), vi.fn());
    await userEvent.type(screen.getByLabelText("Username"), "tech-2");
    await userEvent.type(screen.getByLabelText("Password"), "change-me");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("needs a new password");
  });

  it("live auth: a 401 from the API signs out and the sign-in screen says the session ended", async () => {
    const cognito = fakeCognito();
    const fetch = vi.fn<typeof window.fetch>(async (url) =>
      String(url).endsWith("/api/me") ? json({ technician_id: "tech-1", display_name: "Technician One", labs: [] }) : json({ error: "unauthorized" }, 401),
    );
    renderApp(cognito, fetch);
    await userEvent.type(screen.getByLabelText("Username"), "tech-1");
    await userEvent.type(screen.getByLabelText("Password"), "right");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByText("Name: Technician One");

    await userEvent.click(screen.getByRole("button", { name: "Load tickets" }));
    expect(await screen.findByText("Your session ended. Sign in again to keep working.")).toBeInTheDocument();
    expect(cognito.signOut).toHaveBeenCalled();
    expect(cognito.isSignedIn()).toBe(false);
  });

  it("live auth: a token that can no longer be refreshed signs out before the request is sent", async () => {
    const cognito = fakeCognito();
    const fetch = vi.fn<typeof window.fetch>(async () => json({ technician_id: "tech-1", display_name: "Technician One", labs: [] }));
    renderApp(cognito, fetch);
    await userEvent.type(screen.getByLabelText("Username"), "tech-1");
    await userEvent.type(screen.getByLabelText("Password"), "right");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByText("Name: Technician One");

    // The refresh failed inside the Cognito client: it dropped the session and returns no token.
    vi.mocked(cognito.getAccessToken).mockImplementationOnce(async () => {
      cognito.signOut();
      return null;
    });
    const isSignedIn = vi.spyOn(cognito, "isSignedIn").mockReturnValueOnce(true);
    await userEvent.click(screen.getByRole("button", { name: "Load tickets" }));
    await waitFor(() => expect(screen.getByText("Your session ended. Sign in again to keep working.")).toBeInTheDocument());
    expect(isSignedIn).toHaveBeenCalled();
  });

  it("live auth: a build with no pool settings says what is missing and disables the form", () => {
    renderApp({ ...fakeCognito(), configured: false }, vi.fn());
    expect(screen.getByRole("alert")).toHaveTextContent("VITE_MODISA_USER_POOL_ID");
    expect(screen.getByRole("button", { name: "Sign in" })).toBeDisabled();
  });
});
