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

**Art direction (hi-bit pixel art, original art; decision 0007):** a modern pixel-art look in the style of current indie games, drawn entirely in code, with no characters, fonts or graphics taken from any existing game. This replaces the earlier NES-palette look at the owner's request (2027-01-01).
- **Rendering:** the layout stays 480×270 logical pixels, drawn into a 960×540 buffer (2 buffer pixels per logical pixel), so art can use half-pixel detail. The office keeps its old on-screen size: each logical pixel is a whole number of device pixels (2 at 1080p, 3 at 150% scaling, 4 on HiDPI), and the buffer is blitted once with nearest-neighbour sampling. At even scales every half-pixel detail is exact; at odd scales (and in windows under about 960 device pixels) some half-pixel details are rounded.
- **Colours:** a muted modern palette with shading ramps. Employee outlines are a darker shade of each colour, not black; furniture keeps a near-black outline (#17131f). Light falls from the top left.
- **Lighting:** computed once when the scenery is cached: a soft shadow under every piece of furniture, a warm light pool in each room, ambient occlusion along the walls, a light vignette, and window light that follows the viewer's clock (day, dusk, night or dawn).
- **Text:** an original 5×7 uppercase bitmap font on a 6×8 cell, used for room names, name plates and dialog boxes.
- **Employees:** 32×44 sprites shown at 16×22 logical pixels. Each has a distinct hairstyle or hat, a role outfit and accessory (Penny's collar, Newton's glasses and lab coat, Scout's headset, Guardian's high-vis vest, Architect's hard hat and tool belt), and a face that blinks (not with reduced motion). They have a 6-step walk cycle (5 distinct poses), idle breathing and a soft floor shadow.
- **Rooms:** textured floors (carpet, tile, checker, parquet, grate), wall bands with windows on the outside wall, and doorways onto the halls. Top-wall doorways sit at the right end, clear of the room names.
- **Name plates:** rounded pills with the employee's colour. They never overlap: in a crowd, a plate shrinks to the employee's initial, and the selected or hovered employee wins the full name.
- **Speech:** rounded, shadowed dialog boxes with white text, at most 3 lines of 26 characters, with a coloured border for the message type.
- **Emergency stop:** a dimmed office with a pulsing red banner.

**Inspection:** click (or arrow-key to) an employee to see their activity, messages and evidence, then trace any message's reply thread.

**Progression:** levels by peak equity (Garage $100 → Penny Empire $1M) unlock furniture; levels are never lost. Achievements reward discipline: abstaining during outages, patience, Guardian's rejections, low drawdown and beating benchmarks. Nothing rewards trade count, and nothing inflates returns.

**Controls:** pause entries, emergency stop, release (type RESUME), new company (type NEW COMPANY; the old company is archived).

**Not yet built:** employee customization, purchasable furniture, multiple save slots in the UI, sound. (Pathfinding through doorways is built.) See BACKLOG.md.

## Office layout and office life (2026-12-13)

- **Floor plan:** a ring of hallways surrounds the **central conference room**. Every room has a door onto a hall, and no room opens into another. Routing uses only halls plus a route's own start and goal rooms, so nobody walks through someone else's office. `tests/test_office_paths.py` checks this for 1,089 routes.
- **Server room:** reached only along a long secure corridor behind a **badge-locked door**. Only Hex and Architect hold badges (`SERVER_KEYS`). The keypad light turns green and the door opens only while a badge holder stands at it. This is game logic for the picture, not a security control: the real controls are described in SECURITY-ARCHITECTURE.
- **Rooms:**
  - CEO office: aquarium and putting green.
  - Research lab: bookshelf and globe.
  - Mathematics: whiteboard and Newton's cradle.
  - Strategy: chess table, dartboard and bonsai.
  - Market intelligence: chart wall and radar.
  - Risk office: vault door and punching bag.
  - Trading floor: ticker, bell and basketball hoop.
  - Engineering: 3D printer, workbench and robot.
  - Server room: racks and drinks fridge.
  - Game room (was the break room): two arcade cabinets, a ping-pong table, a TV with bean bags, a vending machine and a couch.
- **Idle means a hobby:** an employee with no recorded work for 90 seconds, or who sends `IDLE`, goes to their hobby spot in their own room. Their hobby animates and a note floats up. After 3 minutes of idleness they take a 60-second game break in the game room, then return to the hobby. Any real message sends them straight back to work. The inspector says "Idle: …".
- **Mood:** ♥ means happy. **!** means the latest staff meeting recorded something this employee needs from the owner; Oracle and Newton show it until research is enabled and a calibrated probability model exists. Mood is read from real meeting reports and is never invented.
