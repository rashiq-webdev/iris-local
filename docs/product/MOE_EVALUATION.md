# Evaluate small mixture-of-experts brains

Use your current local brain as the baseline. On ollama.com, check each
candidate's exact tag, tool support, quantization, and listed download size
before pulling. Shortlist small quantized mixture-of-experts variants with
room in 8 GB of VRAM for model weights, the context cache, and runtime buffers.
Active parameter counts describe per-token computation. Budget for the weights
of all experts and verify GPU residency during the eval. Downloads are the owner's choice.

## Run the eval

From the repo root in PowerShell, use installed tags from the dedicated Jarvis
Ollama instance. Run one model at a time while the GPU is free. The first run
warms the model. Use the second run's report and verify the model stayed loaded.
The evaluator prints a report directory after each run.

```powershell
$python = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal\venv\Scripts\python.exe'
$baseline = Read-Host 'Installed baseline tag'
$candidate = Read-Host 'Installed MoE candidate tag'
& $python .\scripts\eval_brains.py --dry-run
& $python .\scripts\eval_brains.py --engine ollama --model $baseline --max-tokens 256
& $python .\scripts\eval_brains.py --engine ollama --model $baseline --max-tokens 256
$baselineReport = Join-Path (Read-Host 'Directory printed by the second baseline run') 'report.json'

& $python .\scripts\eval_brains.py --engine ollama --model $candidate --max-tokens 256
& $python .\scripts\eval_brains.py --engine ollama --model $candidate --max-tokens 256
$candidateReport = Join-Path (Read-Host 'Directory printed by the second candidate run') 'report.json'
& $python .\scripts\compare_brains.py $baselineReport $candidateReport
```

Repeat the candidate runs for each additional tag. Append each saved report
path to the comparison command and keep the baseline first.

## Make the decision

Check tool-call accuracy and answer correctness separately. Inspect failed
cases in the saved reports to decide whether any accuracy loss is acceptable.
Lower median first-token time means a quicker start. Higher median decode
tokens/s means faster generation after the first token. Parentheses in timing
columns show measured cases out of all cases. Compare speeds when those
measurements cover the same cases, and repeat warm runs if the result is close.
