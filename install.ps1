# Run from an extracted Penny Protocol folder in Windows PowerShell.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath 'compose.yaml')) { throw 'Extract the entire Penny Protocol ZIP first.' }

function Find-Docker {
    $cmd = Get-Command docker.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidate = Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin\docker.exe'
    if (Test-Path -LiteralPath $candidate) { return $candidate }
}
$docker = Find-Docker
if (-not $docker) {
    if (-not (Get-Command winget.exe -ErrorAction SilentlyContinue)) {
        throw 'Install Docker Desktop from https://docs.docker.com/desktop/setup/install/windows-install/ then rerun this file.'
    }
    Write-Host 'Installing official Docker Desktop using Windows Package Manager. Review any prompts.'
    & winget.exe install --id Docker.DockerDesktop --exact --source winget
    if ($LASTEXITCODE -ne 0) { throw 'Docker installation did not complete. Check the installer, restart Windows if requested, and rerun.' }
    $docker = Find-Docker
    if (-not $docker) { throw 'Restart Windows or reopen PowerShell, then rerun this file.' }
}

& $docker compose version
if ($LASTEXITCODE -ne 0) { throw 'Docker Compose v2 is required. Update Docker Desktop and rerun.' }

function Test-DockerReady {
    $previous = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & $docker info --format '{{.OSType}}' 2>$null | Out-Null
        return ($LASTEXITCODE -eq 0)
    } finally { $ErrorActionPreference = $previous }
}
if (-not (Test-DockerReady)) {
    $desktop = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    if (Test-Path -LiteralPath $desktop) { Start-Process -FilePath $desktop }
    Write-Host 'Open Docker Desktop, review its terms, finish WSL 2 setup if prompted, and wait for the engine.'
    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 5
        if (Test-DockerReady) { $ready = $true; break }
    }
    if (-not $ready) { throw 'Docker is not ready. Finish setup (restart if requested), then rerun.' }
}
$osType = & $docker info --format '{{.OSType}}'
if ($LASTEXITCODE -ne 0 -or $osType -ne 'linux') { throw 'Switch Docker Desktop to Linux containers and rerun.' }
& $docker compose up --build -d
if ($LASTEXITCODE -ne 0) { throw 'Penny Protocol could not start. Check the Docker output above and port 8080.' }
for ($i = 0; $i -lt 30; $i++) {
    try {
        $response = Invoke-WebRequest -Uri 'http://localhost:8080/api/state' -UseBasicParsing -TimeoutSec 3
        if ($response.StatusCode -eq 200) {
            Write-Host 'Penny Protocol is ready at http://localhost:8080'
            Start-Process 'http://localhost:8080'
            exit 0
        }
    } catch { Start-Sleep -Seconds 2 }
}
throw 'The container was started but the API did not respond. Run docker compose logs penny.'
