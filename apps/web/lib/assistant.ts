// The GROZIA AI Assistant (/api/ai/assistant): one assistant for every module, opened from the sidebar (AI Assistant).
// Pages that embed the chat send their page key with each question; access is decided by the API.

export type AssistantPage =
  | 'dashboard' | 'billing' | 'inventory' | 'customers' | 'accounts' | 'alerts' | 'complaints' | 'returns'
  | 'notifications' | 'settings' | 'assistant';

export const ASSISTANT_API = '/api/ai/assistant';
export const ASSISTANT_GREETING =
  "Hello! I'm GROZIA AI Assistant. I can answer questions about your supermarket using its own records. What would you like to know?";
export const ASSISTANT_FOOTNOTE =
  'Answers use your GROZIA records and your access. The assistant is read-only: it cannot change bills, stock, prices or refunds.';
export const ASSISTANT_PLACEHOLDER = 'Ask about your shop…';
