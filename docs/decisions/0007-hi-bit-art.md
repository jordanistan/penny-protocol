# 0007 Hi-bit pixel art for the office

Status: accepted (2027-01-01). It supersedes the NES-palette art direction in `GAME-DESIGN.md`. It keeps the dependency-free canvas of decision 0005.

**Context:** the owner found the NES look "too old school" and asked for a more modern video-game look for the office and the employees, without using much CPU or RAM. Of the options offered, the owner chose hi-bit pixel art.

**Decision:**
- Keep the 480×270 logical layout, so rooms, routing, hit boxes and their tests do not change.
- Draw into a 960×540 buffer with a 2× transform.
- All art is procedural and original: no image files, fonts or libraries are downloaded.
- Static work is cached: scenery, furniture shadows and lighting are rebuilt only when the company level or the time of day changes. Animated props are composed into a base image at most 8 times a second.
- The frame-rate policy is unchanged: about 30 FPS while someone moves, about 8 FPS otherwise, and stopped while the tab is hidden.

**Consequences:**
- The buffer has 4× the pixels, so each blit costs more.
- Measured in headless Chromium with software rendering (`docs/PERFORMANCE.md`), total renderer-process busy time rose by about 1 percentage point, both idle and walking. JS heap went from about 2.3 MB to 2.5–3.2 MB, and canvas memory rose by about 5–6 MB (larger buffer, scenery and base images).
- Going back to the old look means reverting `web/index.html`; no data is involved.
