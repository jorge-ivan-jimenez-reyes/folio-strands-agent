A Strands agent that reads paper records and finds what got lost between them. Built for Agent Dash, the re:Invent 2026 attendee hackathon. All data in this repo is fictitious.


Demo video (1:53): [watch on GitHub](https://github.com/jorge-ivan-jimenez-reyes/folio-strands-agent/blob/main/demo/video/folio-demo.mp4)

## The problem

Cancer screening brigades in rural Mexico register women on paper. When the same woman comes back a year later, her name gets written differently (Ma. for María, Hdz for Hernández, Chayo for Rosario) and a new record gets opened. An abnormal result from last year ends up in a record nobody opens again.

## What it does

1. A nurse takes a photo of the paper sheet. It lands in S3 (`hojas/`).
2. The upload event invokes a Lambda that hands the image to a Strands agent on Amazon Bedrock (Claude Sonnet 4.6).
3. The agent reads the handwriting and, for each woman, calls `buscar_paciente` with the name exactly as written. When a candidate has an abnormal or pending result, it calls `historial`. Nothing in the code fixes the order or the number of calls.
4. It saves one result per line in DynamoDB (`guardar_resultado`) and, if it found an abnormal result with no follow-up, emails the coordinator through SNS (`avisar_coordinadora`).

On the San Martín Peras sample sheet it makes 9 to 10 tool calls in about 18 seconds in Lambda. Across the two sample sheets, 5 of 6 women already had a record, 2 had abnormal results with no follow-up, and one mother and daughter with the same name were kept apart.

Similarity is scored by a deterministic matcher ([`agent/matching.py`](https://github.com/jorge-ivan-jimenez-reyes/folio-strands-agent/blob/main/agent/matching.py): nicknames, abbreviations, b/v and s/z spelling, birth year). The model never decides who is the same person, and the agent never merges or deletes records. A person does.

## Same pattern, other paper

`facturas/` routes to a second agent with its own prompt and tools (`agent/facturas.py`): a small business's handwritten list of supplier invoices to pay. It matches suppliers written three different ways, flags the same invoice listed twice and an invoice already paid, saves to its own table and emails the owner before the money goes out. S3, Lambda, DynamoDB, SNS and the CDK stack stay the same.

## Stack

- Strands Agents 1.40 on AWS Lambda (Python 3.12, arm64, official Strands layer)
- Amazon Bedrock, Claude Sonnet 4.6
- Amazon S3 (event notifications per prefix), Amazon DynamoDB (on-demand), Amazon SNS (email)
- Amazon CloudWatch Logs (tool trace per run), AWS IAM (least privilege), AWS CDK (TypeScript)

## Run it

```bash
uv sync
uv run run_local.py demo/hojas/hoja-san-martin-peras.jpg      # local, writes to demo/*.jsonl
cd infra && pnpm install && cd ..
AVISO_EMAIL=you@example.com ./deploy.sh                       # deploys the stack to your account
./subir.sh demo/hojas/hoja-metlatonoc.jpg                     # uploads a sheet; the agent runs in Lambda
uv run ui/server.py                                           # local demo page at http://localhost:8787
```

## What we learned

The agent got reliable once the tools did the matching and the model was left to read the paper, decide which tool to call, and explain the result. Keeping `max_tokens` per turn high enough for tool calls, and capping the final answer in the prompt instead, avoided cut-off tool calls on longer sheets.
