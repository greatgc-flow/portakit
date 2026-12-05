<#
.SYNOPSIS
  One-run four-Office WinMerge acceptance + SHA-256 evidence package.
.DESCRIPTION
  Windows PowerShell 2.0/5.x compatible. Does not uninstall/update applications
  or change global Windows settings. If WinMerge is not managed yet, install
  its pinned recommended profile. If managed, configure only (no base re-download).
  NEVER auto-update an existing version; report its pin mismatch instead.
  Invoke the Office acceptance using separate powershell.exe to isolate exit 2.
  Keeps all evidence locally; never uploads or publishes it.
.PARAMETER Root
  PortaKit-managed root. The default managed directory is relative to this script's repo.
.PARAMETER EvidenceDir
  Must not exist. Default: ../office4-evidence-<unique timestamp>.
.PARAMETER ProbeOnly
  Check COM registration without starting Office; always NOT_VERIFIED (exit 2).
.PARAMETER Python
  Command or path to Python 3.11+ (default python).
.PARAMETER TimeoutSeconds
  Per-Office comparison timeout in seconds, 10 through 600.
.NOTES
  Before real comparisons CLOSE all open Office documents. Office automation may
  attach to an existing desktop process, and the acceptance harness calls Quit.
  Run only on a disposable desktop, never a MES server.
#>
param(
    [string]$Root = "",
    [string]$EvidenceDir = "",
    [string]$Python = "python",
    [int]$TimeoutSeconds = 120,
    [switch]$ProbeOnly
)
# BEGIN generated Office protocol
$officeTimeoutMin = 10
$officeTimeoutMax = 600
$officePass = "PASS"
$officeFail = "FAIL"
$officeNotVerified = "NOT_VERIFIED"
$officePassExit = 0
$officeFailExit = 1
$officeNotVerifiedExit = 2
$officeSidecar = ".sha256.txt"
$officeExecutable = "WinMergeU.exe"
# END generated Office protocol
$ErrorActionPreference = "Stop"
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = Split-Path -Parent $scriptDir
if ($EvidenceDir -eq "") {
    $stamp = (Get-Date -Format "yyyyMMdd-HHmmss")
    $suffix = [Guid]::NewGuid().ToString("N").Substring(0,8)
    $EvidenceDir = Join-Path $repo ("office4-evidence-" + $stamp + "-" + $suffix)
}
$evidencePath = [System.IO.Path]::GetFullPath($EvidenceDir)
$zipPath = $evidencePath + ".zip"
$transcriptPath = $evidencePath + ".runner.log"
$transcript = $false
$result = $officeFailExit
$runStarted = $false
try {
    if ($TimeoutSeconds -lt $officeTimeoutMin -or $TimeoutSeconds -gt $officeTimeoutMax) {
        throw "TimeoutSeconds must be between $officeTimeoutMin and $officeTimeoutMax"
    }
    foreach ($item in @($evidencePath, $zipPath, $transcriptPath, ($zipPath + $officeSidecar))) {
        if (Test-Path -LiteralPath $item) {
            throw "Refusing to overwrite existing evidence: $item"
        }
    }
    Start-Transcript -Path $transcriptPath -Force | Out-Null
    $transcript = $true
    $layout = @(& $Python "-I" (Join-Path $scriptDir "managed_layout.py") "root" "state")
    if ($LASTEXITCODE -ne 0 -or $layout.Count -ne 2) { throw "Unable to read the PortaKit managed layout" }
    if ($Root -eq "") { $Root = [IO.Path]::Combine($repo, $layout[0]) }
    $rootPath = [System.IO.Path]::GetFullPath($Root)
    Write-Host "PORTAKIT OFFICE4 - local acceptance runner"
    Write-Host "REPO: $repo"
    Write-Host "ROOT: $rootPath"
    Write-Host "EVIDENCE: $evidencePath"
    Write-Host "REQUIREMENTS: Python 3.11+, licensed Office desktop, interactive Windows session"
    Write-Host "NOTICE: close all open Office documents before running actual integration"
    Write-Host "NO AUTO-UPDATE / NO UPLOAD / NO GLOBAL SYSTEM CHANGES"
    $toolPath = Join-Path $repo "portakit.py"
    if (-not (Test-Path -LiteralPath $toolPath -PathType Leaf)) {
        throw "portakit.py not found: $toolPath"
    }
    $exe = Join-Path (Join-Path $rootPath "winmerge") $officeExecutable
    $statePath = Join-Path $rootPath $layout[1]
    if ((Test-Path -LiteralPath $statePath) -or (Test-Path -LiteralPath $exe)) {
        Write-Host "CONFIGURE: managed WinMerge only; stale catalog pins require manual update"
        & $Python "-I" $toolPath "--root" $rootPath "configure" "winmerge"
    }
    else {
        Write-Host "INSTALL: pinned WinMerge recommended profile (first installation)"
        & $Python "-I" $toolPath "--root" $rootPath "install" "winmerge" "--recommended"
    }
    if ($LASTEXITCODE -ne 0) { throw "PortaKit installation/configuration failed: exit $LASTEXITCODE" }
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
        throw "WinMergeU.exe missing after configured installation"
    }
    $accept = Join-Path $scriptDir "WinMerge-OfficeAcceptance.ps1"
    $runStarted = $true
    if ($ProbeOnly) {
        Write-Host "MODE: prereq-only registration; all statuses NOT_VERIFIED"
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $accept -WinMergeExe $exe -EvidenceDir $evidencePath -TimeoutSeconds $TimeoutSeconds -ProbeOnly
    }
    else {
        Write-Host "MODE: four real Office COM + WinMerge comparisons"
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $accept -WinMergeExe $exe -EvidenceDir $evidencePath -TimeoutSeconds $TimeoutSeconds
    }
    $result = [int]$LASTEXITCODE
    Write-Host "ACCEPTANCE EXIT: $result ($officePassExit $officePass, $officeFailExit $officeFail, $officeNotVerifiedExit $officeNotVerified)"
}
catch {
    Write-Host ("RUNNER FAIL: " + $_.Exception.Message)
    $result = $officeFailExit
}
finally {
    if ($transcript) {
        try { Stop-Transcript | Out-Null } catch {}
    }
    if (Test-Path -LiteralPath $evidencePath -PathType Container) {
        try {
            Copy-Item -LiteralPath $transcriptPath -Destination (Join-Path $evidencePath "runner-console.log")
        } catch {
            Write-Host ("EVIDENCE WARNING: runner transcript copy failed: " + $_.Exception.Message)
            $result = $officeFailExit
        }
    }
    else {
        # Even if the pre-check stops before Office runs, preserve error evidence.
        try {
            New-Item -ItemType Directory -Path $evidencePath -ErrorAction Stop | Out-Null
            if (Test-Path -LiteralPath $transcriptPath) {
                Copy-Item -LiteralPath $transcriptPath -Destination (Join-Path $evidencePath "runner-console.log")
            }
        } catch {
            Write-Host ("EVIDENCE WARNING: unable to prepare error evidence: " + $_.Exception.Message)
            $result = $officeFailExit
        }
    }
}
try {
    Write-Host "PACKAGING: synthetic fixtures, CSV, reports and console transcripts"
    $packer = Join-Path $scriptDir "package_office_evidence.py"
    & $Python "-I" $packer "--evidence" $evidencePath "--zip" $zipPath "--exit-code" $result
    if ($LASTEXITCODE -ne 0) {
        Write-Host "PACKAGING FAILED; source evidence remains at $evidencePath"
        exit $officeFailExit
    }
    Write-Host "ZIP: $zipPath"
    Write-Host "SHA256: $zipPath$officeSidecar"
    # Validate the sealed ZIP independently, including manifest entries,
    # application results, and the extracted semantic HTML proof if PASS.
    $verifier = Join-Path $scriptDir "verify_office_evidence.py"
    & $Python "-I" $verifier "--zip" $zipPath
    if ($LASTEXITCODE -ne 0) {
        throw "INDEPENDENT_VERIFICATION_FAILED: packaged Office evidence is not valid"
    }
    Write-Host "EVIDENCE VALIDATION: PASS (archive integrity only; not Office status)"
}
catch {
    Write-Host ("PACKAGING FAILED: " + $_.Exception.Message)
    exit $officeFailExit
}
Write-Host "FINAL EXIT: $result"
exit $result
