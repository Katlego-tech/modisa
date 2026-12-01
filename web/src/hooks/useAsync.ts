import { useCallback, useEffect, useState } from "react";

interface Result<T> {
  load: () => Promise<T>;
  data?: T;
  error?: unknown;
  nonce: number;
}

/** Runs `load` whenever its identity changes (wrap it in useCallback). Reports loading until the
 *  result for the current `load` arrives; `keepPrevious` keeps showing the last data meanwhile. */
export function useAsync<T>(load: () => Promise<T>, keepPrevious = false) {
  const [result, setResult] = useState<Result<T> | null>(null);
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    let live = true;
    load().then(
      (data) => live && setResult({ load, data, nonce }),
      (error: unknown) => live && setResult({ load, error, nonce }),
    );
    return () => {
      live = false;
    };
  }, [load, nonce]);

  const current = result !== null && result.load === load && result.nonce === nonce;
  const reload = useCallback(() => setNonce((n) => n + 1), []);
  return {
    loading: !current,
    data: current || keepPrevious ? result?.data : undefined,
    error: current ? result?.error : undefined,
    reload,
  };
}
