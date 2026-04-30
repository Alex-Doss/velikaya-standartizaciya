param(
    [int]$DebounceSeconds = 8,
    [int]$MinIntervalSeconds = 120
)

$ErrorActionPreference = "Stop"

function Get-GitOutput {
    param([string[]]$Arguments)
    $output = & git @Arguments 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw ($output -join [Environment]::NewLine)
    }
    return $output
}

$repoRoot = (Get-GitOutput @("rev-parse", "--show-toplevel") | Select-Object -First 1).Trim()
$publishScript = Join-Path $repoRoot "tools\publish.ps1"

if (-not (Test-Path $publishScript)) {
    throw "publish.ps1 was not found: $publishScript"
}

$script:pending = $false
$script:lastEvent = Get-Date

$watcher = New-Object System.IO.FileSystemWatcher
$watcher.Path = $repoRoot
$watcher.IncludeSubdirectories = $true
$watcher.EnableRaisingEvents = $true
$watcher.Filter = "*.*"

$ignoredPattern = "\\.git\\|\\node_modules\\|\\dist\\|\\build\\|\\__pycache__\\|\\.pytest_cache\\|\\.mypy_cache\\|\\.ruff_cache\\"

$action = {
    $path = $Event.SourceEventArgs.FullPath
    if ($path -match $using:ignoredPattern) {
        return
    }

    $script:pending = $true
    $script:lastEvent = Get-Date
    Write-Host "[watch] Change detected: $path"
}

$registrations = @(
    Register-ObjectEvent -InputObject $watcher -EventName Changed -Action $action
    Register-ObjectEvent -InputObject $watcher -EventName Created -Action $action
    Register-ObjectEvent -InputObject $watcher -EventName Deleted -Action $action
    Register-ObjectEvent -InputObject $watcher -EventName Renamed -Action $action
)

Write-Host "[watch] Auto publisher is watching: $repoRoot"
Write-Host "[watch] Debounce: $DebounceSeconds sec; minimum publish interval: $MinIntervalSeconds sec."
Write-Host "[watch] Keep this terminal open while you want SFTP-like GitHub publishing."

try {
    while ($true) {
        Start-Sleep -Seconds 2
        if (-not $script:pending) {
            continue
        }

        $elapsed = (Get-Date) - $script:lastEvent
        if ($elapsed.TotalSeconds -lt $DebounceSeconds) {
            continue
        }

        $script:pending = $false
        Write-Host "[watch] Publishing pending changes..."
        & powershell -NoProfile -ExecutionPolicy Bypass -File $publishScript -Auto -MinIntervalSeconds $MinIntervalSeconds
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[watch] Publish failed. Fix the error above; watcher will keep running."
        }
    }
} finally {
    foreach ($registration in $registrations) {
        Unregister-Event -SubscriptionId $registration.Id -ErrorAction SilentlyContinue
        Remove-Job -Id $registration.Id -Force -ErrorAction SilentlyContinue
    }
    $watcher.Dispose()
}
