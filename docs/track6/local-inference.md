# Local inference

Track 6 runs its language and embedding models on this machine, with Ollama. This page
covers how the models get here, how the agents call them, and how we check that nothing
leaves the machine. Module 1 of the deck is done when a crew answers on the local model
with the network off (M1). `make agents-smoke` is that crew, and `make offline-drill`
runs it with the network off.

## What runs where

| Service | What it does | Network | Kind |
|---|---|---|---|
| `ollama-pull` | Ollama image. Downloads the pinned models into the `ollama-models` volume and checks each digest. If they are already there, it does not touch the network. | `egress` | init |
| `ollama` | The chat and embedding server, 16384-token context. Reads the models read-only, publishes no port. | `airgap` | stays up |
| `agents` | The report worker (`python -m agents.worker`, [worker.md](worker.md)): it takes runs from the queue and writes reports. The image's own command is still the self-check (`python -m agents`: the stack imports with the guard on), which CI runs. `make agents-smoke` and `make agents-bench` run in this service after starting `ollama` (and `ollama-pull` before it): they need neither the database nor the corpus. | `airgap` | stays up, health check |
| `db`, `api` | As before. They also join `airgap`, so Track 6 reaches them with no route out. | `default`, `airgap` | existing |

- `airgap` is `internal: true`: it has no route beyond this machine.
- `egress` reaches the internet and nothing of this stack: no database, API or Ollama.
  Only downloaders join it, and they get no database credentials, tokens or deeds.
- `default` serves V1 as before.

The order is `ollama-pull` → `ollama` (healthy) → `agents`, with the corpus services in
between ([corpus.md](corpus.md)). `api`, `bff` and `web` depend on none of them, and a
Track 6 init service that is not ready (offline, a model or file missing) exits 0, so V1
starts without Track 6.

## The models

| Tag | Role | Size | Use |
|---|---|---|---|
| `gemma4:12b-it-qat` | chat | 7.2 GB | the default: writes the reports |
| `qwen3.5:9b-q4_K_M` | chat | 6.6 GB | for a machine with less than 24 GB of memory |
| `qwen3.5:4b-q4_K_M` | chat | 3.3 GB | quick development runs; it names sections that are not candidates, which the guardrails refuse |
| `qwen3-embedding:0.6b` | embedding | 0.6 GB | every embedding, 1024 dimensions |

The report model was chosen by the matcher's accuracy (`make eval-matcher`, bench part 2;
see [evaluation.md](evaluation.md#matcher-accuracy-per-model)). On the golden set
gemma4:12b-it-qat named a wrong section half as often as qwen3.5:9b-q4_K_M, at about a
third more time per call and 16 GB for Ollama instead of 12.

Each tag is pinned in [`apps/agents/agents/models.json`](../../apps/agents/agents/models.json)
with its role and the sha256 of its manifest, which is also the digest Ollama's
`/api/tags` reports. A tag that moves on the registry fails the download instead of
changing the model under us.

To run another model, set `AGENTS_LLM_MODEL` (or `AGENTS_EMBED_MODEL`) in `.env` to a
pinned tag of that role. To add a model, pin it first: its manifest digest goes into
`models.json`, in a commit of its own. Settings refuse tags that end in `-cloud`, which
Ollama would send to ollama.com.

## Getting the models: `make models-pull`

The first `docker compose up` downloads the default models, about 4 GB, on top of the
images. For each wanted tag `ollama-pull`
([`docker/ollama/pull-models.sh`](../../docker/ollama/pull-models.sh)):

1. reads the manifest on the volume. If it and every blob it names are there, and the
   manifest's sha256 matches the pin, the model is present and the network is not used;
2. otherwise pulls the tag and checks the digest of what arrived.

When a model cannot be had, because the machine is offline or the tag moved, the service
logs `setup incomplete: …`, writes the same line to `.pull-status` in the volume, and
still exits 0. `up` then starts everything else, and the preflight check (below) names the
missing model.

`make models-pull` runs the same script with `PULL_STRICT=1`, so a missing model fails
the command. It stops `ollama` while it runs, so only one server writes the volume, and
starts it again after. `make models-pull MODELS="qwen3.5:9b-q4_K_M gemma4:12b-it-qat"`
adds the bench candidates, about 14 GB more.

Both Ollama services run with `OLLAMA_NOPRUNE=1`. Without it, a server deletes at start
any blob it does not know, including another process's unfinished download (ollama#19337).
So nothing removes an old model by itself. To delete one, run `ollama rm` in a container
that mounts the volume writable, with `ollama` stopped:

```sh
docker compose stop ollama
docker compose run --rm --no-deps --entrypoint bash ollama-pull -c \
  'ollama serve >/dev/null 2>&1 & sleep 5; ollama rm gemma4:12b-it-qat'
docker compose start ollama
```

Removing the whole `ollama-models` volume also works, and costs the next `up` the
download.

## How the agents call a model

[`apps/agents/agents/llm.py`](../../apps/agents/agents/llm.py) builds every model, agent and
crew. Code outside it never constructs `LLM`, `Agent` or `Crew` itself.

The provider is CrewAI's native `ollama/<tag>`. In CrewAI 1.15.51 that is its
OpenAI-compatible client: the `openai` SDK posts to Ollama's `/v1/chat/completions` with
the placeholder key `ollama`. The deck's Path B (`openai/<tag>` with `/v1`) would send the
same request, so there is no fallback to switch to. Path A needs LiteLLM, which is not
installed.

| Setting | Value | Why |
|---|---|---|
| `base_url` | `AGENTS_OLLAMA_URL`, always passed | `/v1` is appended. No default host is ever used. |
| `reasoning_effort` | `"none"` | The only switch that turns thinking off over `/v1`. Thinking costs CPU minutes per call. |
| `context_window_size` | 16384 | `/v1` cannot send `num_ctx`, so the server's `OLLAMA_CONTEXT_LENGTH` decides. CrewAI budgets the prompt by this number, so the two must be equal. |
| `temperature`, `seed` | 0.1, one seed per run | Repeatable enough to compare runs. The seed is recorded with the report. |
| `presence_penalty` | 0 | The qwen3.5 default is 1.5, which penalises reusing words. Evidence quotes a section word for word. |
| `max_tokens` | 1024 | A finding is short. The cap bounds a runaway answer. |
| `timeout` | `AGENTS_LLM_TIMEOUT`, 300 s | `make agents-bench` measures what this machine needs. |
| `max_retries` | 0 | The caller decides about retries. CrewAI's defaults multiply into several hidden calls. |
| `stream` | off | One answer per call. |

Agents get `max_iter=2`, `max_retry_limit=0`, no tools and no delegation. Crews are
sequential, with memory, knowledge, planning and tracing off.

Structured answers use `output_pydantic` on the task. CrewAI turns the model into a
strict JSON schema, and Ollama constrains the answer to it. A field typed `X | None`
keeps `null` in that schema, so "no section applies" is an answer, not a parse failure.
Two other ways look similar and are refused: `LLM(response_format=...)` drops `null`
from the schema, and `output_json` goes through instructor, which calls the model in tool
mode and loses the temperature and the seed.

A call fails, once and loudly, when:

- Ollama answers 400. For the pinned models that is a prompt longer than the context:
  they cannot shift the context, so Ollama refuses the prompt instead of cutting it.
- The answer stops on `length`, the token cap. A cut answer is never parsed.

The factory checks what it built and raises `LocalOnlyError` on any problem:
`llm_problems`, `agent_problems` and `crew_problems` reject a model built another way or
with extra parameters (which `/v1` ignores or refuses), tools, delegation, retries,
memory, knowledge, planning, reasoning, code execution, a manager or function-calling
model, a process other than sequential, and `output_json`. The tests build each of
those and expect the check to name it.

Every crew also names an embedder: Ollama, the configured embedding model and the stack's
URL. With memory and knowledge off, CrewAI never builds it, and building it would need
`chromadb`, which is not installed. It is a tripwire: if a later change turns memory on,
the crew fails at once instead of falling back to OpenAI's embedder.

## Embeddings

[`apps/agents/agents/embed.py`](../../apps/agents/agents/embed.py) calls Ollama's native
`/api/embed` itself. CrewAI's embedder plays no part in retrieval.

- `qwen3-embedding:0.6b`, 1024 numbers per text. The client checks the count of vectors,
  their length, and that every number is finite.
- `truncate: false`: a text longer than the context is refused with a 400, not cut.
- Each request runs with a 2048-token context. Without it, the embedder inherits the
  server's 16384 and holds a much larger cache for nothing. Chunks are 512 tokens
  (`feat/corpus-loader`).
- A query gets the model's instruction prefix (`Instruct: …` then `Query:…`); a document
  gets none.

## Staying local

Three layers:

1. **The network.** `ollama`, `corpus-load` and `agents` are only on `airgap`. The
   downloaders (`ollama-pull`, `agents-setup`) are only on `egress`, which cannot see the
   database or the API.
2. **The guard.** [`apps/agents/agents/local_only.py`](../../apps/agents/agents/local_only.py)
   is installed when the `agents` package is imported, before CrewAI. It switches
   telemetry, tracing and version checks off through the environment, removes proxy
   variables, refuses hosted credentials, and installs an audit hook. A connection to
   anything but `localhost`, `ollama`, `db`, `api`, loopback or an address those names
   resolved to raises, and the log says `LOCAL-ONLY BLOCKED` with the caller.
3. **Ollama.** `OLLAMA_NO_CLOUD=1` on both Ollama services: no cloud models and no web
   search, so no prompt goes to ollama.com.

## Checks

**Preflight** (`docker compose up -d --wait ollama`, then
`docker compose run --rm --no-deps agents python -m agents.preflight`) answers "can
the agents run now?" Ollama answers and is at least 0.31.2 (the release that fixed a JSON
schema with thinking off). Each configured model is pinned with the right role and is on
disk with the pinned digest. It prints `preflight: ready (…)`, or
`preflight: setup incomplete:` and each problem as a code, a detail and what to run.

**`make agents-smoke`** is M1. It prints each step with its time and stops at the first
failure:

| Step | Passes when |
|---|---|
| `preflight` | as above |
| `wire` | one request shaped exactly as CrewAI sends it, with a prompt that tempts the model into prose, ends on `stop`, carries no thinking, and fits the schema |
| `crew` | a one-agent crew from the factory returns a parsed answer (`result.pydantic` is set) |
| `embeddings` | a document and a query come back as two vectors of 1024 numbers |
| `context` | `/api/ps` shows 16384 tokens for the chat model and 2048 for the embedder |

**`make agents-bench`** is bench part 1 (D6): what one chat call costs on this machine.
For each model and thread count it sends the same made-up prompt of about 2,500 tokens
(five candidate sections and a violation) with the production options, and reports
seconds per call without the model load, prompt and output tokens per second, and the
parse rate. Each call's first line names its run, so no call reuses another's prompt
cache. The first call per thread count is a warm-up and is not counted. Each model is
unloaded before the next, so two large models never share memory. It goes to Ollama's
native `/api/chat`, because only that route accepts `num_thread`. Run it alone on the
machine, plugged in; `systemd-inhibit` keeps the laptop awake. `ARGS` passes `--models`,
`--threads`, `--runs` and `--timeout`. Its `bench-json:` lines are the numbers
`evaluation.md` reports.

**`make offline-check`** reads the logs of `ollama-pull`, `ollama`, `agents-setup`,
`corpus-load` and `agents`, and any transcript named in `FILES`, and fails on any of:

- `LOCAL-ONLY BLOCKED`, the guard's refusal;
- a 400 from Ollama on a chat or embedding route, in its request log;
- `truncating input`, which Ollama logs when it cuts a prompt. No pinned model does
  that; the pattern is there for a model that would.

The plan first said to grep for `truncating input prompt` alone. For the pinned models
Ollama never writes that line, so the 400 is the check that matters.

Then it checks the networks: the downloaders (`ollama-pull`, `agents-setup`) must fail to
resolve `db`, and a container on `airgap` must fail to connect outside, without the
guard's help. Last, a control proves
the check can fail: a throwaway agents container makes one connection that the guard
refuses, a 400 line and a truncation line in Ollama's format are added, and each pattern
must match its line.

## Threads and memory

Ollama has no `OLLAMA_NUM_THREAD` variable. With no setting it chooses the thread count
itself. The bench tries 6, 8 and 14 threads per request against that default. llama.cpp's
`LLAMA_ARG_THREADS` might set it for the whole server, but that is not verified for
Ollama's runner, and an empty value breaks it, so compose does not set it. If a fixed
count wins clearly, the bench results say how to set it.

- `OLLAMA_NUM_PARALLEL=1`: one request at a time. A second one waits.
- `OLLAMA_MAX_LOADED_MODELS=2`: the chat model and the embedder stay loaded together.
- `OLLAMA_KEEP_ALIVE=30m`: a model stays loaded for 30 minutes after its last call.
- `LLAMA_ARG_CACHE_RAM=0`: the runner keeps no past prompts in RAM. llama.cpp's default,
  up to 8192 MiB on top of the model, took gemma4's runner past the 16 GB cap in long
  runs. Ollama's runner reads this llama.cpp variable from Ollama's environment; the
  measurement shows it took effect
  ([evaluation.md](evaluation.md#the-runners-prompt-cache)).
- `mem_limit`: `ollama` 16 GB (`OLLAMA_MEM_LIMIT`), for the report model, its
  16384-token cache and the embedder. gemma4:12b-it-qat's runner grew past 12 GB in the
  matcher eval and was killed there; that growth was the prompt cache, now off. qwen3.5:9b-q4_K_M fits in 12 GB; `agents` 2 GB (`AGENTS_MEM_LIMIT`); `corpus-load`
  6 GB (`CORPUS_MEM_LIMIT`), for Docling; `ollama-pull` and `agents-setup` 1 GB. Ollama
  does not check, on a CPU, that a second model fits, so the limit must hold both.
  corpus-load's peak was measured converting the four PDFs (about 3.7 GiB,
  [corpus.md](corpus.md)). The peak of each service, in its container, is measured in
  the verification phase and recorded in `evaluation.md`.

## Offline

Three levels, each repeatable:

1. **Docker.** [`compose.offline.yaml`](../../compose.offline.yaml) makes `default` and
   `egress` internal too. It shows the stack starts with no route out, but not that the
   machine could build or pull without one.

   ```sh
   docker compose down
   docker compose -f compose.yaml -f compose.override.yaml -f compose.offline.yaml \
     up -d --no-build --pull never
   ```

2. **The network off.** `make offline-drill`
   ([`scripts/offline-drill.sh`](../../scripts/offline-drill.sh)) takes the machine off the
   internet for at most 15 minutes. It disconnects the uplinks with `nmcli device
   disconnect` (the ethernet, Wi-Fi and mobile devices that are connected) and keeps the
   others from connecting meanwhile. It does not use `nmcli networking off`: that also takes
   the addresses off Docker's bridges, `docker0` included, and only a restart of Docker
   gives them back (the second drill window found this). A `systemd-run --user` timer
   reconnects at the deadline even if the script dies. It refuses to start unless an
   outside probe works first, and unless every image is on this machine. Still online,
   it loads the corpus (`corpus-load --strict`): `up` waits for `corpus-load`, and a first
   load would take most of the window. Offline, it records `ip route` (no default route may
   be left) and a failed probe, starts the stack with `make up-offline`'s flags (no build,
   no pull), waits for `ollama`, records each service's state and each init service's exit
   code, runs the smoke test and `offline-check`, and checks that the machine is still
   offline. Then it reconnects and checks that this machine reaches the API on its
   published port. The transcript goes to `docs/track6/evidence/offline-<UTC time>.log`,
   with the values of secret keys from `.env` masked. Announce it first: the machine is
   offline for the whole window.
3. **The cable.** A walk-through, after `build/compose-up`: a plain `docker compose up`
   with the cable out, then a report generated and approved in the UI
   ([demo-script.md](demo-script.md), step 6).

What the airgap does not cover: `db` is on `airgap` and on `default`, which has a route
out (it must, for 5432 to be published on loopback), and `agents` and `corpus-load` log
in as the database superuser. So code that ran in either container could have Postgres
send data out (`COPY … TO PROGRAM`). The guard and the networks stop the libraries from
reaching out by themselves; they do not stop an attacker who already runs code there. A
database role without superuser rights for both is the fix, outside this track
([handover.md](handover.md)).

## GPU

[`compose.gpu.yaml`](../../compose.gpu.yaml) gives `ollama` every NVIDIA GPU. It is
untested, and needs the NVIDIA Container Toolkit on the host. To use it, put this line in
`.env`:

```sh
COMPOSE_FILE=compose.yaml:compose.override.yaml:compose.gpu.yaml
```

## A shared GPU host

One machine with a GPU can serve the models to every stack on the LAN. **Untested on a
GPU**: the project had none. The setup was run on a CPU, as both sides on one machine
([evaluation.md](evaluation.md#shared-gpu-host-simulated-on-a-cpu)).

**On the GPU machine**, [`deploy/gpu-host`](../../deploy/gpu-host/compose.yaml) runs:

- `ollama-pull`: the stack's own script and `models.json`, so the same models arrive,
  checked by digest. It is the only service with a route to the internet.
- `ollama`: the GPU, two requests at once, up to three models loaded. Its only network
  is internal, and it has no published port.
- `gateway`: Caddy, the only way in. It serves HTTPS with a certificate from its own CA,
  on the LAN address only, and refuses:
  - a request without the bearer token (401);
  - any path but the inference API (403), so no stack can pull, delete or create a
    model there.

```sh
cd deploy/gpu-host
cp env.example .env        # GPU_HOST_NAME, GPU_HOST_BIND, OLLAMA_REMOTE_TOKEN (openssl rand -hex 32)
docker compose up -d --wait
docker compose cp gateway:/data/caddy/pki/authorities/local/root.crt gpu-host-ca.pem
```

**On each stack**, copy `gpu-host-ca.pem` next to `.env` and set:

```sh
COMPOSE_FILE=compose.yaml:compose.override.yaml:compose.remote-ollama.yaml
OLLAMA_REMOTE_URL=https://gpu-host.lan:8443
OLLAMA_REMOTE_TOKEN=<the host's token>
OLLAMA_REMOTE_CA=./gpu-host-ca.pem
```

[`compose.remote-ollama.yaml`](../../compose.remote-ollama.yaml) replaces `ollama` with
a small Caddy proxy of the same name and port. It passes each call on over HTTPS with
the token, and accepts only a certificate from the host's CA. The agents still call
`http://ollama:11434`, so the guard, the settings and the checks do not change.
`preflight` checks the models' digests on the host through the proxy, and `ollama-pull`
does not run.

**What changes for "local only":**

- The models still run on a machine you control, and no prompt leaves the LAN.
- The proxy is the one container with a route beyond this machine (the `gpu-lan`
  network). Every other Track 6 service stays on `airgap`. The claim "no route out"
  therefore holds only if the LAN has no internet, or if this machine's firewall lets
  the proxy reach the GPU host only.
- Prompts and answers cross the LAN encrypted. Anyone with the token can use the host,
  so keep the token in `.env`, as the other secrets are kept.

## Run it

```sh
docker compose up -d            # online the first time: images, about 4 GB of models, the corpus
make agents-smoke               # M1
make offline-check
make models-pull MODELS="qwen3.5:9b-q4_K_M gemma4:12b-it-qat"     # online, for the bench
make agents-bench ARGS="--models qwen3.5:9b-q4_K_M gemma4:12b-it-qat"
make offline-drill              # the network goes off for up to 15 minutes
```

## When something fails

| You see | It means | Do |
|---|---|---|
| `model_missing` from preflight | the model never arrived, usually because the first `up` was offline | `make models-pull`, online |
| `model_digest_mismatch` from preflight | the volume holds another build of the tag | `make models-pull` |
| `the tag moved` from `ollama-pull` | the registry now serves another build of the tag than the pin | keep the pinned build. To move, pin the new digest on purpose, in a commit of its own |
| `LOCAL-ONLY BLOCKED` in a log | a process tried to reach a host outside the stack; the line names the caller | fix the caller. Do not widen the guard's list |
| an Ollama 400 | a prompt longer than the context | shorten the prompt. Never raise one end of the context without the other |
| `llama runner process has terminated`, or `ollama` exits | `mem_limit` is below what the model needs | raise `OLLAMA_MEM_LIMIT`, or run a smaller model |
| `ollama_too_old` from preflight | the server is older than 0.31.2 | use the pinned image |
