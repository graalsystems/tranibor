"""The browser a step declares starts as its sidecar renders it, and a step beside it drives it
(amendment of 2026-12-22 to ADR 0312 §2).

With Docker and Playwright's image at hand, the container `sandbox_services.sidecar` renders is started under
the pod's constraints: its user, a read-only root, every capability dropped, no privilege escalation, `/tmp`
its only writable place, and no network at all. A second container shares its network namespace, as the
runner shares the pod's: it serves a page on the loopback and drives the browser over the Chrome DevTools
Protocol with nothing but Node's own `fetch` and `WebSocket`, then saves a capture. Skipped without Docker or
without the image (it is 2.5 GB: `docker pull mcr.microsoft.com/playwright:v1.66.1-noble`). It proves the
image, the command and the loopback; it does not prove a cluster's admission, gVisor or the egress gate.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import pytest
from tranibor_core import sandbox_services

pytestmark = pytest.mark.integration

VERSION = "1.66.1"
REPOSITORY = "mcr.microsoft.com/playwright"
IMAGE = f"{REPOSITORY}:v{VERSION}-noble"

#: The step: a page on the loopback, then the browser told to open it, measured and captured over CDP.
STEP = r"""
const http = require('http'), fs = require('fs');
const page = `<!doctype html><meta name=viewport content="width=device-width">
<style>.wide{width:900px}</style><h1 id=t>Rendered</h1><p class=wide>wide</p>
<script>console.error('from the page')</script>`;
http.createServer((q, r) => { r.setHeader('content-type', 'text/html'); r.end(page); })
  .listen(8080, '127.0.0.1', async () => {
    const base = process.env.BROWSER_CDP_URL;
    const made = await fetch(`${base}/json/new?about:blank`, {method: 'PUT'});
    const ws = new WebSocket((await made.json()).webSocketDebuggerUrl);
    let id = 0; const waiting = new Map(); const errors = [];
    const send = (method, params = {}) => new Promise(ok => {
      waiting.set(++id, ok); ws.send(JSON.stringify({id, method, params}));
    });
    const value = async expression =>
      (await send('Runtime.evaluate', {expression, returnByValue: true})).result.value;
    ws.onmessage = e => {
      const m = JSON.parse(e.data);
      if (m.id && waiting.has(m.id)) waiting.get(m.id)(m.result || m.error);
      if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') {
        errors.push(m.params.args[0].value);
      }
    };
    ws.onopen = async () => {
      await send('Runtime.enable');
      const phone = {width: 390, height: 800, deviceScaleFactor: 1, mobile: false};
      await send('Emulation.setDeviceMetricsOverride', phone);
      await send('Page.navigate', {url: 'http://127.0.0.1:8080/'});
      await new Promise(ok => setTimeout(ok, 1500));
      const title = await value("document.getElementById('t').textContent");
      const overflow = await value('document.documentElement.scrollWidth > innerWidth');
      const shot = await send('Page.captureScreenshot', {format: 'png'});
      fs.writeFileSync('/out/phone.png', Buffer.from(shot.data, 'base64'));
      let outside = 'reached';
      try {
        await fetch('https://example.com', {signal: AbortSignal.timeout(5000)});
      } catch {
        outside = 'refused';
      }
      console.log(JSON.stringify({title, overflow, errors, outside}));
      process.exit(0);
    };
  });
"""


def _docker_has_the_image() -> bool:
    if shutil.which("docker") is None:
        return False
    found = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, check=False)
    return found.returncode == 0


@pytest.mark.skipif(not _docker_has_the_image(), reason=f"Docker or {IMAGE} absent")
def test_a_step_drives_the_sidecar_s_browser_on_the_loopback(tmp_path: Path) -> None:
    (service,), missing = sandbox_services.offered([f"playwright:{VERSION}"], {"playwright": REPOSITORY})
    assert missing == [] and service.image == IMAGE
    container, _ = sandbox_services.sidecar(service)
    context = container["securityContext"]
    name = f"tranibor-browser-{uuid.uuid4().hex[:8]}"
    run = ["docker", "run", "-d", "--name", name, "--network", "none", "--read-only"]
    run += ["--user", f"{context['runAsUser']}:{context['runAsGroup']}", "--cap-drop", "ALL"]
    run += ["--security-opt", "no-new-privileges", "--memory", "1536m"]
    for mount in container["volumeMounts"]:
        run += ["--tmpfs", f"{mount['mountPath']}:rw,size=1g,mode=1777"]
    for entry in container["env"]:
        run += ["-e", f"{entry['name']}={entry['value']}"]
    subprocess.run([*run, container["image"], *container["args"]], check=True, capture_output=True)
    try:
        probe = container["startupProbe"]["exec"]["command"]
        for _ in range(60):
            answered = subprocess.run(["docker", "exec", name, *probe], capture_output=True, check=False)
            if answered.returncode == 0:
                break
            time.sleep(1)
        else:
            logs = subprocess.run(["docker", "logs", name], capture_output=True, text=True, check=False)
            pytest.fail(f"the browser never answered its probe: {logs.stderr[-1500:]}")
        (tmp_path / "out").mkdir()
        (tmp_path / "out").chmod(0o777)
        env = sandbox_services.step_environment([service])
        step = ["docker", "run", "--rm", "--network", f"container:{name}", "-v", f"{tmp_path / 'out'}:/out"]
        step += [arg for key, value in env.items() for arg in ("-e", f"{key}={value}")]
        done = subprocess.run(
            [*step, IMAGE, "node", "-e", STEP], capture_output=True, text=True, timeout=120, check=False
        )
        assert done.returncode == 0, done.stderr[-1500:]
        seen = json.loads(done.stdout.strip().splitlines()[-1])
        assert seen == {
            "title": "Rendered",
            "overflow": True,
            "errors": ["from the page"],
            "outside": "refused",
        }
        capture = (tmp_path / "out" / "phone.png").read_bytes()
        assert capture.startswith(b"\x89PNG") and len(capture) > 2000
        user = subprocess.run(
            ["docker", "exec", name, "id", "-u"], capture_output=True, text=True, check=True
        )
        assert user.stdout.strip() == "1001"
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)
