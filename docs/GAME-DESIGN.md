# Game design

**Fantasy:** you own a tiny trading company whose AI employees work on real market data with virtual money.

**Office:** a 480×270 pixel canvas with 11 rooms. Employees act only on real messages:
- **IDLE:** goes to the break room.
- **CHALLENGE:** challenger and challenged meet in the conference room.
- **VERDICT:** Guardian stamps ✔ or ✖.
- **EXECUTION:** Ace celebrates a recorded fill.
- **Achievements:** the whole office celebrates.
- **Model output:** violet speech bubbles.
- **Staff meeting** (daily, or the button): everyone walks to the conference room and speaks in turn, Penny first. Each says their status and need, then Penny closes with open items and staffing gaps. About 45 s later, everyone returns to their desk.

**Art direction (NES-style, original art):** the look of an 8-bit home console, with no characters, fonts or graphics taken from any existing game.
- **Rendering:** 480×270 logical pixels, always shown at a whole-number scale (2× at 1080p; 3–4× on HiDPI), so every game pixel is the same size. Each frame is drawn at 1× into a buffer, then scaled once with nearest-neighbour sampling.
- **Colours:** only the NES hardware palette.
- **Text:** an original 5×7 uppercase bitmap font on a 6×8 cell, used for room names on the wall bands, name plates and dialog boxes.
- **Employees:** 16×22 sprites with black outlines, a per-employee shirt, hair and skin, and a two-frame walk.
- **Rooms:** tiled floors (carpet, tile, checker, wood, grate), a 12 px wall band, and doorways in every shared wall. Top-wall doorways sit at the right end, clear of the room names.
- **Name plates:** they never overlap. In a crowd, a plate shrinks to the employee's initial, and the selected or hovered employee wins the full name.
- **Speech:** black dialog boxes with white text, at most 3 lines of 26 characters, with a coloured border for the message type.
- **Emergency stop:** a full-width banner.

**Inspection:** click (or arrow-key to) an employee to see their activity, messages and evidence, then trace any message's reply thread.

**Progression:** levels by peak equity (Garage $100 → Penny Empire $1M) unlock furniture; levels are never lost. Achievements reward discipline: abstaining during outages, patience, Guardian's rejections, low drawdown and beating benchmarks. Nothing rewards trade count, and nothing inflates returns.

**Controls:** pause entries, emergency stop, release (type RESUME), new company (type NEW COMPANY; the old company is archived).

**Not yet built:** employee customization, purchasable furniture, multiple save slots in the UI, sound. (Pathfinding through doorways is built.) See BACKLOG.md.
