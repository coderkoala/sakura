# Models

Sakura is useful without a model. With one, it understands requests in your own words, reads long texts and explains things.

Sakura talks to a server that you run. **It never downloads a model.** The server has to be on this computer, unless you set up a cloud
provider and name it each time.

```bash
sakura models                     # roles, and whether their server answers
sakura models show primary
sakura health
```

## The quick way: any OpenAI-compatible server

If a server with a model already runs on this computer, write this into `~/.config/sakura/config.toml`. Port and model name are
those of your server:

```toml
[models.providers.mine]
type = "openai_compatible"
base_url = "http://127.0.0.1:1234/v1"
locality = "local"

[models.catalog.my-model]
provider = "mine"
model = "the-name-your-server-uses"
context_length = 32768

[models.roles]
primary = "my-model"
coding = "my-model"
fast = "my-model"
heavy = "my-model"
vision = "my-model"
```

```bash
sakura models status
sakura ask "say hello"
```

What makes a model suitable:

- It has to be able to call tools. Without that it can talk, and not do anything.
- Give it at least 8K tokens of context, better 32K. In 4K there is little room left for the conversation.
- Models of about 3B work for simple requests and miss parts of longer ones.

## The default: Qwen4 on llama.cpp

The built-in settings expect `huihui_ai/Qwen4-abliterated:35b-a3b-UD-IQ3_XXS`, a mixture-of-experts model of about 29 GB, behind a
`llama-server` on port 8080. On a laptop with 30 GB of usable memory and an 8 GB graphics card it wrote about 55 tokens a second. How that was measured is in
[PROFILE-SWEEP.md](rebuild/PROFILE-SWEEP.md). "Abliterated" means that its refusals were trained away: it says no less often, also where
you might want it to. What it may *do* is decided by Sakura's rules and by you, not by the model.

If you have the files, put them where the settings look for them, or change `model_path`:

```text
~/.local/share/sakura/models/qwen4-iq3-xxs/
    qwen4-iq3-xxs-00001-of-00002.gguf
    qwen4-iq3-xxs-00002-of-00002.gguf
    qwen4-iq3-xxs-mmproj.gguf
```

`sakura models launch-command` prints the exact command for the server. The settings also know a larger and a middle version (`qwen4-35b-a3b-q4-k-m`,
`qwen4-35b-a3b-iq4-xs`).

## A GGUF file of your own

```toml
[models.catalog.my-gguf]
provider = "llama-cpp-local"
model = "my-gguf"
model_path = "~/models/my-model.gguf"
context_length = 32768
license = "Apache-2.0"
package_files = [
  { path = "my-model.gguf", sha256 = "…", size_bytes = 0, role = "model" },
]
```

`sha256sum FILE` and `stat -c %s FILE` give the two values. Point `[models.roles]` at `my-gguf`.

### Why Sakura checks the file

Before a model that is a file on this computer may answer, its files have to match the size and SHA-256 in the settings. So you notice when
a file was damaged or exchanged:

```bash
sakura models verify              # reads the whole file, once
sakura models verify --all
```

After that Sakura only looks whether the file has changed. `model_verification_failed` means: run `sakura models verify` again, and find out why if it
says `failed`. A server without a `model_path`, as in the quick way, is not checked.

## Run it as a service

For the provider `llama_cpp`, Sakura can write a systemd unit of your own user:

```bash
sakura models service install --dry-run
sakura models service install
sakura models service start
sakura models service enable      # start it when you log in
sakura models service status
sakura models service stop
sakura models service uninstall
```

The server listens on this computer only. It frees the memory after 20 idle minutes, so the first question after a break takes a
little longer. For speech, Sakura keeps the fixed part of its prompt as the model has read it, in `~/.local/share/sakura/prompt-cache`
(one file of about 330 MB): that saves about ten seconds after each break. It holds Sakura's rules and what you set about yourself in the settings, never a conversation.
After an update from an older version, run `sakura models service install` and `sakura models service restart` once to switch this on. If the service is installed and does not run, a question starts it once.

`install` refuses when the server program or the model file is missing, and writes nothing then. `--dry-run` works with each of these commands and
only shows what would happen.

| Option of `install` | Meaning |
| --- | --- |
| `--profile NAME` | how the server uses the graphics card and memory: `sakura models profiles` |
| `--extended-context` | the larger context of the model |
| `--port N` | another port than the one in the settings |
| `--model-path FILE` | another file than the one in the settings |

`sakura models service status` compares the installed unit with your settings, and asks the server whether it has the model. After a change in the settings,
run `install` again.

## Roles

| Role | Used for |
| --- | --- |
| `primary` | questions |
| `coding` | `sakura code` |
| `fast`, `heavy` | what you choose with `sakura ask --role` |
| `vision` | reserved for pictures |
| `embeddings` | finding passages that say the same in other words |
| `speech` | `sakura voice transcribe` |

One model can have all the roles.

### Embeddings and speech

Both can come from any local server with an OpenAI-compatible interface. The settings expect one on port 8081:

```toml
[models.providers.openai-local]
type = "openai_compatible"
base_url = "http://127.0.0.1:8081/v1"
locality = "local"
```

Embeddings need `/embeddings`, speech needs `/audio/transcriptions`. Then `sakura docs rebuild --embeddings` and
`sakura voice transcribe FILE`. If neither runs, documents are searched by words and speech is not recognised. Nothing is sent elsewhere instead.

## A cloud model

```toml
[models.providers.far]
type = "cloud_openai_compatible"
base_url = "https://api.example.com/v1"
locality = "cloud"
api_key_env = "EXAMPLE_API_KEY"   # the name of the variable, never the key

[models.catalog.big]
provider = "far"
model = "big-1"
context_length = 32768
```

```bash
sakura ask --provider far "explain CRDTs"
```

- It is used only when you name it. When the local model fails, no cloud model steps in.
- It gets your question. It gets no notes, no files, no earlier turns, no persona and no tools.
- Text that you pipe in is not sent to it.

## Speed, time and stopping

Answers appear as they are written. The line below says how long the first word and the whole answer took. Ctrl-C stops. The longest time is
`[planner] ask_timeout_s`, or `sakura ask --timeout SECONDS`.

A small context makes Sakura forget the start of a long conversation. A long folder path and many notes take room, too.

## Use the same model elsewhere

```bash
sakura models endpoint
aider --openai-api-base http://127.0.0.1:8080/v1 --openai-api-key local --model MODEL
```
