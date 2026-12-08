"""The known-warning filter: what it recognises (the exact Direct3D X4122 / X4008 notices from three.js's PMREM shader)
and, in separate tests, everything that must still fail e2e_robot3d."""
from known_warnings import known_driver_warning as known

# verbatim from e2e_robot3d on 2026-12-08 (Intel Iris Xe, ANGLE Direct3D 11): the whole 765-character message
CAPTURED = ("THREE.WebGLProgram: Program Info Log: (221,66-102): warning X4122: sum of 0.996094 and -2.98545e-017 cannot be "
            "represented accurately in double precision\n(220,32-50): warning X4122: sum of 1 and -1.49272e-017 cannot be "
            "represented accurately in double precision\n(221,67-85): warning X4122: sum of 1 and -1.49272e-017 cannot be "
            "represented accurately in double precision\n(220,32-50): warning X4122: sum of 1 and -1.66644e-018 cannot be "
            "represented accurately in double precision\n(221,67-85): warning X4122: sum of 1 and -1.66644e-018 cannot be "
            "represented accurately in double precision\n(207,10-55): warning X4008: floating point division by zero\n"
            "(207,10-55): warning X4008: floating point division by zero\n(207,10-55): warning X4008: floating point "
            "division by zero")
X4122_ONLY = ("THREE.WebGLProgram: Program Info Log: (221,66-102): warning X4122: sum of 0.996094 and -2.98545e-017 "
              "cannot be represented accurately in double precision")


# --- recognised ------------------------------------------------------------------------------------------------------
def test_the_captured_driver_message_is_recognised():
    assert len(CAPTURED) == 765
    assert known("warning", CAPTURED)


def test_x4122_alone_is_still_recognised():
    assert known("warning", X4122_ONLY)


# --- every console error still fails ---------------------------------------------------------------------------------
def test_all_console_errors_still_fail_even_with_the_known_text():
    assert not known("error", CAPTURED)
    assert not known("error", X4122_ONLY)
    for text in ("THREE.WebGLProgram: Shader Error 1282 - VALIDATE_STATUS false\n\nProgram Info Log: (207,10-55): "
                 "warning X4008: floating point division by zero",
                 "Uncaught TypeError: Cannot read properties of undefined (reading 'map')",
                 "Failed to load resource: the server responded with a status of 500 (Internal Server Error)",
                 "WebGL: CONTEXT_LOST_WEBGL: loseContext: context lost"):
        assert not known("error", text), text


# --- shader logs with anything beyond the two exact notices still fail -----------------------------------------------
def test_a_log_mixing_the_known_notices_with_anything_else_still_fails():
    assert not known("warning", CAPTURED + "\n(12,5): warning X3206: implicit truncation of vector type")
    assert not known("warning", CAPTURED + "\n(30,1): error X3004: undeclared identifier 'foo'")
    assert not known("warning", CAPTURED + "\nERROR: 0:12: 'foo' : undeclared identifier")


def test_other_division_and_shader_warnings_still_fail():
    for line in ("(207,10-55): warning X4010: Unsigned integer divide by zero",
                 "(207,10-55): warning X4008: floating point division by zero in a loop",     # different text
                 "(12,5): warning X3206: implicit truncation of vector type",
                 "(221,66-102): warning X4000: use of potentially uninitialized variable",
                 "warning X4008: floating point division by zero"):                           # no source position
        assert not known("warning", "THREE.WebGLProgram: Program Info Log: " + line), line
    assert not known("warning", "THREE.WebGLProgram: Program Info Log:")                    # empty log


# --- unrelated warnings still fail -----------------------------------------------------------------------------------
def test_unrelated_console_warnings_still_fail():
    for text in ("THREE.WebGLRenderer: Context Lost.",
                 "WebGL: INVALID_OPERATION: drawElements: no buffer is bound to enabled attribute",
                 "[.WebGL-0x1234]GL_INVALID_OPERATION: Error: 0x00000502",
                 "Warning: Each child in a list should have a unique \"key\" prop.",
                 "GROZIA robot: model failed to load, showing the 2D robot",
                 "(207,10-55): warning X4008: floating point division by zero",                   # no three.js prefix
                 "warning X4122: sum of 0.996094 and -2.98545e-017 cannot be represented accurately in double precision"):
        assert not known("warning", text), text


if __name__ == "__main__":
    import sys
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print("PASS", t.__name__)
    print(f"\n{len(tests)} passed, 0 problem(s)")
    sys.exit(0)
