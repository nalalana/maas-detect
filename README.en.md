# MaaS Detect · Upstream model verification

[简体中文](README.md) · **English**

MaaS Detect helps model aggregators and API buyers check what an upstream service delivers. It sends comparable, real requests to a target and reference endpoints, records replies, usage and latency, and analyzes them locally. It runs independently without access to provider infrastructure or integration with a business platform.

| Question | How it is tested | What you can inspect |
| --- | --- | --- |
| Are requests being routed to a different model? | Compare answer distributions for identical prompts, using plain text or the top five token log probabilities (`logprobs`) | Differences from a baseline, evidence for a candidate, behavior outside the reference set and a mixture estimate with an interval when statistical checks pass |
| Has capability declined? | Pair math, code, instruction following, long-context retrieval, output length and reasoning-effort tasks | Accuracy, recall, truncation, failures and sample coverage across rounds |
| Are token counts inconsistent? | Vary input lengths, retokenize visible output, fit regressions and reconcile invoice lines | Fixed overhead, length-dependent discrepancies and the individual requests involved |

**Interpretation matters.** Treat discrepancies as leads for retesting and provider review. Updates, routing, templates and sampling parameters can all change behavior. A single reply cannot establish a backend model or quantization level. Visible text cannot independently establish hidden reasoning usage. Checking duplicate charges requires itemized billing data.

## 1. Run locally

Use Windows, Git, PowerShell and 64-bit CPython 3.11. The sampling lock uses Windows `msvcrt`. The web interface is in Chinese. Initial setup downloads dependencies, benchmark assets and tokenizers without using an API key.

```powershell
git clone https://github.com/nalalana/maas-detect.git
Set-Location maas-detect
py -3.11 -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt
& $py prepare.py
& $py lab.py plan
& $py lab.py serve
```

- For GitHub SSH, use `git clone git@github.com:nalalana/maas-detect.git`. If `python` already points to 3.11, `python -m venv .venv` also works.
- Open the [dashboard](http://127.0.0.1:8765/) or [health endpoint](http://127.0.0.1:8765/api/health). The server checks the host name. Use the numeric address `127.0.0.1`. If the port is in use, run `& $py lab.py serve --port 8766` and adjust the URL.
- Ctrl+C stops the foreground server. For later launches, double-click `打开核验台.cmd` to use the default port. In a new PowerShell window, enter the repository and set `$py = ".\.venv\Scripts\python.exe"` again.
- A fresh installation starts with an empty history. `plan` calculates counts and cost reservations locally. Browsing, signature checks and offline analysis make no model calls.

## 2. Connect providers

### Option A · Start with AGICTO

Store a dedicated, spending-limited key in `private/agicto.key` as a single UTF-8 line without the `Bearer` prefix. You can edit the file with `notepad .\private\agicto.key`. Check that the filename has no extra `.txt` suffix. The built-in base URL is `https://api.agicto.cn/v1`.

Click **新建检测** (New test), choose a test and model preset, review the request count and cost reservation, then confirm. The equivalent first CLI check below makes **up to 28 billable requests**.

```powershell
& $py lab.py quick --budget 0.13
```

The dashboard starts jobs using AGICTO presets. With `default`, T and A use `gpt-4.1-nano` and B uses `gpt-4o-mini`. With `tier`, T and A use `gpt-4.1-mini` and B uses `gpt-4.1-nano`. A shared gateway is useful for measuring variability and testing the detector. It cannot establish an independent first-party baseline.

### Option B · Compare a MaaS endpoint with independent references

The CLI supports OpenAI-compatible endpoints. It sends `POST {url}/chat/completions` with `Authorization: Bearer …` and `stream: false` over direct HTTPS with redirects disabled. It reads `choices[0].message.content` and `usage`. Metering checks depend on usage fields returned by the provider.

1. For first-time setup, copy the [connection template](examples/targets.example.json) to `private/targets.json`. Replace the example domains, model IDs, tokenizers and budget rates with your actual settings.
2. Create `target.key`, `reference.key` and `candidate.key` under `private/`. Each file contains the corresponding API key. Use a separate key file for each distinct base URL.
3. Add `--custom` to read the configuration. CLI runs appear in the local dashboard.

| Role | Endpoint to choose |
| --- | --- |
| T | Upstream endpoint under test |
| A | Trusted independent source for the same declared model, preferably the model developer's API |
| B | Plausible substitute, such as a cheaper or older model |
| R, D | R handles reasoning or echo tests. D handles the Dubias probes. Unspecified roles inherit the AGICTO preset and require its key when used |

Each role takes six fields. `url` is an HTTPS base URL including the version path, such as `https://target.example.com/v1`. Omit `/chat/completions`. `model` is the provider's model ID. `key` names a file matching `[a-z0-9_-]+.key`. `input` and `output` are CNY per million tokens. `encoding` accepts `o200k_base`, `qwen3` for Qwen3-30B-A3B-Instruct-2507, or `null` to skip independent tokenization. Fixed-length input and context probes require `o200k_base` on both routes.

```powershell
& $py lab.py plan --custom
```

Review the estimate before running either command below. **Both commands incur charges.** Adjust reservations for your actual rates.

```powershell
& $py lab.py quick --custom --budget 0.40
& $py lab.py fingerprint --custom --budget 0.11
```

Custom `quick` compares T and A. `fingerprint` sends 72 requests per role to T, A and B without requiring `logprobs`. Mixture estimation checks for a target host distinct from both reference hosts, matching T/A model IDs, distinguishable A/B behavior and adequate reference coverage. Verify provider independence separately even if the host names differ.

## 3. Choose a test

| Goal | Procedure |
| --- | --- |
| Focused checks | Use `lab.py meter` for input usage, `echo` for visible output, `context` for long text, `capacity` for broader capability or `reason` for paired reasoning levels. Each collects billable samples |
| Text-only endpoints | Run `fingerprint --custom` directly. To reuse the built-in text baseline, first collect it with the billable `lab.py fingerprint --preset tier --budget 0.11`, then preview T sampling with `livecheck.py plain plan --n 72 --custom` |
| Endpoints with log probabilities | Use `trial.py calibrate --custom` to collect 144 A/B references and `trial.py monitor --ref <calibration-id> --custom` to check 20 T responses. Both incur charges and need `logprobs` and `top_logprobs=5` |
| Sensitivity to rare mixtures | In **概率盲测** (Blind testing), complete built-in calibration and a full trial with 144 and 1,160 billable calls respectively. `livecheck.py lottery plan --n 300 --rate 0.01` previews a controlled random routing experiment. Use `watch` to check a real target T. The experimental rate describes the routing policy of the experiment |
| Repeat over time | Add `--rounds 3 --interval 60` to a `lab.py` sampling command for three rounds with jittered intervals in minutes. `lab.py retest --parent <run-id> --seq 1 --unchanged` sends another billable request. Include `--custom` for custom routes |

For `livecheck.py`, `plan` is offline. Switching to `start` and specifying `--budget` starts sampling. For `lab.py`, the budget in CNY covers all rounds in a command and is capped at CNY 2. Choose a smaller test if the reservation exceeds that cap. Built-in rates are local planning values. Actual charges may differ. Set a spending limit with the provider.

## 4. Reuse real responses

```powershell
& $py lab.py verify
& $py vault.py audit
& $py recheck.py
& $py -m pytest -q
```

- `results/` holds requests, responses, usage, errors and local signatures. **请求明细** (Request details) links identical requests. **离线复算** (Offline analysis) reuses saved responses. The test suite skips checks whose required signed runs are absent.
- After sealing a run, use `& $py vault.py backup` to package signed runs in `backups/` and verify the extracted files. Save the public key printed by `lab.py verify` separately. On another prepared machine, run `recheck.py --archive <backup-path> --public-key <original-public-key>`. Use the multi-run backup format. The dashboard's single-run ZIP has a different layout.
- Local Ed25519 signatures and a hash chain help detect record changes. Protect `private/signing.key`. Keep API keys and evidence archives private. Signatures cannot attest to internal provider routing. Git ignores `private/`, `results/`, `backups/`, downloaded assets and runtime caches.
- To reconcile a real itemized bill, run `& $py lab.py bill --csv .\private\bill.csv`. Provide a UTF-8 CSV with columns `request_id,line_id,amount,input_tokens,output_tokens` and a unique line ID for each entry.

## Sources and licensing

[prepare.py](prepare.py) pins revisions of [Dubias](https://github.com/Ikaleio/dubias), [RULER](https://github.com/NVIDIA/RULER), [GSM8K](https://github.com/openai/grade-school-math) and [HumanEval](https://github.com/openai/human-eval). It verifies tokenizer assets used by [tiktoken](https://github.com/openai/tiktoken) and [Tokenizers](https://github.com/huggingface/tokenizers). The bundled [OpenCompass scoring source](https://github.com/open-compass/opencompass/blob/3e0ab04f6da1dffe677b65484cacffdee9991f9e/opencompass/datasets/gsm8k.py) retains its [Apache-2.0 license](vendor/opencompass/LICENSE). Original project code uses the [MIT license](LICENSE). Third-party code, datasets and model assets remain under their respective licenses.
