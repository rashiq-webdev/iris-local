param(
    [ValidateSet('List','Loaded','Details','Unload','Gpu')]
    [string]$Action = 'List',
    [ValidateSet('qwen3.5:9b','qwen3.5:4b')]
    [string]$Model = 'qwen3.5:9b'
)
$ErrorActionPreference = 'Stop'
$env:OLLAMA_HOST = '127.0.0.1:11436'
switch ($Action) {
    'List' {
        $catalog = Invoke-RestMethod -TimeoutSec 5 'http://127.0.0.1:11436/api/tags'
        $catalog.models | Where-Object { $_.size -gt 0 -and -not $_.remote_model -and -not $_.remote_host } |
            Select-Object name,size,@{ Name='quantization'; Expression={ $_.details.quantization_level } }
        exit 0
    }
    'Loaded' { ollama ps }
    'Details' { ollama show $Model }
    'Unload' { ollama stop $Model }
    'Gpu' { nvidia-smi --query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu --format=csv }
}
exit $LASTEXITCODE
