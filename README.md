# One Cell Eval

**When the next measurement consumes your only sample, what do you ask it to resolve?**

A small offline evaluation for engineers and AI assistants. Each item pairs a resource constraint with two decisions. Select an experiment or analysis and the strongest claim the evidence supports. Record the observation that would make you change your mind.

[中文](README.zh-CN.md) · [Try a case](https://lab.proofgap.fyi/#eval) · [Protocol](PROTOCOL.md) · [Example submission](examples/alpha.jsonl)

## Run the complete example

Run from the repository root using the standard library. For all commands on Windows use [CPython with private directory support](https://docs.python.org/3/library/os.html#os.mkdir) in the 3.10.15+, 3.11.10+, 3.12.4+ or 3.13+ series. Only question export, validation and scoring are supported on earlier Windows patches starting with 3.10. On POSIX use Python 3.10+. Use a private local workspace with access controls. Avoid shared or synchronized folders.

~~~sh
python evaluate.py check
python evaluate.py prompt OC01
python evaluate.py prompt OC03 --lang zh
python evaluate.py score examples/alpha.jsonl --complete
python evaluate.py score examples/beta.jsonl --complete --lang zh
python evaluate.py blind examples/alpha.jsonl examples/beta.jsonl review
python -m unittest -v
~~~

The two synthetic fixtures score **16/18** and **13/18**. They exercise the software and carry no experimental or model results. The blind command creates a new directory and refuses to overwrite one. Only share a redacted copy of review.json after successful completion. If a forced shutdown leaves an incomplete directory, keep it private and rerun with a new output path.

## Bring an AI assistant

1. Generate a single prompt or use `python evaluate.py prompt all`. Give only the question to each participant in an independent session. Record model, date, allowed resources and any tool use.
2. Save one JSON object per line in UTF-8. Each must contain exactly id, action, claim, reason and reversal. See the examples for the full format. A single-line answer can look like this.

~~~json
{"id":"OC01","action":"B","claim":"Z","reason":"Surface adjacency is a geometric quantity.","reversal":"No difference across matched fields would weaken the hypothesis."}
~~~

3. Before reading the answer key, use `blind` on two submissions with the same IDs. Inspect the result for identity cues. Send reviewers only the public questions and review.json. Keep private-key.json out of the review packet and out of git.
4. Use `score` for the structured component. Add `--complete` to require all six cases. A partial report displays missing IDs and a denominator for answered cases only. Compare results on the same cases.

## What the points mean

An action earns 2 for a direct feasible test, 1 for a relevant proxy, or 0 for an unavailable or non-diagnostic choice. A supported claim adds 1. No points are assigned automatically to prose, professional judgement or unperformed experiments. The [protocol](PROTOCOL.md) includes separate human review prompts.

The six published items are teaching and calibration examples, authored with AI assistance from public sources. They can appear in training data. Treat the answer key as a contestable rubric. It does not establish general model ability, validate an experiment, or authorize laboratory work.

[MIT code](LICENSE) · [CC BY 4.0 case materials](data/README.md) · [Contributing](CONTRIBUTING.md)
