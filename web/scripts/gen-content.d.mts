export function buildRules(markdown: string): {
  identity: string;
  rules: Array<{ id: string; rule: string; covers: string; enforcedBy: string; status: string; built: boolean }>;
};
export function buildStress(markdown: string): { cases: unknown[]; results: unknown[] };
export function cells(line: string): string[];
export function tableUnder(markdown: string, heading: string): Array<Record<string, string>>;
