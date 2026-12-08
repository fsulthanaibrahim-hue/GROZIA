# Retired browser scripts (not run)

These scripts tested earlier versions of the AI Assistant button and are kept only for reference. Each one fails on
markup that no longer exists, not on a defect, and what it checked is covered by a current script:

| Retired script | What it tested | Why it no longer applies | Covered now by |
|---|---|---|---|
| `e2e_fab.py` | a round floating "AI" button with a mascot image | the button is now the robot itself (no circle); it looks for `.group.fixed` and an `<img>` mascot | `e2e_robot2d.py` (2D robot) and `e2e_robot3d.py` (3D robot): every role, Light/Dark, phone/tablet/desktop, open/close |
| `e2e_mascot.py` | the robot picture in the chat panel and on /assistant | opens the chat with the old label "Chat with GROZIA AI" and looks for `img[src='/images/grozia-robot.svg']`; the mascot is now an inline SVG (`RobotMascot`) | `e2e_robot2d.py`: mascot avatar, welcome figure, mascot beside an answer, /assistant page |
| `e2e_robot_trigger.py` | the first standalone robot trigger | measures elements of the first trigger layout that were replaced by the bottom-right robot strip | `e2e_robot2d.py`, `e2e_robot3d.py`: strip position, button over the robot, no overlap with the chat |
| `e2e_robot_anim.py` | the animated robot trigger (play state, filmstrip) | reads an animation state attribute of the old trigger that no longer exists | `e2e_robot2d.py` (idle animation runs, stops with reduced motion); `e2e_robot3d.py` (animation states, pause in a hidden tab) |

Retired on 2026-12-07 during the pre-Phase test maintenance. Before deleting them for good, compare with the scripts in
the last column.
