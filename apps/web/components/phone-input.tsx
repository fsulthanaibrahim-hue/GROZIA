'use client';

import { forwardRef, useState } from 'react';
import { Phone } from 'lucide-react';
import { isValidMobile, sanitizeMobile } from '@/lib/billing';
import { INPUT } from '@/components/billing';

/**
 * Mobile number input: digits only, at most 10. Typing an 11th digit, letters or symbols does nothing.
 * The value passed to onChange is always 0-10 plain digits; the server applies the same rule.
 */
export const PhoneInput = forwardRef<HTMLInputElement, {
  id: string;
  value: string;
  onChange: (digits: string) => void;
  required?: boolean;
  disabled?: boolean;
  large?: boolean;
  autoFocus?: boolean;
  /** Extra status line under the field (e.g. "Searching customers…"); validation messages take priority. */
  status?: React.ReactNode;
}>(function PhoneInput({ id, value, onChange, required, disabled, large, autoFocus, status }, ref) {
  const [touched, setTouched] = useState(false);
  const digits = value.length;
  const message =
    digits === 10 && !isValidMobile(value)
      ? 'Mobile numbers start with 6, 7, 8 or 9.'
      : touched && digits > 0 && digits < 10
        ? `Enter all 10 digits (${10 - digits} more).`
        : touched && required && digits === 0
          ? 'Mobile number is required.'
          : '';
  const describedBy = `${id}-help`;

  return (
    <div>
      <div className="relative">
        <Phone size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[#17261F]/45" />
        <input
          ref={ref}
          id={id}
          type="tel"
          inputMode="numeric"
          autoComplete="off"
          pattern="[6-9][0-9]{9}"
          maxLength={10}
          required={required}
          disabled={disabled}
          autoFocus={autoFocus}
          value={value}
          aria-invalid={message ? true : undefined}
          aria-describedby={describedBy}
          placeholder="9876543210"
          onBeforeInput={e => {
            // Block non-digits before they appear (the onChange sanitiser still covers paste/autofill).
            const data = (e.nativeEvent as InputEvent).data;
            if (data && /\D/.test(data)) e.preventDefault();
          }}
          onChange={e => onChange(sanitizeMobile(e.target.value))}
          onPaste={e => {
            e.preventDefault();
            onChange(sanitizeMobile(e.clipboardData.getData('text')));
          }}
          onBlur={() => setTouched(true)}
          className={`${INPUT} pl-9 tabular-nums tracking-wide ${large ? 'text-lg' : ''} ${message ? 'border-[#C8321E] focus:border-[#C8321E]' : ''}`}
        />
        <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-xs tabular-nums text-[#17261F]/45" aria-hidden="true">
          {digits}/10
        </span>
      </div>
      <p id={describedBy} className={`mt-1.5 min-h-5 text-xs ${message ? 'text-[#B42318]' : 'text-[#17261F]/60'}`} aria-live="polite">
        {message || status}
      </p>
    </div>
  );
});
