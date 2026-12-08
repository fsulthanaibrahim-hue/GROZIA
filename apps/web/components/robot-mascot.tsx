import { RobotFigure, type RobotMode } from '@/components/robot-figure';

/** The GROZIA AI Assistant robot inside the chat (components/robot-figure.tsx: the same artwork as the floating robot).
 *  - avatar (default): the robot's head in a small round frame, still, beside answers and in the panel header.
 *  - figure: the whole robot, used on the welcome screen with a one-off wave.
 *  Vector, so it is sharp at any size; it keeps its proportions in a box of the given size. Decorative: the text next
 *  to it already names the assistant. */
export function RobotMascot({ size, className = '', variant = 'avatar', mode = 'static' }: {
  size: number; className?: string; variant?: 'avatar' | 'figure'; mode?: RobotMode;
}) {
  if (variant === 'figure') {
    return (
      <span aria-hidden="true" style={{ width: size, height: size * 1.25 }} className={`inline-block shrink-0 ${className}`}>
        <RobotFigure mode={mode} className="h-full w-full" />
      </span>
    );
  }
  return (
    <span aria-hidden="true" style={{ width: size, height: size }}
      className={`inline-flex shrink-0 items-center justify-center overflow-hidden rounded-full bg-mist ring-1 ring-ink/10 ${className}`}>
      <RobotFigure crop="head" mode="static" className="h-[92%] w-[92%]" />
    </span>
  );
}
