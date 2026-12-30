param(
 [Parameter(Mandatory=$true)][string]$Target,
 [string[]]$SshOptions=@(),
 [string]$Remote='origin',
 [ValidateSet('publish','rollback','status')][string]$Action='status'
)
$ErrorActionPreference='Stop'
function Assert-Success { if($LASTEXITCODE -ne 0){throw "Command failed ($LASTEXITCODE)"} }
Push-Location (Join-Path $PSScriptRoot '..')
try {
 if($Action -eq 'publish'){
  $branch=git branch --show-current
  Assert-Success
  $dirty=git status --porcelain
  Assert-Success
  if($branch -ne 'main' -or $dirty){throw 'Commit changes on main first'}
  $sha=git rev-parse HEAD
  Assert-Success
  python -B tests/smoke.py
  Assert-Success
  python -B tests/history.py
  Assert-Success
  git push $Remote "$($sha):refs/heads/main"
  Assert-Success
  $command="deploy $sha"
 } else { $command=$Action }
 ssh @SshOptions $Target "sudo -n /usr/local/sbin/pulse-release $command"
 Assert-Success
} finally { Pop-Location }
