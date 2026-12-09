# ATP Bench

ATP Bench turns a mathematical statement into Lean, runs a proof search, and lets you follow the search and inspect its results from the terminal.

## Installation

Use Linux x86-64 with AES and SSE2 support, Git, Python 3.8+, and Docker Engine with Compose v2.17+. You’ll need access to the Git repositories and a DeepSeek API key for statement translation.

```sh
git clone git@github.com:Pequanta/atp-bench.git
cd atp-bench
./bench setup
```

Setup prompts for your key, or reads `DEEPSEEK_API_KEY` from the environment. Set `HF_TOKEN` if the model download requires authentication. The first build compiles Lean dependencies and downloads model weights, so it can take a while.

## Run a proof search

```sh
./atp submit "For every proposition P, P implies P."
```

The search runs in the background. Use the theorem number printed by `submit` in place of `1` below. For a multiline statement, run `./atp`, paste the statement, enter `:preview` on its own line, then choose `Submit`.

## Track a search

```sh
./atp list       # List saved theorems and their numbers
./atp status 1   # Show the current state
./atp wait 1     # Print recorded events, follow new ones, and show the final result
```

Press Ctrl-C to stop watching while the search continues. To cancel the search itself, run `./atp abort 1`.

## Inspect results

| Command | Output |
| --- | --- |
| `./atp show lean 1` | Generated Lean statement |
| `./atp show trace 1` | Proof goals and tactics |
| `./atp show certificate 1` | Proof certificate as JSON |
| `./atp show replay 1` | Replay receipt and verification status |
| `./atp evidence 1` | Full final report as JSON |

Each result is available once the search produces it. To save a result, redirect the output, for example `./atp show lean 1 > problem.lean`.
