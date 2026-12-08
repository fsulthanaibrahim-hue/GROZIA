'use client';

import { Sparkles } from 'lucide-react';
import { AssistantChat } from '@/components/assistant-chat';
import { ASSISTANT_API, ASSISTANT_FOOTNOTE, ASSISTANT_GREETING, ASSISTANT_PLACEHOLDER } from '@/lib/assistant';
import { HeadingIcon } from '@/components/ui';

/** The GROZIA AI Assistant on its own page: one chat for every module, limited to what this user may see. */
export default function AssistantPage() {
  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div>
        <h1 className="font-display flex items-center gap-3.5 text-2xl font-extrabold tracking-tight sm:text-[2rem] sm:leading-tight">
          <HeadingIcon icon={Sparkles} /> AI Assistant
        </h1>
        <p className="mt-1 text-sm text-ink/65">
          Ask about sales, billing, products, stock, customers, accounts, alerts, complaints and returns. Answers follow your access.
        </p>
      </div>
      <AssistantChat api={ASSISTANT_API} infoPath={`${ASSISTANT_API}/info`} page="assistant" title="GROZIA AI Assistant"
        fallbackGreeting={ASSISTANT_GREETING} placeholder={ASSISTANT_PLACEHOLDER} footnote={ASSISTANT_FOOTNOTE} />
    </div>
  );
}
