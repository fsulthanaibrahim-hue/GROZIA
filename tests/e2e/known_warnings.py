"""Recognise exactly one known, harmless graphics-driver message in e2e_robot3d.

three.js logs `THREE.WebGLProgram: Program Info Log: <log>` as a console WARNING only after the shader program linked
successfully (WebGLProgram.js: `if (LINK_STATUS === false) -> console.error("Shader Error ...") else if (programLog
!== '') -> warn(...)`). On Windows, ANGLE compiles WebGL shaders with Direct3D's HLSL compiler. For three.js's own
PMREMGGXConvolution shader (environment-map prefiltering, PMREMGenerator.js; GROZIA has no shaders of its own) that
compiler reports, while constant-folding the unrolled 256-sample loop:
  X4122 – a ~1e-17 term added to a value near 1 cannot be represented exactly (rounding notice);
  X4008 – `lensq > 0.0 ? v / sqrt(lensq) : vec3(1,0,0)` with lensq folded to 0: HLSL evaluates both sides of `?:`,
          so it folds a 0/0 in the branch that is then NOT selected (T1 = (1,0,0)).
The program compiles, links and renders; gl.getError() is 0.

A message is treated as this known warning only when ALL of these hold:
  * it is a console warning (never an error);
  * it is three.js's Program Info Log message (the exact prefix above);
  * the log is not empty and EVERY line of it is one of the two exact HLSL lines below, nothing else.
Anything else (other warning codes or texts, errors in the same log, other WebGL/GROZIA warnings, any console error)
still counts as a problem.

Residual risk: the console text does not name the shader, so after a three.js upgrade (or new 3D code) a DIFFERENT
shader that produces exactly these two notices would also be accepted. Such a shader still compiled and linked (a
failed one is a console error, never matched here), and e2e_robot3d's rendering checks still run. When three.js is
upgraded or 3D code changes, rerun e2e_robot3d and re-check the full Program Info Log before trusting this filter."""
import re

PREFIX = "THREE.WebGLProgram: Program Info Log:"
POS = r"^\(\d+,\d+(?:-\d+)?\): "
KNOWN_LINES = (
    re.compile(POS + r"warning X4122: sum of -?[\d.e+-]+ and -?[\d.e+-]+ cannot be represented accurately in double precision$"),
    re.compile(POS + r"warning X4008: floating point division by zero$"),
)


def known_driver_warning(kind: str, text: str) -> bool:
    if kind != "warning" or not text.startswith(PREFIX):
        return False
    lines = [ln.strip() for ln in text[len(PREFIX):].splitlines() if ln.strip()]
    return bool(lines) and all(any(p.match(ln) for p in KNOWN_LINES) for ln in lines)
