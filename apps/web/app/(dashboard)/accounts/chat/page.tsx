'use client';

import { AssistantChat } from '@/components/assistant-chat';

/**
 * Accounts > AI assistant: the shared GROZIA chat, focused on the shop's finances (/api/ai/finance).
 * Every figure comes from GROZIA's backend; conversations are stored per user on the server.
 */

const SUGGESTIONS = [
  "What are today's total sales?", 'How much profit did we make this month?', 'Which products generate the highest revenue?',
  'What are our highest expenses?', 'Compare this month with last month.', 'How can we improve our profitability?',
];

export default function FinanceChatPage() {
  return (
    <AssistantChat
      api="/api/ai/finance"
      infoPath="/api/ai/finance/chat-info"
      title="GROZIA AI Financial Assistant"
      fallbackGreeting="Hello! I'm GROZIA AI Financial Assistant. I can help you understand your supermarket's sales, revenue, expenses, profit, and business performance. What would you like to know?"
      fallbackSuggestions={SUGGESTIONS}
      placeholder="Ask about sales, profit, expenses or products…"
      footnote="Figures are calculated by GROZIA from your records. The assistant cannot change bills, expenses or stock."
    />
  );
}
