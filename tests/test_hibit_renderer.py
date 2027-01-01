"""Hi-bit office renderer (decision 0007): the art changes, the layout, cost policy and privacy do not."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
SCRIPT = HTML[HTML.index("<script>") + len("<script>"):HTML.rindex("</script>")]  # our own page, not filtering
NODE = shutil.which("node")


class HiBitRendererTests(unittest.TestCase):
    def test_buffer_is_twice_the_logical_layout(self):
        self.assertIn("const BW=960,BH=540,LS=2;", SCRIPT)
        self.assertIn("ctx.setTransform(LS,0,0,LS,0,0)", SCRIPT)
        self.assertIn('<canvas id="office" width="960" height="540"', HTML)
        # Rooms, routes and the scenery blit stay in 480x270 logical pixels.
        self.assertIn("// ---- office layout (480x270 logical pixels) ----", SCRIPT)
        self.assertIn("ctx.drawImage(scenery,0,0,480,270)", SCRIPT)

    def test_clicks_still_map_to_logical_coordinates(self):
        self.assertIn("(evt.clientX-r.left)*480/r.width", SCRIPT)
        self.assertIn("(evt.clientY-r.top)*270/r.height", SCRIPT)

    def test_frame_rate_policy_is_unchanged(self):
        self.assertIn("?33:125}", SCRIPT)  # ~30 FPS while moving, ~8 FPS idle
        self.assertIn("if(document.hidden)return;", SCRIPT)
        self.assertRegex(SCRIPT, r"Math\.floor\(t/125\)\;if\(baseKey!==bk\)")  # props composed at most 8x a second

    def test_every_employee_has_an_original_look(self):
        staff = re.findall(r"(\w+):\['", re.search(r"const STAFF=\{(.*?)\};", SCRIPT, re.S).group(1))
        look = re.findall(r"(\w+):\['#", re.search(r"const LOOK=\{(.*?)\};", SCRIPT, re.S).group(1))
        self.assertEqual(sorted(staff), sorted(look))
        styles = re.findall(r"'(\w+)'\]", re.search(r"const LOOK=\{(.*?)\};", SCRIPT, re.S).group(1))
        self.assertEqual(len(set(styles)), len(staff), "each employee has a distinct hair or hat style")
        for style in styles:
            self.assertIn(f"case '{style}':", SCRIPT)

    def test_art_is_drawn_in_code_with_no_downloaded_assets(self):
        for pattern in (r"new Image\(", r"\.png", r"\.webp", r"\.gif", r"url\(", r"fetch\([^)]*(img|sprite|font)", r"@font-face"):
            self.assertNotRegex(HTML, pattern)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_office_keeps_the_old_on_screen_size_at_every_pixel_ratio(self):
        # Same size as the NES renderer: whole 480-device-pixel steps, so every logical pixel is a whole number of
        # device pixels (review finding A: 960-px steps made the office a third smaller at 150% and 250% scaling).
        fit = re.search(r"function fit\(\)\{.*?schedule\(\)\}", SCRIPT, re.S).group(0)
        probe = "const BW=960,BH=540;let scale=1,lastFrame=0;const schedule=()=>{};" + fit + r"""
const cases = [[1,1132],[1.25,1132],[1.5,1132],[2,1132],[2.5,1132],[3,1132],[1,700],[1,300],[2,300]], out = [];
for (const [dpr, width] of cases) {
  globalThis.window = {devicePixelRatio: dpr};
  globalThis.canvas = {parentElement: {clientWidth: width + 8}, style: {}};
  globalThis.view = {};
  fit();
  out.push({dpr, width, px: canvas.width, h: canvas.height, css: parseFloat(canvas.style.width), scale});
}
console.log(JSON.stringify(out));
"""
        rows = json.loads(subprocess.run([NODE, "-e", probe], capture_output=True, text=True, check=True, timeout=30).stdout)
        for r in rows:
            old = max(1, int(max(240, r["width"]) * r["dpr"] // 480))  # the NES renderer's device-pixel scale
            with self.subTest(dpr=r["dpr"], width=r["width"]):
                self.assertEqual((r["px"], r["h"]), (480 * old, 270 * old))
                self.assertAlmostEqual(r["css"], 480 * old / r["dpr"])
                self.assertLessEqual(r["css"], max(480, r["width"]) + 1e-9)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_colour_helpers_are_pure_and_bounded(self):
        block = re.search(r"const shades=new Map\(\);.*?\n(?=function px\()", SCRIPT, re.S).group(0)
        probe = block + r"""
const out = {dark: shade('#ffffff', -1), light: shade('#000000', 1), same: shade('#336699', 0),
  cached: shade('#336699', -.3) === shade('#336699', -.3), size: shades.size,
  hashes: Array.from({length: 2000}, (_, i) => hsh(i % 97, i >> 3, i % 5))};
out.hashOk = out.hashes.every(v => v >= 0 && v < 1) && new Set(out.hashes.map(v => v.toFixed(6))).size > 1900;
out.stable = hsh(3, 4, 5) === hsh(3, 4, 5);
delete out.hashes;
console.log(JSON.stringify(out));
"""
        result = json.loads(subprocess.run([NODE, "-e", probe], capture_output=True, text=True, check=True, timeout=30).stdout)
        self.assertEqual(result["dark"], "#181224")
        self.assertEqual(result["light"], "#fffaf0")
        self.assertEqual(result["same"], "#336699")
        self.assertTrue(result["cached"])
        self.assertTrue(result["hashOk"])
        self.assertTrue(result["stable"])


if __name__ == "__main__":
    unittest.main()
