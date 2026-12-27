# Plan: MVP with an ESP32 simulator in the loop

Status (2026-12-27): phases 0-2 and 4 are done. Phase 3, a live Minion run on the demo issue, is still to do. Section 8 records what was measured and where the build differs from this plan.

## 1. Goal

Minion takes an issue on an ESP32 project, changes the firmware, and opens a draft PR only after the firmware has **built and behaved correctly on a simulated ESP32**. The simulator is [Velxio](https://github.com/davidmonterocrespo24/velxio), run as a Docker container inside GitHub Actions. Nobody needs Docker or hardware on their own machine.

Out of scope: real hardware, flashing, timing or power accuracy, WiFi and Bluetooth, boards other than the classic ESP32.

## 2. How it fits the current MVP

Minion already treats a GitHub Actions workflow as its verifier, with the steps named in `.minion/config.yaml`. A firmware repository only needs different steps, so **the core loop should not change**.

```
issue -> Minion edits firmware -> push minion/<task> -> GitHub Actions
                                                        |- format   clang-format
                                                        |- unit     host tests of pure logic
                                                        |- build    Velxio compiles the sketch
                                                        `- sim      Velxio runs it, scenarios assert
          failed: the log tail goes back to the agent (at most 2 repairs)
          passed: draft PR
```

The Actions job starts Velxio and a small runner script drives it:

1. `POST /api/compile/start` with the sketch files and `esp32:esp32:esp32`, then poll `GET /api/compile/status/{job_id}`.
2. Open `ws /api/simulation/ws/{id}` and send `start_esp32` with the firmware and attached sensors.
3. Read `serial_output` and `gpio_change`; send `esp32_sensor_update`, `esp32_gpio_in` or `esp32_serial_input`.
4. Check each expectation against a deadline. On failure, print the step, the last serial lines and the pin changes.

The runner is our own code. No Velxio source is copied into this repository.

## 3. The demo: a temperature alarm

ESP32 DevKit, DHT22 on GPIO4, alarm LED on GPIO2.

- **Starting firmware:** LED on above 30.0 C, off otherwise; prints each reading.
- **Demo issue:** "The alarm flickers near 30 C. Add hysteresis: on above 30 C, off only below 28 C."
- **Why this one:** it compiles and looks right either way. Only changing the sensor value and watching the LED shows the difference.

A scenario is data, so the agent can add one:

```yaml
name: stays on inside the hysteresis band
sensors: [{type: dht22, pin: 4, temperature: 25}]
steps:
  - expect_serial: "Temp: 25"
  - set_sensor: {pin: 4, temperature: 31}
  - expect_gpio: {pin: 2, state: 1, within_s: 10}
  - set_sensor: {pin: 4, temperature: 29}
  - expect_gpio_stays: {pin: 2, state: 1, for_s: 5}
```

The exact message fields are confirmed in phase 0.

Demo layout (its own repository, [open-minion-demo](https://github.com/jacktang/open-minion-demo)):

```
firmware/firmware.ino, alarm.h      sketch and pure logic
tests/unit/                         host tests
tests/scenarios/                    the agent may add these; flagged in the PR
.minion/config.yaml                 required_steps: [format, unit, build, sim]
.minion/sim/                        runner, its tests, smoke scenarios; the agent cannot edit
.github/workflows/minion-verify.yml the agent cannot edit
AGENTS.md                           tells the agent the scenario format
```

Minion already refuses changes under `.minion/` and `.github/`, and flags changes under `tests/`. The baseline runs only scenarios that pass today; the agent adds the hysteresis scenario with its fix.

## 4. Phases

Time estimates are for my own build work and exclude waiting on Actions runs and your review.

| Phase | Work | Done when | Estimate |
|---|---|---|---|
| 0. Spike | A throwaway workflow on this branch: pull the image, compile and run a blink sketch with a DHT22 | Serial and GPIO events arrive on a GitHub runner; image size, compile time cold and cached are recorded | 30 min |
| 1. Runner | `run.py`, scenario format, clear failure logs, unit tests against a fake server | A passing and a deliberately broken scenario behave as expected in Actions | 30 min |
| 2. Demo repo | Firmware, host tests, scenarios, workflow, `AGENTS.md`; ccache kept with `actions/cache`; image pinned by digest | Baseline is green on the demo repository | 30 min |
| 3. Live loop | Run Minion on the demo issue with a real model | A draft PR with all four steps green; one forced failure shows the repair loop | 15 min plus your runs |
| 4. Docs | README section, DESIGN note on simulator verification | You can repeat the demo from the README | 15 min |

Phase 0 decides whether to continue. It has to run in Actions: the environment this plan was written in cannot reach the container registry, so **the image has not been pulled or run**.

## 5. Risks

| Risk | What to do |
|---|---|
| Compiles are slow (Velxio's notes say about 5-7 min cold, 5-30 s warm on their hardware) and each repair repeats them | Cache ccache and the build directory; raise `max_minutes` for the demo repo from 45 if needed; job timeout above the measured worst case |
| The image is large because it carries the ESP-IDF toolchains | Measure the pull in phase 0; if too slow, compile with `arduino-cli` or ESP-IDF outside the container and use Velxio only to run |
| `:master` moves under us | Pin by digest |
| Simulation timing varies on shared runners | Wait for events with generous deadlines; never assert exact timing |
| The simulator differs from real silicon | The PR says "simulated"; hardware testing stays with a person |
| Firmware could print the expected text without doing the work | Assert on pins after changing inputs; a person reviews the draft PR |

## 6. Licensing (check before using this beyond a demo)

Velxio is AGPLv3 with a paid commercial option. Its own licence table says an internal company tool whose source is not shared needs the commercial licence. The QEMU libraries in the image are GPL-2.0. Running the unmodified image from a public demo repository looks like the free case, but this is not legal advice; ask the author or a lawyer before company use.

## 7. Needed from you

1. Create an empty public repository, for example `jacktang/open-minion-esp32-demo`, give the Minion token the same permissions on it, and enable Actions. Needed from phase 2.
2. Agree on the temperature alarm, or name another demo.

## 8. Results (2026-12-27)

Demo repository: [jacktang/open-minion-demo](https://github.com/jacktang/open-minion-demo). The firmware, the runner and the runner's tests live only there, and it passed on GitHub-hosted runners.

Changes from the plan above:

- **Sensor:** a TMP36 analog sensor on GPIO34 instead of a DHT22. It needs no Arduino library, and scenarios drive it with `set_adc`.
- **Startup:** the workflow runs only Velxio's backend. The image's entrypoint first downloads AVR and RP2040 cores, which this demo does not use.
- **Limits:** the default 45 minutes is enough.

Measured (single runs, so expect variation):

| What | Time or size |
|---|---|
| Image | 1.6 GB, pulled in 39 s |
| Compile, empty cache | 164 s and 267 s in two runs |
| Compile, cached, after editing `alarm.h` | 4 s |
| Whole job, cached | under 2 minutes |

The check was tried both ways on a temporary branch: with the hysteresis scenario added, the original firmware failed in `sim` (the LED went off at 29 C), and the corrected firmware passed.

Not tested: a live Minion run with a real model, so also not the repair loop on this repository.
