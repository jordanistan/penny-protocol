"""Office routing: runs the pure <office-paths> block of web/index.html in Node."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

HARNESS = r"""
const results = {};
const desks = ROOMS.map(r => ({x: r.x + r.w/2 - 14 + 8, y: r.y + r.h/2 + 4 + 20, room: r.id}));
const roomOf = (x, y) => ROOMS.find(q => x >= q.x && x < q.x + q.w && y >= q.y && y < q.y + q.h);
let unreachable = [], wallCrossings = 0, segments = 0, worst = 0;
const t0 = Date.now();
for (const from of desks) for (const room of ROOMS) for (let slot = 0; slot < 8; slot++) {
  const s = spot(room.id, slot), goal = {x: s.x + 8, y: s.y + 20};
  const path = findPath(from, goal);
  if (!path) { unreachable.push([from.room, room.id, slot]); continue; }
  let p = from;
  for (const w of path) {
    segments++;
    const n = Math.ceil(Math.hypot(w.x - p.x, w.y - p.y));
    for (let k = 0; k <= n; k++) {
      const t = n ? k / n : 0;
      if (!WALK[cellAt(p.x + (w.x - p.x) * t, p.y + (w.y - p.y) * t)]) { wallCrossings++; break; }
    }
    p = w;
  }
  worst = Math.max(worst, path.length);
}
results.ms = Date.now() - t0;
results.unreachable = unreachable;
results.wallCrossings = wallCrossings;
results.segments = segments;
results.worstWaypoints = worst;
results.spotsOutside = [];
for (const room of ROOMS) for (let slot = 0; slot < 8; slot++) {
  const s = spot(room.id, slot), feet = {x: s.x + 8, y: s.y + 20};
  const inside = roomOf(feet.x, feet.y);
  if (!inside || inside.id !== room.id || s.x < 0 || s.x + 16 > 480 || s.y < 0 || s.y + 30 > 270 || s.y < room.y + 12 || s.y + 22 + 1 + 10 > room.y + room.h)
    results.spotsOutside.push([room.id, slot]);
}
const d = desks[0], sameRoom = findPath(d, {x: d.x + 20, y: d.y - 10});
results.sameRoomWaypoints = sameRoom.length;
results.doors = DOORS.length;
results.doorsOpen = DOORS.every(x => WALK[cellAt(x.x, x.y)]);
const r0 = ROOMS[0];
results.wallBlocked = !WALK[cellAt(r0.x + r0.w, r0.y + 10)];
console.log(JSON.stringify(results));
"""


def office_block():
    html = (ROOT / "web/index.html").read_text()
    rooms = re.search(r"const ROOMS=\[.*?\];\nconst R=[^\n]*\n", html, re.S).group(0)
    paths = re.search(r"// <office-paths>.*?// </office-paths>", html, re.S).group(0)
    return rooms + paths


@unittest.skipUnless(NODE, "node is not installed")
class OfficePathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        out = subprocess.run([NODE, "-e", office_block() + HARNESS], capture_output=True, text=True,
                             timeout=60, check=True).stdout
        cls.r = json.loads(out)

    def test_every_desk_reaches_every_room_spot(self):
        self.assertEqual(self.r["unreachable"], [])
        self.assertGreater(self.r["segments"], 0)

    def test_routes_never_cross_walls(self):
        self.assertEqual(self.r["wallCrossings"], 0)
        self.assertTrue(self.r["wallBlocked"])
        self.assertTrue(self.r["doorsOpen"])
        self.assertGreaterEqual(self.r["doors"], len(re.findall(r"\{id:'", (ROOT / "web/index.html").read_text())) - 1)

    def test_spots_stay_inside_their_rooms(self):
        self.assertEqual(self.r["spotsOutside"], [])

    def test_same_room_moves_are_direct_and_routing_is_cheap(self):
        self.assertEqual(self.r["sameRoomWaypoints"], 1)
        self.assertLessEqual(self.r["worstWaypoints"], 12)
        self.assertLess(self.r["ms"], 5000)  # 704 routes; generous bound for slow CI


if __name__ == "__main__":
    unittest.main()
