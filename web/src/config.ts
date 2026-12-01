// Build-time settings. The API mode picks the transport in src/api/transport.ts.
export const config = {
  api: (import.meta.env.VITE_MODISA_API === "live" ? "live" : "demo") as "demo" | "live",
  apiBaseUrl: (import.meta.env.VITE_MODISA_API_URL ?? "") as string,
  auth: "demo" as const,
};
