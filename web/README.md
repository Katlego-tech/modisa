# Modisa web

The technician's app: tickets, the synthetic lab fleet, and the conversation panel for the agent.
It runs in one of two modes, chosen at build time:

- **demo** (the default): every request is answered in the browser by the demo engine. No AWS,
  no sign-in beyond "Continue as the demo technician", and the app says "Demo data, not the live
  agent" wherever it matters.
- **live**: requests go to the deployed API with a Cognito access token. Sign-in is an in-app
  username and password form (USER_SRP_AUTH, no hosted UI). Tokens stay in memory, so a reload
  means signing in again; the access token is refreshed a minute before it expires, and a 401
  signs out.

The lab fleet is synthetic in both modes.

## Run in demo mode

```bash
cd web
npm ci
npm run dev        # http://localhost:5173
```

## Run against the live API

The API allows one browser origin, `http://localhost:5173`, so the live app must run on that port.
Stop any other dev server on 5173 first.

```bash
cd web
npm ci
cp .env.local.example .env.local

# Fill .env.local from the stack outputs (read-only calls):
aws cloudformation describe-stacks --stack-name modisa-api \
  --query "Stacks[0].Outputs[?OutputKey=='InvokeFunctionUrl'].OutputValue" --output text
aws cloudformation describe-stacks --stack-name modisa-identity \
  --query "Stacks[0].Outputs[?OutputKey=='UserPoolId' || OutputKey=='UserPoolClientId'].[OutputKey,OutputValue]" --output text
# VITE_MODISA_API=live, and VITE_MODISA_REGION is the pool id's prefix (for example eu-north-1).

npm run dev        # http://localhost:5173, then sign in as tech-1 or tech-2
```

To go back to demo mode, delete `.env.local` (or set `VITE_MODISA_API=demo`) and restart the dev
server: Vite reads the variables only at start-up.

A live production build is the same with `npm run build`; the bundle then carries no demo data.

## Tests

```bash
npm run lint       # typecheck and eslint
npm run test:unit  # vitest
npm run test:e2e   # Playwright: three dev servers on 5181, 5182 and 5183
```

The Playwright projects are `live` (the live API client against a stubbed `/api`, signed in as
the demo technician), `demo` (demo mode as shipped) and `live-signin` (live mode with the Cognito
sign-in; the tests answer `cognito-idp` themselves, so no test reaches AWS).
