# CORPORA AI baseline check (milestone M0).
# Run from the repository root:  powershell -ExecutionPolicy Bypass -File .\scripts\baseline.ps1
# It never changes your code. It writes baseline-report.md in the repository root.
# Check that file for anything private before sharing it.

param(
  [string]$HealthUrl = "https://corpora-ai-tr2j.onrender.com/api/v1/health",
  [switch]$SkipDocker
)

$ErrorActionPreference = "Continue"
$root = (Get-Location).Path
$report = Join-Path $root "baseline-report.md"
$results = New-Object System.Collections.ArrayList
"# Baseline report`nRun: $(Get-Date -Format 'yyyy-MM-dd HH:mm')`n" | Set-Content $report

function Add-Result($name, $status, $note) {
  [void]$results.Add([pscustomobject]@{ Check = $name; Result = $status; Note = $note })
  $colour = switch ($status) { "PASS" { "Green" } "FAIL" { "Red" } default { "Yellow" } }
  Write-Host ("{0,-9} {1}  {2}" -f $status, $name, $note) -ForegroundColor $colour
}

function Run-Step($name, $dir, [scriptblock]$command, [int[]]$okCodes = @(0)) {
  $path = Join-Path $root $dir
  if (-not (Test-Path $path)) { Add-Result $name "NOT RUN" "folder '$dir' not found"; return }
  Write-Host "`n== $name" -ForegroundColor Cyan
  Push-Location $path
  $output = & $command 2>&1 | Out-String
  $code = $LASTEXITCODE
  Pop-Location
  $tail = ($output -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -Last 12) -join "`n"
  $status = if ($okCodes -contains $code) { "PASS" } else { "FAIL" }
  Add-Content $report "`n## $name : $status (exit $code)`n``````n$tail`n``````"
  Add-Result $name $status "exit $code"
}

# 1. Repository
Write-Host "== Repository" -ForegroundColor Cyan
$head = (git log -1 --oneline 2>&1) -join " "
$dirty = @(git status --short 2>&1).Count
Add-Content $report "## Repository`nHEAD: $head`nUncommitted files: $dirty`n"
Add-Result "Git state" $(if ($dirty -eq 0) { "PASS" } else { "FAIL" }) "$dirty uncommitted file(s); HEAD $head"

# 2. Secrets must not be tracked
$tracked = git ls-files 2>&1
$envTracked = @($tracked | Where-Object { $_ -match '(^|/)\.env$' })
Add-Result "No .env tracked" $(if ($envTracked.Count -eq 0) { "PASS" } else { "FAIL" }) ($envTracked -join ", ")
git grep -nE "AIza[0-9A-Za-z_-]{30,}|gsk_[0-9A-Za-z]{20,}" -- . ":!*.lock" *> $null
Add-Result "No API keys in tracked files" $(if ($LASTEXITCODE -eq 1) { "PASS" } else { "FAIL" }) "pattern scan for Gemini and Groq keys"

# 3. Database
if ($SkipDocker) {
  Add-Result "Docker database" "NOT RUN" "skipped by -SkipDocker"
} else {
  Run-Step "Docker compose up" "." { docker compose up -d }
  Start-Sleep -Seconds 8
  Run-Step "Database is healthy" "." { docker compose ps }
}

# 4. Backend
Run-Step "Backend: uv sync --locked" "backend" { uv sync --locked }
Run-Step "Backend: ruff check" "backend" { uv run ruff check . }
Run-Step "Backend: ruff format --check" "backend" { uv run ruff format --check . }
Run-Step "Backend: alembic upgrade head" "backend" { uv run alembic upgrade head }
Run-Step "Backend: alembic check (models match migrations)" "backend" { uv run alembic check }
Run-Step "Backend: pytest" "backend" { uv run pytest -q }

# 5. Frontend
Run-Step "Frontend: npm ci" "frontend" { npm ci }
Run-Step "Frontend: typecheck" "frontend" { npm run typecheck }
Run-Step "Frontend: lint" "frontend" { npm run lint }
Run-Step "Frontend: tests" "frontend" { npm test }
Run-Step "Frontend: production build" "frontend" { npm run build }

# 6. Live deployment
try {
  $health = Invoke-RestMethod -Uri $HealthUrl -TimeoutSec 60
  Add-Result "Live health check" $(if ($health.status -eq "ok") { "PASS" } else { "FAIL" }) "environment: $($health.environment)"
} catch {
  Add-Result "Live health check" "FAIL" $_.Exception.Message
}

# Summary
$summary = $results | Format-Table -AutoSize | Out-String
Write-Host "`n===== SUMMARY =====" -ForegroundColor Cyan
Write-Host $summary
$counts = $results | Group-Object Result | ForEach-Object { "$($_.Name): $($_.Count)" }
Write-Host ($counts -join "   ")
Add-Content $report "`n# Summary`n``````n$summary`n``````"
Write-Host "`nSaved to $report. Paste the SUMMARY table (and any FAIL details from the report) to Claude."
