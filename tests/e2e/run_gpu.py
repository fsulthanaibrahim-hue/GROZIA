"""Run an e2e script unchanged, but with Chromium using the machine's GPU (as real users' browsers do).
Headless Chromium otherwise renders WebGL in software, where GROZIA (correctly) shows the 2D robot."""
import runpy, sys
from playwright.sync_api._generated import BrowserType
GPU = ["--enable-gpu", "--use-angle=d3d11", "--ignore-gpu-blocklist"]
_orig = BrowserType.launch
def launch(self, *a, **kw):
    kw["args"] = list(kw.get("args") or []) + GPU
    return _orig(self, *a, **kw)
BrowserType.launch = launch
script = sys.argv[1]; sys.argv = sys.argv[1:]
runpy.run_path(script, run_name="__main__")
