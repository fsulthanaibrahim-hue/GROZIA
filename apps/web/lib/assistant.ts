// The GROZIA AI Assistant (/api/ai/assistant): one assistant for every module. The page the user is on is sent with
// each question, so suggestions and ambiguous questions lean towards that module; access is decided by the API.

export type AssistantPage =
  | 'dashboard' | 'billing' | 'inventory' | 'customers' | 'accounts' | 'alerts' | 'complaints' | 'returns'
  | 'notifications' | 'settings' | 'assistant';

const PREFIXES: [string, AssistantPage][] = [
  ['/billing', 'billing'], ['/products', 'inventory'], ['/customers', 'customers'], ['/accounts', 'accounts'],
  ['/alerts', 'alerts'], ['/complaints', 'complaints'], ['/returns', 'returns'], ['/notifications', 'notifications'],
  ['/settings', 'settings'], ['/assistant', 'assistant'], ['/dashboard', 'dashboard'],
];

export function assistantPageFor(pathname: string | null | undefined): AssistantPage | null {
  if (!pathname) return null;
  const hit = PREFIXES.find(([p]) => pathname === p || pathname.startsWith(p + '/'));
  return hit ? hit[1] : null;
}

export const ASSISTANT_API = '/api/ai/assistant';
export const ASSISTANT_GREETING =
  "Hello! I'm GROZIA AI Assistant. I can answer questions about your supermarket using its own records. What would you like to know?";
export const ASSISTANT_FOOTNOTE =
  'Answers use your GROZIA records and your access. The assistant is read-only: it cannot change bills, stock, prices or refunds.';
export const ASSISTANT_PLACEHOLDER = 'Ask about your shop…';
