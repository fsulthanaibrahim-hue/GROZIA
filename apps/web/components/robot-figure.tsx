'use client';

import { useId } from 'react';

/**
 * The GROZIA AI Assistant robot: original vector artwork (glossy white shell, dark visor, glowing blue eyes and
 * chest light), drawn inline so each part can move on its own. All motion is CSS (app/globals.css, "grozia-bot"): blinking,
 * head turns, breathing, arm swings, an occasional wave and stepping legs, plus a short welcome (hop and wave).
 * CSS transforms on a small SVG are cheap; the parent pauses them when the tab is hidden, and they are switched off
 * entirely for people who ask the system for reduced motion.
 *
 * mode: 'idle'    the floating companion while the chat is closed
 *       'welcome' a one-off greeting (hop and wave), e.g. when the chat opens
 *       'still'   blink only (the chat is open)
 *       'static'  no motion (small avatars)
 * crop: 'full' the whole robot; 'head' a square around the head for small round avatars.
 */
export type RobotMode = 'idle' | 'welcome' | 'still' | 'static';

export function RobotFigure({ mode = 'static', crop = 'full', className = '', paused = false }: {
  mode?: RobotMode; crop?: 'full' | 'head'; className?: string; paused?: boolean;
}) {
  const id = useId().replace(/[^a-zA-Z0-9]/g, '');
  const u = (name: string) => `${name}-${id}`;
  return (
    <svg viewBox={crop === 'head' ? '12 1 76 76' : '0 0 100 125'} aria-hidden="true" focusable="false"
      className={`grozia-bot bot-${mode} ${paused ? 'bot-paused' : ''} ${className}`}>
      <defs>
        <radialGradient id={u('shell')} cx="38%" cy="30%" r="75%">
          <stop offset="0" stopColor="#ffffff" />
          <stop offset="0.55" stopColor="#eef1f5" />
          <stop offset="1" stopColor="#b8c0ca" />
        </radialGradient>
        <linearGradient id={u('visor')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#262c35" />
          <stop offset="1" stopColor="#07090c" />
        </linearGradient>
        <linearGradient id={u('dark')} x1="0" y1="0" x2="1" y2="1">
          {/* limbs: graphite on Light; lighter steel on Dark so arms and legs stay visible (app/globals.css) */}
          <stop offset="0" style={{ stopColor: 'var(--bot-limb-a, #4a515b)' }} />
          <stop offset="1" style={{ stopColor: 'var(--bot-limb-b, #1b1f25)' }} />
        </linearGradient>
        <radialGradient id={u('glow')}>
          <stop offset="0" stopColor="#5fb8ff" stopOpacity="0.75" />
          <stop offset="0.6" stopColor="#2f8bff" stopOpacity="0.25" />
          <stop offset="1" stopColor="#2f8bff" stopOpacity="0" />
        </radialGradient>
      </defs>

      {/* ground shadow: stays on the floor while the robot bobs */}
      <ellipse className="bot-shadow" cx="50" cy="120" rx="19" ry="3.2" fill="#000" opacity="0.2" />

      <g className="bot-all">
        {/* legs (behind the body), each stepping from the hip */}
        <g className="bot-leg-l">
          <rect x="38.5" y="94" width="8" height="14" rx="4" fill={`url(#${u('dark')})`} />
          <rect x="34.5" y="105" width="14" height="9" rx="4.5" fill={`url(#${u('shell')})`} stroke="#9aa3ae" strokeWidth="0.6" />
        </g>
        <g className="bot-leg-r">
          <rect x="53.5" y="94" width="8" height="14" rx="4" fill={`url(#${u('dark')})`} />
          <rect x="51.5" y="105" width="14" height="9" rx="4.5" fill={`url(#${u('shell')})`} stroke="#9aa3ae" strokeWidth="0.6" />
        </g>

        {/* left arm: swings while stepping */}
        <g className="bot-arm-l">
          <rect x="24.5" y="67" width="8" height="21" rx="4" fill={`url(#${u('dark')})`} />
          <circle cx="28.5" cy="90" r="4.6" fill={`url(#${u('dark')})`} />
          <circle cx="28.5" cy="67.5" r="6" fill={`url(#${u('shell')})`} stroke="#9aa3ae" strokeWidth="0.6" />
        </g>
        {/* right arm: swings, and now and then waves */}
        <g className="bot-arm-r">
          <rect x="67.5" y="67" width="8" height="21" rx="4" fill={`url(#${u('dark')})`} />
          <circle cx="71.5" cy="90" r="4.6" fill={`url(#${u('dark')})`} />
          <circle cx="71.5" cy="67.5" r="6" fill={`url(#${u('shell')})`} stroke="#9aa3ae" strokeWidth="0.6" />
        </g>

        {/* body with the chest light */}
        <g className="bot-body">
          <rect x="45" y="56" width="10" height="7" rx="2" fill={`url(#${u('dark')})`} />
          <path d="M50 61c12 0 20 8 20 19 0 11-8 18-20 18s-20-7-20-18c0-11 8-19 20-19z" fill={`url(#${u('shell')})`} stroke="#9aa3ae" strokeWidth="0.7" />
          <circle className="bot-core" cx="50" cy="79" r="9" fill={`url(#${u('glow')})`} />
          <circle cx="50" cy="79" r="4.6" fill="#061a33" stroke="#3fa0ff" strokeWidth="1.6" />
          <circle cx="50" cy="79" r="1.8" fill="#cfe6ff" />
        </g>

        {/* head: antennas, ear discs, shell, visor, eyes */}
        <g className="bot-head">
          <path d="M38 14 33 3.5M62 14l5-10.5" style={{ stroke: 'var(--bot-antenna, #2b3139)' }} strokeWidth="1.8" strokeLinecap="round" fill="none" />
          <circle cx="33" cy="3.5" r="1.8" style={{ fill: 'var(--bot-antenna, #2b3139)' }} />
          <circle cx="67" cy="3.5" r="1.8" style={{ fill: 'var(--bot-antenna, #2b3139)' }} />
          <ellipse cx="19.5" cy="34" rx="5" ry="9" fill={`url(#${u('dark')})`} />
          <ellipse cx="80.5" cy="34" rx="5" ry="9" fill={`url(#${u('dark')})`} />
          <ellipse cx="50" cy="32" rx="30" ry="25" fill={`url(#${u('shell')})`} stroke="#9aa3ae" strokeWidth="0.7" />
          <rect x="27" y="20" width="46" height="27" rx="13.5" fill={`url(#${u('visor')})`} />
          <path d="M33 24.5c5-2.6 12-3.5 19-3.2" stroke="#fff" strokeOpacity="0.28" strokeWidth="1.6" strokeLinecap="round" fill="none" />
          <g className="bot-eyes">
            <circle cx="40.5" cy="33.5" r="8" fill={`url(#${u('glow')})`} />
            <circle cx="59.5" cy="33.5" r="8" fill={`url(#${u('glow')})`} />
            <g className="bot-eye">
              <circle cx="40.5" cy="33.5" r="5" fill="#061a33" stroke="#3fa0ff" strokeWidth="2" />
              <circle cx="40.5" cy="33.5" r="2.1" fill="#cfe6ff" />
            </g>
            <g className="bot-eye">
              <circle cx="59.5" cy="33.5" r="5" fill="#061a33" stroke="#3fa0ff" strokeWidth="2" />
              <circle cx="59.5" cy="33.5" r="2.1" fill="#cfe6ff" />
            </g>
          </g>
          <path d="M46.5 42.5q3.5 2 7 0" stroke="#3fa0ff" strokeOpacity="0.85" strokeWidth="1.3" strokeLinecap="round" fill="none" />
        </g>
      </g>
    </svg>
  );
}
