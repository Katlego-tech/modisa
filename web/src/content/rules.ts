import data from "./rules.gen.json";

export interface RuleContent {
  id: string;
  rule: string;
  covers: string;
  enforcedBy: string;
  status: string;
  built: boolean;
}

export const identityRule: string = data.identity;
export const rules: RuleContent[] = data.rules;

export function findRule(id: string): RuleContent | undefined {
  return rules.find((r) => r.id === id);
}
