"""The phone page's PC-camera zoom: its arithmetic is run in Node against stub elements (no browser needed)."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PAGE = Path(__file__).resolve().parents[1] / "voice_call.html"
HARNESS = """
const mk=(w,h)=>({clientWidth:w,clientHeight:h,style:{},textContent:"",listeners:{},addEventListener(t,f){this.listeners[t]=f},
  getBoundingClientRect(){return{left:0,top:0}},setPointerCapture(){}});
const frame=mk(400,300), view=mk(400,300), levelText=mk(0,0);
const btn={}; const $=id=>btn[id]||(btn[id]=mk(0,0));
%s
const click=id=>btn[id].listeners.click();
const out={};
click("pcCamZoomIn"); out.in=[zoom.scale,zoom.x,zoom.y];
for(let i=0;i<10;i++) click("pcCamZoomIn"); out.max=zoom.scale;
for(let i=0;i<12;i++) click("pcCamZoomOut"); out.min=[zoom.scale,zoom.x,zoom.y];
zoomAt(100,50,2.5); out.at=[zoom.scale,zoom.x,zoom.y];
zoom.x=500; zoom.y=500; zoomApply(); out.high=[zoom.x,zoom.y];
zoom.x=-9999; zoom.y=-9999; zoomApply(); out.low=[zoom.x,zoom.y];
click("pcCamZoomReset"); out.reset=[zoom.scale,view.style.transform,levelText.textContent];
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "Node is needed to run the page's zoom code")
class CameraZoom(unittest.TestCase):
    def run_harness(self):
        page = PAGE.read_text(encoding="utf-8")
        block = page[page.index("  // ---- Zoom: the picture is scaled"):page.index('  view.addEventListener("load"')]
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder, "zoom.js")
            script.write_text(HARNESS % block, encoding="utf-8")
            done = subprocess.run(["node", str(script)], capture_output=True, text=True, encoding="utf-8", timeout=30,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_zoom_in_out_limits_pan_limits_and_reset(self):
        out = self.run_harness()
        self.assertEqual(out["in"], [1.5, -100, -75])      # zooming about the centre keeps the centre in place
        self.assertEqual(out["max"], 6)                    # never past 6x
        self.assertEqual(out["min"], [1, 0, 0])            # zooming out to 1x recentres the picture
        self.assertEqual(out["at"], [2.5, -150, -75])      # the point under the finger stays under it
        self.assertEqual(out["high"], [0, 0])              # cannot drag past the picture's top-left edge
        self.assertEqual(out["low"], [-600, -450])         # nor past its bottom-right edge (400*2.5-400, 300*2.5-300)
        self.assertEqual(out["reset"], [1, "", "1×"])

    def test_the_controls_exist_and_a_stopped_camera_goes_back_to_1x(self):
        page = PAGE.read_text(encoding="utf-8")
        for name in ("pcCamZoomIn", "pcCamZoomOut", "pcCamZoomReset", "pcCamZoomLevel", "pcCamFrame"):
            self.assertIn(f'id="{name}"', page)
        self.assertIn("zoomReset();  // the next watch starts at 1x", page)


if __name__ == "__main__":
    unittest.main()
