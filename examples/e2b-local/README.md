# Local E2B sandbox example

Runs a project's checks in sandboxes on your own machine with [E2B Embed](https://github.com/e2b-dev/runtime/tree/main/embed/compose). It shows what the [inner loop design](../../docs/CI_AND_INNER_LOOP_DESIGN.md) would do; Open Minion itself does not use E2B yet.

**Not run against an E2B server.** The SDK calls were checked against `e2b` 2.46.0, and the script's logic with a stand-in.

## You need

- Linux (x86-64 or arm64) with KVM: `/dev/kvm` and `/dev/net/tun`. Ubuntu 24.04 is recommended.
- Docker Engine 27+, Compose 2.24+, about 12 GB of RAM and 20 GB of disk.
- [uv](https://docs.astral.sh/uv/) and git.

macOS has no native way to run it. On an M3 or newer Mac with macOS 15 or newer, use a Linux VM with nested virtualization (Lima is one option), and run everything below inside the VM.

## 1. Start E2B

```bash
mkdir ~/e2b && cd ~/e2b
curl -fsSL --remote-name-all "https://raw.githubusercontent.com/e2b-dev/runtime/main/embed/compose/{compose.yaml,.env}"
docker compose up -d --wait
eval "$(docker compose exec ready cat /run/e2b/sdk.env)"   # sets the key and URLs
```

These commands are from E2B's README. They follow its `main` branch, so look at `compose.yaml` before running it. Keep the services off your network: one of the ports has no authentication.

## 2. Build the template and run the checks

In the same shell, from the Open Minion repository:

```bash
uv run examples/e2b-local/build_template.py
uv run examples/e2b-local/run.py
```

Expected:

```text
PASS  format
PASS  lint
PASS  unit
```

To see a failure, change `a + b` to `a * b` in `sample/calc.py`, **commit it**, and run again. Only committed files are sent.

## E2B cloud instead

Skip step 1 and set only the key, in a shell without `E2B_API_URL` and `E2B_SANDBOX_URL`:

```bash
export E2B_API_KEY=...
```

Your files are then sent to E2B.

## What keeps it safe

- Each step has a new sandbox, removed afterwards.
- No network inside it, and no key or token is passed in.
- Only the files committed at `HEAD` are copied.
