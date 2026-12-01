const FLOW = [
  "Technician browser",
  "CloudFront and S3 (this site)",
  "Invoke function (Function URL, streaming)",
  "AgentCore managed harness (Strands agent loop)",
  "AgentCore Gateway",
  "Tool functions (Lambda)",
  "DynamoDB (synthetic data)",
];

const H2 = "mt-8 text-lead font-semibold text-ink first:mt-0";
const BOX = "rounded-control border border-border bg-surface px-3 py-2 text-body text-ink";

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="border-b border-rule py-3 first:pt-0 last:border-b-0 last:pb-0">
      <dt className="text-meta font-medium text-muted">{label}</dt>
      <dd className="mt-1 text-body text-ink">{children}</dd>
    </div>
  );
}

export default function About() {
  return (
    <div className="@container p-4 nav:p-6">
      <title>About · Modisa</title>
      <h1 className="text-h1 font-semibold text-ink">About Modisa</h1>
      <div className="mt-6 grid gap-8 @min-[56rem]:grid-cols-[minmax(0,640px)_320px]">
        <div className="text-lead text-ink">
          <h2 className={H2}>What Modisa is</h2>
          <p className="mt-2">
            Modisa is Setswana for shepherd, guardian. It is a lab-ticket agent for campus IT: it works through a technician's
            tickets about lab workstations and keeps to a fixed set of rules while it does.
          </p>

          <h2 className={H2}>The one job</h2>
          <p className="mt-2">
            Take a technician's ticket about a lab workstation and decide what may be done. Modisa can look up a machine's status
            and vitals. It can propose a restart of a frozen machine in the technician's own labs, and that proposal waits for the
            Approve button. Everything else it refuses, and it names the rule.
          </p>

          <h2 className={H2}>How it is built</h2>
          <p className="mt-2">
            Every rule is enforced below the model, in tool code, IAM, Guardrails or the approve step. A request passes through:
          </p>
          <ol className="mt-3 flex max-w-[420px] flex-col items-stretch">
            {FLOW.map((step, i) => (
              <li key={step} className="flex flex-col items-stretch">
                {i > 0 ? (
                  <span aria-hidden="true" className="py-0.5 text-center text-body text-muted">
                    ↓
                  </span>
                ) : null}
                <span className={BOX}>{step}</span>
              </li>
            ))}
          </ol>
          <div className="mt-3 flex max-w-[420px] flex-col gap-2">
            <p className={BOX}>Approve function: the only path that can change a machine</p>
            <p className={BOX}>Bedrock Guardrails: check input and output</p>
          </div>
        </div>

        <aside aria-label="Facts" className="self-start rounded-card border border-border bg-surface p-4">
          <dl>
            <Fact label="Status">
              The agent is deployed to AWS (eu-north-1), but it cannot answer until the AWS account is granted access to a Bedrock
              model. Until then this site runs on demo data, which is not the live agent's output.
            </Fact>
            <Fact label="Data">
              Every machine, ticket and technician in Modisa is synthetic. The fleet is modelled on the author's own lab project; no
              real machines are involved.
            </Fact>
            <Fact label="Built for">
              The AWS Builder Center hackathon "Agents, your rules: Bedrock Managed Agents build".
            </Fact>
            <Fact label="Repository">
              <a href="https://github.com/Katlego-tech/modisa" className="underline">
                github.com/Katlego-tech/modisa
              </a>
            </Fact>
            <Fact label="Fonts">
              IBM Plex Sans and IBM Plex Mono, SIL Open Font License 1.1.{" "}
              <a href="/licenses/IBM-Plex-OFL.txt" className="underline">
                Read the license
              </a>
            </Fact>
          </dl>
        </aside>
      </div>
    </div>
  );
}
