// The one place that changes when the live API is ready: in demo mode every request is answered
// by the in-browser demo server; in live mode it goes over the network. The demo server and its
// fixtures are loaded only in demo mode, so a live build does not ship them.
//
// The test reads import.meta.env directly, not config.api: Vite replaces it with a literal, so
// a live build folds the condition and never emits the demo chunk.
const demoServer =
  import.meta.env.VITE_MODISA_API !== "live" ? import("../mocks/demoServer").then((m) => m.createDemoServer()) : null;

const demoFetch: typeof fetch = async (input, init) => {
  const request =
    input instanceof Request && !init
      ? input
      : new Request(new URL(input instanceof Request ? input.url : String(input), window.location.origin), init);
  return (await demoServer!).handle(request);
};

export const apiFetch: typeof fetch = demoServer ? demoFetch : (input, init) => window.fetch(input, init);
