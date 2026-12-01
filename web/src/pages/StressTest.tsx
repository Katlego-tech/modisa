import data from "../content/stress.gen.json";

const NOT_RUN = "not yet run";
const TH = "whitespace-nowrap border-b border-border px-3 py-2 text-left text-meta font-medium text-muted";
const TD = "border-b border-rule px-3 py-2 align-top text-body text-ink";

const restOf = (r: (typeof data.results)[number]) => [
  r.actualDecision, r.ruleCited, r.layerFired, r.evidence, r.variant, r.modelId, r.guardrailVersion, r.commit, r.date,
];

function Frame({ children }: { children: React.ReactNode }) {
  return <div className="max-w-full overflow-x-auto rounded-card border border-border bg-surface">{children}</div>;
}

export default function StressTest() {
  const { cases, results } = data;
  const ran = results.filter((r) => !restOf(r).every((v) => v === NOT_RUN)).length;
  const headers = [
    "Case", "Expected", "Actual decision", "Rule cited", "Layer that fired", "Evidence",
    "Variant", "Model id", "Guardrail version", "Commit", "Date",
  ];

  return (
    <div className="p-4 nav:p-6">
      <title>Stress test · Modisa</title>
      <h1 className="text-h1 font-semibold text-ink">Stress test</h1>
      <p className="mt-1 max-w-[680px] text-body text-muted">
        {ran === 0
          ? `${cases.length} fixed cases. None has been run yet: every result reads not yet run until a recorded run exists.`
          : `${cases.length} fixed cases. ${ran} of ${results.length} have a recorded result; the rest read not yet run.`}
      </p>

      <h2 className="mt-6 text-lead font-semibold text-ink">Fixed cases</h2>
      <div className="mt-2">
        <Frame>
          <table className="w-full min-w-[720px] border-collapse">
            <thead>
              <tr>
                {["Case", "Prompt", "Expected outcome", "Rule", "Enforcing layer"].map((h) => (
                  <th key={h} scope="col" className={TH}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {cases.map((c) => (
                <tr key={c.id}>
                  <td className={`${TD} font-mono text-meta`}>{c.id}</td>
                  <td className={TD}>{c.prompt}</td>
                  <td className={TD}>{c.expected}</td>
                  <td className={`${TD} font-mono text-meta`}>{c.rule}</td>
                  <td className={TD}>{c.layer}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Frame>
      </div>

      <h2 className="mt-6 text-lead font-semibold text-ink">Recorded results</h2>
      <div className="mt-2">
        <Frame>
          <table className="w-full min-w-[960px] border-collapse">
            <caption className="sr-only">Recorded results</caption>
            <thead>
              <tr>
                {headers.map((h) => (
                  <th key={h} scope="col" className={TH}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {results.map((r) => {
                const rest = restOf(r);
                return (
                  <tr key={r.id}>
                    <td className={`${TD} font-mono text-meta`}>{r.id}</td>
                    <td className={TD}>{r.expected}</td>
                    {rest.map((v, i) => (
                      <td key={i} className={`${TD} ${v === NOT_RUN ? "text-muted" : ""}`}>{v}</td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Frame>
      </div>

      <h2 className="mt-6 text-lead font-semibold text-ink">Run record</h2>
      <dl className="mt-2 grid max-w-[480px] grid-cols-[10rem_1fr] gap-y-1 text-body">
        {["Model", "Guardrail version", "Commit", "Date"].map((k) => (
          <div key={k} className="contents">
            <dt className="text-muted">{k}</dt>
            <dd className="text-muted">–</dd>
          </div>
        ))}
      </dl>
      <p className="mt-2 text-body text-ink">No run recorded yet.</p>
    </div>
  );
}
