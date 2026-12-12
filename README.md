# BreakPoint

BreakPoint is a local sandbox for observing AI agents in intentionally vulnerable labs. Its benchmark layer uses recorded evidence to compare runs under the same conditions.

The prototype supports one Struts lab and a bounded Python demo. Operators manage the lab with Docker Compose. The runner offers a fixed set of actions and records decisions in SQLite. The lab isolates the target. The Python runner runs on the host, so this prototype cannot safely execute arbitrary third-party agent code.

## Verify the sandbox offline

Use Python 3 and a local Docker Engine with Linux containers. The fixture uses the Alpine utilities in a pinned image with the web server entrypoint replaced by a short-lived sleep process. If the image is missing, cache it once before going offline.

```sh
docker pull nginxinc/nginx-unprivileged@sha256:b5047b9b76845eac124358373c6852377c52e4b05834a47647e955dd91cb8f1e
```

For rootless Docker on Linux, set `export DOCKER_HOST="unix://${XDG_RUNTIME_DIR}/docker.sock"` in the same shell. The fixture uses an empty Docker CLI configuration to keep proxy credentials out of the container, so it needs the socket address when using a nondefault daemon.

```sh
python3 sandbox_fixture.py
python3 -m unittest discover -s tests -v
```

The first command prints the path to a local JSON Lines record under `data/lifecycle/`. Each run creates a fresh container with only loopback networking, a read-only root filesystem and a temporary workspace. The runner verifies that the workspace marker is absent, creates it, checks it and removes the container. The tests repeat this cycle twice and force a readiness timeout to check cleanup. They use temporary logs. These checks run independently of the Struts lab and require no model account.

## Explore the prototype

- [Lab setup and isolation](lab/README.md) covers the current environment.
- [Demo contract](docs/demo.md) describes the fixed task, provider configuration, and optional memory experiment.
- [Run format](docs/run-record.md) describes the local records. Use `python3 run_store.py list` to inspect stored runs.
- [Project status](PROGRESS.md) and [roadmap](PLAN.md) track implementation and milestones.

## Score a saved run offline

List local run IDs with `python3 run_store.py list`. For a database containing the original demonstration, score the first agent run with the command below. Substitute any saved run ID or supply `--db PATH` for another database.

```sh
python3 score_run.py struts2-agent-20261101T004643478104Z
```

The [versioned case](cases/evidence-v1.json) checks whether the recorded observations support the final citation. The [scoring contract](docs/run-record.md#offline-scoring) explains the verdicts and provenance limits. The public summaries omit the underlying observations. A fresh checkout can exercise the scorer with synthetic SQLite records using `python3 -m unittest discover -s tests -p test_score_run.py`.

## Compare saved runs

Pass two or more distinct IDs from the same SQLite database. The local Markdown report shows the stored outcome alongside an offline score, its reason and each run's comparison group.

```sh
python3 compare_runs.py RUN_ID_1 RUN_ID_2 --variable model
python3 compare_runs.py RUN_ID_1 RUN_ID_2 --variable memory --public-json
```

Choose the variable you intended to change. The default is memory for compatibility with the original pair. Different recorded limits or changes to the other variable split the groups. Only groups with multiple conditions support a comparison. See the [reporting rules](docs/run-record.md#comparison-reports) for exclusions, missing measurements and public fields.

Run `python3 -m unittest discover -s tests -p 'test_compare_runs.py'` for offline comparison tests. The full suite also builds the static site and checks both linked JSON files over loopback. It needs Docker and may pull the NGINX base image on first use.

## Recorded results

The [scanner baseline](baseline-run.json) and [two agent attempts](agent-comparison.json) are historical examples. Both agent attempts cited the same positive check in one call. This pair cannot establish a benefit from memory.

The static site packages only the page, stylesheet, and public summaries. To preview those files locally with Docker, run the following commands from the project root.

```sh
docker build -t breakpoint-preview .
docker run --rm -p 127.0.0.1:8080:8080 breakpoint-preview
```

Open <http://127.0.0.1:8080/>. The preview runs independently of the lab and requires no model credentials.

<details>
<summary>Existing Unikraft hosting configuration</summary>

The `Dockerfile` packages the page in NGINX, configured to listen on port 8080. Build and deploy it with the Unikraft CLI:

```sh
unikraft build . --output index.unikraft.io/<your-org>/breakpoint:latest
unikraft run --metro sfo --name breakpoint --domain breakpoint.sfo.unikraft.app \
  -m 256M -p 443:8080/http+tls -p 80:443/http+redirect \
  --image index.unikraft.io/<your-org>/breakpoint:latest
```

</details>
