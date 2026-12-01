// A stand-in for the Cognito user pool API, answered inside the test. The app's real SRP library
// runs against it: InitiateAuth (USER_SRP_AUTH) gets a PASSWORD_VERIFIER challenge with a random
// SRP B and salt, and RespondToAuthChallenge gets the outcome the test asks for. Cognito's server
// proof is not checked by the client, so no real pool and no network are needed.

import { randomBytes } from "node:crypto";
import type { Page } from "@playwright/test";

export const SIGNIN_POOL = { region: "eu-north-1", userPoolId: "eu-north-1_TestPool", clientId: "testclientid" };

export type Outcome = "ok" | "wrong_password" | "new_password_required";

const b64url = (value: unknown) => Buffer.from(JSON.stringify(value)).toString("base64url");

/** An unsigned JWT with the claims the library reads; the stubbed API never checks signatures. */
export function fakeJwt(claims: Record<string, unknown>): string {
  return `${b64url({ alg: "none", typ: "JWT" })}.${b64url(claims)}.sig`;
}

export interface CognitoCall {
  target: string;
  body: Record<string, unknown>;
  raw: string;
}

export async function stubCognito(page: Page, outcome: Outcome) {
  const calls: CognitoCall[] = [];
  const now = Math.floor(Date.now() / 1000);
  const accessToken = fakeJwt({ sub: "s-1", username: "tech-1", token_use: "access", exp: now + 900, iat: now });

  await page.route((url) => url.hostname === `cognito-idp.${SIGNIN_POOL.region}.amazonaws.com`, async (route) => {
    const req = route.request();
    const raw = req.postData() ?? "{}";
    const target = (req.headers()["x-amz-target"] ?? "").split(".").pop() ?? "";
    const body = JSON.parse(raw) as Record<string, unknown>;
    calls.push({ target, body, raw });
    const reply = (status: number, data: unknown) =>
      route.fulfill({ status, contentType: "application/x-amz-json-1.1", body: JSON.stringify(data) });

    if (target === "InitiateAuth") {
      const params = body.AuthParameters as { USERNAME: string };
      return reply(200, {
        ChallengeName: "PASSWORD_VERIFIER",
        ChallengeParameters: {
          SALT: randomBytes(16).toString("hex"),
          SRP_B: "1" + randomBytes(255).toString("hex"),
          SECRET_BLOCK: randomBytes(64).toString("base64"),
          USERNAME: params.USERNAME,
          USER_ID_FOR_SRP: params.USERNAME,
        },
      });
    }
    if (target === "RespondToAuthChallenge") {
      if (outcome === "wrong_password") return reply(400, { __type: "NotAuthorizedException", message: "Incorrect username or password." });
      if (outcome === "new_password_required") {
        return reply(200, { ChallengeName: "NEW_PASSWORD_REQUIRED", Session: "s", ChallengeParameters: { userAttributes: "{}", requiredAttributes: "[]" } });
      }
      return reply(200, {
        AuthenticationResult: {
          AccessToken: accessToken,
          IdToken: fakeJwt({ sub: "s-1", "cognito:username": "tech-1", token_use: "id", exp: now + 900, iat: now }),
          RefreshToken: "opaque-refresh-token",
          ExpiresIn: 900,
          TokenType: "Bearer",
        },
      });
    }
    return reply(400, { __type: "InvalidParameterException", message: `not stubbed: ${target}` });
  });

  return { calls, accessToken };
}
