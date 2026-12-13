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
const grid = key => key ? WALK_KEY : WALK;
let unreachable = [], wallCrossings = 0, segments = 0, worst = 0, throughRooms = [];
// Walk a route at 1 px steps: never into a blocked cell, never into a room other than the start and the goal.
function check(from, path, goalRoom, key) {
  let p = from;
  for (const w of path) {
    segments++;
    const n = Math.ceil(Math.hypot(w.x - p.x, w.y - p.y));
    for (let k = 0; k <= n; k++) {
      const t = n ? k / n : 0, x = p.x + (w.x - p.x) * t, y = p.y + (w.y - p.y) * t;
      if (!grid(key)[cellAt(x, y)]) { wallCrossings++; return; }
      const a = areaAt(x, y);
      if (a && !a.hall && a.id !== from.room && a.id !== goalRoom) { throughRooms.push([from.room, goalRoom, a.id]); return; }
    }
    p = w;
  }
}
const t0 = Date.now();
for (const from of desks) for (const room of ROOMS) for (let slot = 0; slot < 9; slot++) {
  const key = from.room === 'server' || room.id === 'server';
  const s = spot(room.id, slot), goal = {x: s.x + 8, y: s.y + 20};
  const path = findPath(from, goal, key);
  if (!path) { unreachable.push([from.room, room.id, slot]); continue; }
  check(from, path, room.id, key);
  worst = Math.max(worst, path.length);
}
results.ms = Date.now() - t0;
results.lockedOut = desks.filter(d => d.room !== 'server').filter(d => findPath(d, {x: R.server.x + 60, y: R.server.y + 50}, false) !== null).map(d => d.room);
results.badgeIn = findPath(desks.find(d => d.room === 'eng'), {x: R.server.x + 60, y: R.server.y + 50}, true) !== null;
// Hobby spots (own room) and game-room spots must be inside their room and reachable from the employee's desk.
results.hobbyProblems = [];
for (const [name, [hx, hy]] of Object.entries(HOBBY)) {
  const room = R[STAFF[name][1]], feet = {x: room.x + hx + 8, y: room.y + hy + 20}, a = areaAt(feet.x, feet.y);
  const desk = desks.find(d => d.room === room.id), path = findPath(desk, feet, SERVER_KEYS.has(name));
  if (!a || a.id !== room.id || !path) results.hobbyProblems.push(name);
  for (const g of GAMES) {
    const gf = {x: R.break.x + g.x + 8, y: R.break.y + g.y + 20}, ga = areaAt(gf.x, gf.y);
    if (!ga || ga.id !== 'break' || !findPath(desk, gf, SERVER_KEYS.has(name))) results.hobbyProblems.push(name + ' to game');
  }
}
results.unreachable = unreachable;
results.wallCrossings = wallCrossings;
results.throughRooms = throughRooms.slice(0, 5);
results.segments = segments;
results.worstWaypoints = worst;
results.spotsOutside = [];
for (const room of ROOMS) for (let slot = 0; slot < 9; slot++) {
  const s = spot(room.id, slot), feet = {x: s.x + 8, y: s.y + 20};
  const inside = areaAt(feet.x, feet.y);
  if (!inside || inside.id !== room.id || s.x < 0 || s.x + 16 > 480 || s.y < 0 || s.y + 30 > 270 || s.y < room.y + 12 || s.y + 22 + 1 + 10 > room.y + room.h)
    results.spotsOutside.push([room.id, slot]);
}
const d = desks[0], sameRoom = findPath(d, {x: d.x + 20, y: d.y - 10});
results.sameRoomWaypoints = sameRoom.length;
results.doors = DOORS.length;
results.doorsOpen = DOORS.every(x => WALK_KEY[cellAt(x.x, x.y)] && (x.locked || WALK[cellAt(x.x, x.y)]));
results.lockedClosed = DOORS.filter(x => x.locked).every(x => !WALK[cellAt(x.x - 3, x.y)] || !WALK[cellAt(x.x + 3, x.y)]);
results.roomWallBlocked = !WALK[cellAt(R.ceo.x + R.ceo.w, R.ceo.y + 40)] && !WALK_KEY[cellAt(R.ceo.x + R.ceo.w, R.ceo.y + 40)];
console.log(JSON.stringify(results));
"""


def office_block():
    html = (ROOT / "web/index.html").read_text()
    rooms = re.search(r"const ROOMS=\[.*?\];\nconst R=[^\n]*\n", html, re.S).group(0)
    paths = re.search(r"// <office-paths>.*?// </office-paths>", html, re.S).group(0)
    staff = re.search(r"const STAFF=\{.*?\};", html, re.S).group(0)
    hobby = re.search(r"const HOBBY=\{.*?\};", html, re.S).group(0)
    games = re.search(r"const GAMES=\[.*?\}\)\);", html, re.S).group(0)
    return rooms + paths + "\n" + staff + "\n" + hobby + "\n" + games + "\n"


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

    def test_routes_never_cross_walls_or_other_rooms(self):
        # The conference room is central: everyone reaches it, and every room, by halls alone.
        self.assertEqual(self.r["wallCrossings"], 0)
        self.assertEqual(self.r["throughRooms"], [])
        self.assertTrue(self.r["roomWallBlocked"])
        self.assertTrue(self.r["doorsOpen"])

    def test_server_room_is_locked_to_badge_holders(self):
        self.assertEqual(self.r["lockedOut"], [])
        self.assertTrue(self.r["lockedClosed"])
        self.assertTrue(self.r["badgeIn"])

    def test_hobby_and_game_spots_are_reachable_in_place(self):
        self.assertEqual(self.r["hobbyProblems"], [])

    def test_spots_stay_inside_their_rooms(self):
        self.assertEqual(self.r["spotsOutside"], [])

    def test_same_room_moves_are_direct_and_routing_is_cheap(self):
        self.assertEqual(self.r["sameRoomWaypoints"], 1)
        self.assertLessEqual(self.r["worstWaypoints"], 14)
        self.assertLess(self.r["ms"], 5000)  # 1,089 routes; generous bound for slow CI

if __name__ == "__main__":
    unittest.main()
