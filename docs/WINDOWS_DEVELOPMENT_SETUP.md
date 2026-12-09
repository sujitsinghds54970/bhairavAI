# Windows Development Setup

This guide covers a Windows development checkout of the source handoff branch.
It does not include production credentials, private training conversations, or
local model checkpoints.

## Repository and prerequisites

- Repository: <https://github.com/sujitsinghds54970/bhairavAI>
- Branch: `dev/mac-to-windows-handoff`
- Windows 11 with WSL2 and Docker Desktop (WSL2 integration enabled) is
  recommended for PostgreSQL, Redis, and the API containers.
- Node.js 20 LTS or newer. The Next.js 15 app requires Node.js 18.18 or newer.
- Corepack with pnpm compatible with the repository's pnpm lockfile v9.
- Python 3.12 and `uv`.
- Git and Docker Compose v2.
- `ffmpeg` is optional and required only for API audio formats other than WAV.

Clone the handoff branch in PowerShell:

```powershell
git clone --branch dev/mac-to-windows-handoff --single-branch https://github.com/sujitsinghds54970/bhairavAI.git
Set-Location bhairavAI
```

## Local configuration

Create local-only environment files from the checked-in templates:

```powershell
Copy-Item .env.example .env
Copy-Item apps/api/.env.example apps/api/.env
Copy-Item apps/web/.env.example apps/web/.env.local
```

Keep actual API keys, OAuth secrets, database passwords, and signing keys in
these ignored local files; never commit them. Replace the database-password
placeholder locally and use the same value in the root `.env` URL and
`POSTGRES_PASSWORD`. For the Docker Compose stack, the database host must be
`postgres` and its port is `5432` inside the Compose network. For an API
process running directly on Windows/WSL, use the `localhost:5434` URL in
`apps/api/.env`, the published PostgreSQL port.

## Install and start services

Use the WSL2 Ubuntu terminal from the project root:

```bash
corepack enable
uv sync
corepack pnpm --dir apps/web install
docker compose -f infra/docker-compose.yml up --build -d
uv run --project apps/api alembic -c apps/api/alembic.ini upgrade head
```

The Compose stack exposes the web client on `localhost:3000`, the API on
`localhost:8000`, PostgreSQL on `localhost:5434`, and Redis on
`localhost:6379`. PostgreSQL itself listens on `5432` within Docker. The
database uses the checked-in PostgreSQL image and initialization SQL for
pgvector/pg_cron. To stop the stack without deleting persistent volumes, run:

```powershell
docker compose -f infra/docker-compose.yml down
```

For separate development servers instead of the Compose API and web services,
start the API and web client in separate terminals:

```powershell
uv run --project apps/api uvicorn --app-dir apps/api src.main:app --reload --host 127.0.0.1 --port 8000
```

```powershell
corepack pnpm --dir apps/web dev
```

Do not run a second API or web server on the same ports while the Compose
services are running.

## Migrations and validation

Apply database migrations after the database is healthy:

```bash
uv run --project apps/api alembic -c apps/api/alembic.ini upgrade head
```

Useful focused checks:

```bash
uv run --project apps/api pytest
uv run --project apps/api ruff check .
uv run --project apps/api pyright apps/api/src
corepack pnpm --dir apps/web lint
corepack pnpm --dir apps/web typecheck
```

The web package does not currently define a `test` script. API tests are run
with pytest; use the web lint and type-check commands above for the client.

## Model, voice, and GPU notes

The API and web application can use configured remote model providers; a local
GPU is not required for ordinary development. The checked-in PyTorch/TorchAudio
configuration uses CPU wheels, and the API Dockerfile explicitly installs CPU
PyTorch. CUDA is not configured or validated by this repository. Do not replace
those wheels with CUDA builds without checking the official PyTorch, Python,
Windows/WSL2, and NVIDIA driver compatibility matrix.

The local fine-tuning script uses MLX and a `bhairav-ft` environment, which is
specific to supported Apple Silicon macOS systems and is not included in Git.
It is not a Windows or CUDA training path. Training data JSONL files and
`.safetensors` checkpoints are excluded from the public repository and remain
on the original Mac. The training scripts are included; prepare reviewed,
anonymized data privately before using them on any machine.

The checked-in Sherpaw keyword-spotting pack is experimental, Apache-2.0
licensed, and disabled in its manifest pending wake-word validation. Its
license is included alongside the model. Verify the packed model and metadata
against the manifest with:

```powershell
Get-FileHash apps/web/public/models/sherpa-kws-preload.data -Algorithm SHA256
Get-FileHash apps/web/public/models/sherpa-kws-preload.js.metadata -Algorithm SHA256
```

The manifest SHA-256 values are
`4ca3ae0d147df1576fac87a4837f5a8959f4f87600a8306c57cc67eb8b40494d` and
`e7e223298765f02cdc868d8d1af52fd2c0da6aeef2a5af4122489fd7a8ed1e7b`,
respectively. The legacy
`hey_jarvis_v0.1.onnx` model is excluded because the upstream pretrained model
is CC BY-NC-SA 4.0; use it only if your use complies with that license. The
local Mac copy can be verified before any private transfer with:

```powershell
Get-FileHash apps/web/public/models/hey_jarvis_v0.1.onnx -Algorithm SHA256
```

Expected local-copy SHA-256 (the file is not in this Git branch):
`94a13cfe60075b132f6a472e7e462e8123ee70861bc3fb58434a73712ee0d2cb`.
Do not use that model for a commercial deployment without separate permission.
For browser voice wake detection, follow `docs/voice-presence.md` and obtain
only model assets whose license and deployment terms you have verified.

The other small browser ONNX assets are retained with their license sources:
the OpenWakeWord preprocessing graph and Google speech-embedding
implementation (`melspectrogram.onnx` and `embedding_model.onnx`) are
Apache-2.0-related assets; the upstream project describes the embedding license
and publishes its Apache license at
<https://github.com/dscripka/openWakeWord/blob/main/LICENSE>. The Silero VAD
asset is MIT-licensed, with its notice included in
`apps/web/public/models/silero-vad-LICENSE`. The Sherpaw pack has its own
Apache license file beside the model. The pretrained Hey Jarvis classifier is
the exception and is not included.

The local `fused_model/model.safetensors` and
`models/fused/model.safetensors` files are identical 868,628,547-byte artifacts
(SHA-256
`14d21b2440698a2a54013cba63276832da8410a103990d77e12690a20e059b1b`).
They are excluded because they exceed GitHub's 100 MB limit, have no verified
public provenance matching this exact checksum, and Git LFS is not configured.
The Hugging Face model card identifies the related Qwen 2.5 model as Apache-2.0,
but its current upstream `model.safetensors` checksum is
`0979f33d1bc58afcf696d13f57977644e7b11a6f0eec3e631d8e9463d18c0717`, which
does not match the local artifact. Do not treat an upstream download as a
replacement for the Mac copy. The 21,126,646-byte local adapter checkpoint
(`models/adapters/adapters.safetensors`, SHA-256
`15fd07e6da6ce012c33ac31a455c24ab8a679e8444def95705fef7e99c399a20`) is also
excluded; keep it in a private backup if it is needed.

## Data safety and platform-specific notes

Training JSONL datasets are ignored because the local corpus includes
conversation samples that are not all marked synthetic. Keep the original data
on the Mac and use encrypted private transfer only after reviewing consent and
PII. `scripts/export_training_data.py` contains an anonymizing export path;
still review generated data before training or sharing it. Model caches,
virtual environments, Node dependencies, and database dumps are not part of
the handoff.

Keep shell scripts with LF line endings if any are added. Windows path handling
is case-insensitive, so avoid adding files that differ only by letter case.
The source tree has no case-only filename collisions at the time of this
handoff.
