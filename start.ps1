$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$env:PYTHONUTF8 = '1'
$address = 'http://127.0.0.1:8765'
function Test-MaasLocalService {
    try {
        $client = New-Object System.Net.WebClient
        $client.Proxy = $null
        $state = $client.DownloadString("$address/api/health") | ConvertFrom-Json
        return $state.service -eq 'maas-lab'
    }
    catch { return $false }
    finally { if ($client) { $client.Dispose() } }
}
if (-not (Test-MaasLocalService)) {
    $job = Start-Process -FilePath $python -WorkingDirectory $root -WindowStyle Hidden -ArgumentList @('-u', 'lab.py', 'serve') -RedirectStandardOutput (Join-Path $root 'runtime\local.log') -RedirectStandardError (Join-Path $root 'runtime\local.err') -PassThru
    for ($i = 0; $i -lt 45; $i++) {
        Start-Sleep -Milliseconds 500
        if ($job.HasExited) { throw "The service stopped. See runtime\local.err" }
        if (Test-MaasLocalService) { break }
    }
}
if (-not (Test-MaasLocalService)) { throw 'Local service unavailable' }
Write-Output $address
