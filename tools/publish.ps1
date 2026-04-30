param(
    [string]$Message = "",
    [switch]$Auto,
    [int]$MinIntervalSeconds = 120
)

$ErrorActionPreference = "Stop"

function Write-PublishLog {
    param([string]$Text)
    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Write-Host "[$timestamp] $Text"
}

function Get-GitOutput {
    param([string[]]$Arguments)

    $previousErrorActionPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $output = & git @Arguments 2>&1
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previousErrorActionPreference
    }

    if ($exitCode -ne 0) {
        throw ($output | Out-String)
    }
    return $output
}

function Invoke-GitPush {
    param([string]$BranchName)

    $token = $env:GITHUB_TOKEN
    if (-not $token) {
        $token = $env:GH_TOKEN
    }

    if ($token) {
        $basic = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("x-access-token:$token"))
        & git -c "http.extraHeader=AUTHORIZATION: basic $basic" push -u origin $BranchName
    } else {
        & git push -u origin $BranchName
    }
}

$repoRoot = (Get-GitOutput @("rev-parse", "--show-toplevel") | Select-Object -First 1).Trim()
Set-Location $repoRoot

$gitDir = (Get-GitOutput @("rev-parse", "--git-dir") | Select-Object -First 1).Trim()
if (-not [System.IO.Path]::IsPathRooted($gitDir)) {
    $gitDir = Join-Path $repoRoot $gitDir
}

$lockPath = Join-Path $gitDir "auto-publish.lock"
$stampPath = Join-Path $gitDir "auto-publish.timestamp"

if ($Auto) {
    if (Test-Path $lockPath) {
        $lockAge = (Get-Date) - (Get-Item $lockPath).LastWriteTime
        if ($lockAge.TotalMinutes -lt 10) {
            Write-PublishLog "Auto publish is already running."
            exit 0
        }
    }

    if (Test-Path $stampPath) {
        $lastRunText = Get-Content $stampPath -ErrorAction SilentlyContinue | Select-Object -First 1
        $lastRun = [DateTime]::MinValue
        if ([DateTime]::TryParse($lastRunText, [ref]$lastRun)) {
            $elapsed = (Get-Date) - $lastRun
            if ($elapsed.TotalSeconds -lt $MinIntervalSeconds) {
                Write-PublishLog "Auto publish skipped by interval guard."
                exit 0
            }
        }
    }
}

try {
    if ($Auto) {
        Set-Content -Path $lockPath -Value (Get-Date).ToString("o") -Encoding UTF8
    }

    $branch = (Get-GitOutput @("branch", "--show-current") | Select-Object -First 1).Trim()
    if (-not $branch) {
        throw "Current branch is not detected."
    }

    $remotes = Get-GitOutput @("remote")
    if ($remotes -notcontains "origin") {
        throw "Git remote 'origin' is not configured."
    }

    $statusBefore = & git status --porcelain
    if (-not $statusBefore) {
        Write-PublishLog "No changes to publish."
        if ($Auto) {
            Set-Content -Path $stampPath -Value (Get-Date).ToString("o") -Encoding UTF8
        }
        exit 0
    }

    Get-GitOutput @("add", "-A") | Out-Null

    $statusAfterAdd = & git status --porcelain
    if (-not $statusAfterAdd) {
        Write-PublishLog "No staged changes to publish."
        if ($Auto) {
            Set-Content -Path $stampPath -Value (Get-Date).ToString("o") -Encoding UTF8
        }
        exit 0
    }

    if (-not $Message) {
        if ($Auto) {
            $Message = "Auto publish from Cursor $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
        } else {
            $Message = "Publish project updates $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
        }
    }

    Get-GitOutput @("commit", "-m", $Message) | Out-Null

    $upstream = & git rev-parse --abbrev-ref --symbolic-full-name "@{u}" 2>$null
    if ($LASTEXITCODE -eq 0 -and $upstream) {
        & git pull --rebase --autostash origin $branch
        if ($LASTEXITCODE -ne 0) {
            throw "git pull --rebase failed. Resolve conflicts and run the publish task again."
        }
    }

    Invoke-GitPush -BranchName $branch
    if ($LASTEXITCODE -ne 0) {
        throw "git push failed. Check GitHub authentication in Cursor or Git Credential Manager."
    }

    if ($Auto) {
        Set-Content -Path $stampPath -Value (Get-Date).ToString("o") -Encoding UTF8
    }

    Write-PublishLog "Published changes to origin/$branch."
} finally {
    if ($Auto -and (Test-Path $lockPath)) {
        Remove-Item -Path $lockPath -Force
    }
}
