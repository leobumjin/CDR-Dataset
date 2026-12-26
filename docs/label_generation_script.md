# Versioned sample preparation and LLM labeling

Catalogs are small, explicit snapshots: catalog/v1/classes/*.yaml and
catalog/v1/tasks/*.yaml. The original ten feature groups and four tasks are in v1.
See [controlled generation](controlled_data.md) for the separate v2 catalog and runner.
Catalog versions are independent of the historical versions/v1 publication.

releases/v1/shells/ has two entrypoints for the first v1 experiment:

```text
releases/v1/shells/run1_prepare_samples.sh
releases/v1/shells/run1_prepare_labels.sh
```

## 1. Prepare feature samples

```bash
bash releases/v1/shells/run1_prepare_samples.sh --count 100 --seed 0
bash releases/v1/shells/run1_prepare_samples.sh --classes bird --count 10 --source-id v1_bird_samples
bash releases/v1/shells/run1_prepare_samples.sh --classes bird --count 10 --source-id v1_custom_samples --feature-values '[{"belief":0.7,"disbelief":0.2,"uncertain":0.1}]'
```

The wrapper selects catalog version v1 and defaults to source v1_run1_samples.
It samples a random combination of values for every feature, without object names
or task labels. --classes defaults to all groups; --count is the total number
of samples across selected classes, default 5,000 (500 per class for all ten groups).
Counts are allocated as evenly as possible. Remainders go to classes chosen using
the recorded seed; if count is smaller than the class count, only that many classes
receive one sample. Source selection metadata records total count and class_counts.
Each feature value is an object with exactly `belief`, `disbelief`, and `uncertain`:
finite numbers in [0, 1] whose sum is 1 (tolerance 1e-9). These represent support
for the feature predicate, opposition, and uncommitted uncertainty. By default,
the generator chooses one of four regions with probability 0.25 per feature,
then samples uniformly within that region by rejection from Dirichlet(1,1,1):

| Region | Accepted values |
| --- | --- |
| High confidence T | belief >= 0.8 |
| High confidence F | disbelief >= 0.8 |
| Balanced | every component between 0.25 and 0.40 |
| High uncertainty | uncertain >= 0.7 |

Before storage, feature opinions are quantized to two decimal places using
largest-remainder allocation of 100 hundredths. This preserves a total mass of 1
and the selected region bounds. Ties use belief, disbelief, uncertain order.
The same quantization applies to uniform-simplex samples and explicit
`--feature-values`; metadata records the precision and quantization rule.
Existing sources are unchanged. The continuous distribution above describes
values before quantization.

Region choices are independent, so realized counts fluctuate around 25%; this
is not an exact quota. The fixed default seed is 0. The same seed and options
reproduce the same values. `sources.json` records `sampling_config` with the base
distribution, rejection algorithm, region probabilities, bounds and actual counts.
The encoding records `sampling: balanced_regions`.

Use `--sampling uniform_simplex` for the original whole-simplex uniform baseline.
For a new run after already generating v1_run1_samples, use a new source ID:

```bash
bash releases/v1/shells/run1_prepare_samples.sh --source-id v1_run1_regions --seed 0
bash releases/v1/shells/run1_prepare_samples.sh --source-id v1_run1_uniform --sampling uniform_simplex --seed 0
```

 `--feature-values` optionally supplies a nonempty list of valid
opinion objects to sample uniformly instead; scalar values are rejected.
This source encoding is recorded explicitly and is distinct from task labels,
which continue to use `yes`, `no`, and `unknown`. Historical source encodings
remain unchanged. Independent sampling does not claim physical
realizability or enforce domain-specific dependencies.

Each source ID is immutable. Choose a new ID for another execution. The source
records catalog_version, the selected encoding, seed and provenance, and freezes
only the selected catalog version. IDs reference samples inside their source;
features define the samples' meaning.

## 2. Prepare LLM-generated labels

```bash
PYTHON=python bash releases/v1/shells/run1_prepare_labels.sh --backend vllm --model google/gemma-3-27b-it --dry-run
bash releases/v1/shells/run1_prepare_labels.sh --backend vllm --model google/gemma-3-27b-it
bash releases/v1/shells/run1_prepare_labels.sh --backend openai --model "$OPENAI_MODEL" --source-id v1_run1_openai_labels
```

Run the wrapper without model arguments to select an API or vLLM model:

```bash
bash releases/v1/shells/run1_prepare_labels.sh
bash releases/v1/shells/run1_prepare_labels.sh --dry-run
```

The shared `shells/common/models.sh` defines `API_MODELS` and `VLLM_MODELS`.
The first choice is OpenAI `gpt-4o-mini`; press Enter to select it. Noninteractive
runs use the first configured choice (also gpt-4o-mini by default). Supplying
`--backend vllm` limits selection to vLLM models. Explicit `--backend` and `--model`
skip selection; unlisted models require both. No API calls or model loading happen
during selection. `--help` skips selection entirely.

Future release wrappers can source `shells/common/select_label_model.sh`, call
`select_label_model "$@"`, and prepend `"${LABEL_MODEL_ARGS[@]}"` to their script
arguments. The selected backend/model are also available as `LABEL_BACKEND` and
`LABEL_MODEL`. Model configuration is shared across releases.

OpenAI runs use `PYTHON` or `python`; vLLM runs prefer the configured venv unless
`PYTHON` is supplied. Install `requirements-openai.txt` in the chosen API Python
environment and set `OPENAI_API_KEY` before actual API execution.

OPENAI_MODEL above is an explicitly selected model ID. The wrapper defaults to sample source v1_run1_samples and output v1_run1_labels.
It requires the sample source to belong to catalog version v1 and uses its frozen
feature/task/context definitions. --sample-source and --source-id override these
IDs. --tasks and --contexts optionally restrict applicable requests. Groups without
task bindings do not produce task requests.

Dry-run prepares and validates requests without SDK imports, GPU loading, API calls or weight downloads.
Actual vLLM labeling requires a configured GPU runtime and model access. OpenAI
labeling instead requires its optional SDK and OPENAI_API_KEY in the environment. Auxiliary setup
is separate from the experiment entrypoints:

```bash
python -m pip install -r requirements-openai.txt  # OpenAI only
bash tools/setup_vllm.sh                         # vLLM only
bash tools/setup_vllm.sh --check
```

Inputs contain only feature values, their definitions/encoding, task, context and
task_label_schema and task_response_schema. Object names, external identities, sample IDs and hidden raw
profiles never enter prompts. Model responses require all requested context keys:

```json
{"dry_20m": {"uncertainty_percent": 20, "belief_ratio": 4, "disbelief_ratio": 1}}
```

Each context response contains exactly these three integers, with no `value`
wrapper or `reason`. `uncertainty_percent` ranges from 0 to 100; both ratio
components range from 0 to 9. The ratio allocates the mass remaining after
uncertainty, rather than representing absolute masses. A 0:0 ratio is invalid
unless uncertainty is 100%; for full uncertainty the prompt requests 100 and 0:0.
At 100% uncertainty, any in-range ratio decodes to full unknown.

The deterministic conversion is `u = uncertainty_percent / 100`,
`yes = (1-u) * belief_ratio / (belief_ratio + disbelief_ratio)`,
`no = (1-u) * disbelief_ratio / (belief_ratio + disbelief_ratio)`, and
`unknown = u`. Full uncertainty bypasses division and yields
`{yes: 0, no: 0, unknown: 1}`. The example yields
`{yes: 0.64, no: 0.16, unknown: 0.20}`.

Stored labels retain exactly yes, no and unknown: finite masses in [0, 1],
summing to 1 within 1e-9. Conversion validates this contract without silently
normalizing invalid model responses. Duplicate/extra/missing keys, booleans,
floats in integer fields and out-of-range values are rejected. Raw responses
preserve the original integers; run metadata records the response schema and
conversion under `response_encoding`. Reasons are not generated in this stage.
An absent judgment differs from an explicit full-unknown opinion. Missing feature
values remain absent keys.

Task-only sources reference sample_source with checksums, retain catalog_version,
and record ai_generated and unverified provenance. Exact prompts, raw responses,
actual model/revision and settings are saved. Attempts remain under runs/inference/. Invalid JSON, invalid ratios, and
incomplete responses are saved immediately to errors.jsonl and skipped; other
requests continue. Completed sources preserve responses.json and errors.json.
Only valid labels are stored; errors never become labels or full-unknown opinions.
Metadata records succeeded/failed counts and outcome=completed_with_errors when
needed, including runs with no valid labels. The final summary reports both counts.

Shared options include --model, --batch-size and --max-tokens. --temperature is
omitted for OpenAI by default and defaults to 0 for vLLM. OpenAI options include
--reasoning-effort, --timeout and --max-retries; vLLM options include --revision,
--seed, --tensor-parallel-size, --max-model-len and --gpu-memory-utilization. PYTHON overrides the
interpreter; CDR_VENV overrides the runtime directory.

## Validation, releases and tools

```bash
python -m src.catalog --catalog-version v1 validate
python -m src.catalog source v1_run1_samples
python -m src.catalog.web_assets --catalog-version v1
bash tools/serve.sh
```

Source storage remains labels/generated/<source-id>/ with sources.json, frozen
catalog/, samples/<class>.json and optional tasks_per_context/<task>.json. Generated
sources stay local and never become website fallback data. Successful runs update
only their script metadata entry. Source generation never automatically creates a
release or publishes data. See [release assembly](../releases/README.md).

Other preview/setup/historical publication helpers live in tools/. Retired named-catalog code, random task-label helpers and unversioned wrappers
have been removed. Frozen
historical versions/v1 and data/v1 exports remain unchanged.

## Dependencies and backend implementation

requirements.txt contains only base catalog/sampling dependencies. OpenAI and vLLM
are optional, separate dependency files; OpenAI labeling does not require CUDA.
The Python implementations are releases/v1/scripts/prepare_samples.py and
releases/v1/scripts/prepare_labels.py,
with prompt text and formatting in releases/v1/scripts/prompts.py
and backend adapters in src/labels/backends.py. No model-specific entrypoint is
needed. API keys are read only from the environment and never saved in metadata.

OpenAI requests use the [official Responses API structured-output format](https://developers.openai.com/api/docs/guides/structured-outputs).
Both backend paths still validate opinion sums locally. Raw outputs, actual
response model IDs and provenance are saved, and incomplete/refused/invalid output
is recorded as an error and never becomes a stored task label. Successful results remain unverified model
estimates unless separately reviewed with evidence.

## Shared prompt prefixes and JSON decoding

`releases/v1/scripts/prompts.py` separates `common_prefix(job)` from
`sample_suffix(job)`. Feature definitions and source encoding come first, followed
by labeling instructions, opinion schema, task, context and requested keys. Only
the final suffix contains the sample feature values. JSON keys are sorted for
stable serialization. Requests already run in task/class/context groups, keeping
samples with the same prefix adjacent. No previous sample's answer enters another
sample's prompt.

OpenAI requests send a deterministic hash of the common prefix as
`prompt_cache_key` and retain strict JSON-schema output. Actual cache use is
provider-dependent, including minimum prefix length and cache availability; a key
does not guarantee a hit. Each response records `cached_input_tokens` from API
usage, and the completed run reports the total. Raw usage remains in responses.json.
See [OpenAI prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching).

vLLM explicitly enables prefix caching and uses per-request
`StructuredOutputsParams(json=...)` with the same opinion response schema.
See [vLLM structured outputs](https://docs.vllm.ai/en/v0.11.0/examples/offline_inference/structured_outputs.html).
Both paths parse JSON locally, validate exact context keys and integer ranges,
convert uncertainty and ratios into masses, and validate the resulting masses
and sum before storing each label. Per-response validation errors are recorded
and skipped; backend/runtime and output-count failures still fail the attempt.
Dry-run reports the number of requests and distinct shared prefixes without
making model calls. GPU cache hit rates and API cache savings require a real run;
unit tests only verify prefix stability, backend settings and output validation.

## Inference progress display

Actual runs show one overall tqdm bar on stderr, with the total number of
requests, completed validated responses, rate, and estimated remaining time.
vLLM's per-batch request/processing bars are disabled. The overall bar advances
as responses are validated; vLLM returns each batch together, so updates arrive
in batches. JSON summaries remain on stdout.

Shared feature definitions and labeling instructions precede task/context data;
only the final suffix changes with sample feature values. Samples sharing a
task/class/context are adjacent, and one vLLM engine with prefix caching enabled
is reused across all batches. This allows cached prefix computation to be reused;
actual cache hits depend on token-block alignment and available cache capacity.

## Run every configured vLLM model

Select `all_vllm_models` in the interactive menu, or run:

```bash
bash releases/v1/shells/run1_prepare_labels.sh --model all_vllm_models --source-id comparison
```

Models in `shells/common/models.sh` run sequentially in separate Python processes.
Each process uses a new session via `setsid` or the Python 3 `os.setsid()` fallback on macOS. The launcher
waits for the model process to exit and kills any remaining workers in its group
before starting the next model. Interrupting the launcher also cleans up the
active process group. Models are never loaded concurrently by this launcher.
A model that exceeds available GPU memory can still fail; adjust the model,
tensor parallelism, context length or GPU memory utilization for the hardware.

Outputs use separate source IDs, for example
`comparison_Qwen_Qwen3-14B`. Other options, including `--sample-source`,
`--batch-size`, `--dry-run` and GPU settings, are forwarded to every model.
Failures are reported and remaining models still run; the launcher returns a
nonzero exit status if any model process failed. Existing source IDs remain
immutable, so use a new source prefix for another run.
