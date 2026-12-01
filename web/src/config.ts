// Build-time settings. The API mode picks the transport in src/api/transport.ts; the auth mode
// picks the sign-in in src/auth/AuthProvider.tsx.
//
// demo (the default): in-browser demo data, demo sign-in, no network.
// live: the deployed API, signed in with Cognito (USER_SRP_AUTH). The pool and client ids are
// public client configuration, not secrets.
//
// VITE_MODISA_TEST_AUTH=demo is for the Playwright harness only: it runs the live API client
// against a stubbed /api and signs in as the demo technician, since a test cannot reach Cognito.
const env = import.meta.env;
const api = (env.VITE_MODISA_API === "live" ? "live" : "demo") as "demo" | "live";

export const config = {
  api,
  apiBaseUrl: ((env.VITE_MODISA_API_URL ?? "") as string).replace(/\/+$/, ""),
  auth: (api === "live" && env.VITE_MODISA_TEST_AUTH !== "demo" ? "cognito" : "demo") as "demo" | "cognito",
  cognito: {
    userPoolId: (env.VITE_MODISA_USER_POOL_ID ?? "") as string,
    clientId: (env.VITE_MODISA_USER_POOL_CLIENT_ID ?? "") as string,
    region: (env.VITE_MODISA_REGION ?? "") as string,
  },
};

export type CognitoConfig = typeof config.cognito;
