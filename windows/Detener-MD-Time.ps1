# Detener MD-Time: para el contenedor y, si lo encendió MD-Time y no queda otro, apaga Docker Desktop.
# Windows PowerShell 5.1, sin permisos de administrador. No toca otros contenedores ni mata procesos.
# -Silencioso: sin el mensaje final de éxito (lo usa el botón ⏻ de la app); los errores y el aviso de trabajos en curso siguen.
param([switch]$Silencioso)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

$Container = 'md-time-app-1'
$PortInner = 8765   # el de dentro del contenedor; el de fuera lo da Docker (8780 o el siguiente libre)
$AppDir    = Join-Path $env:LOCALAPPDATA 'MD-Time'
$LogFile   = Join-Path $AppDir 'md-time.log'
$FlagFile  = Join-Path $AppDir 'docker-encendido-por-md-time.flag'

New-Item -ItemType Directory -Path $AppDir -Force | Out-Null

function Write-Log([string]$Msg) {
    try {
        if ((Test-Path -LiteralPath $LogFile) -and (Get-Item -LiteralPath $LogFile).Length -gt 200KB) {
            Move-Item -LiteralPath $LogFile -Destination "$LogFile.old" -Force
        }
        $line = '{0} [detener] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Msg
        Add-Content -LiteralPath $LogFile -Value $line -Encoding UTF8
    } catch { }
}

$script:Mutex = $null
$script:Owned = $false

# Suelta el mutex una sola vez, para que otro clic en ⏻ funcione mientras el aviso sigue abierto.
function Release-Lock {
    if ($script:Owned -and $script:Mutex) {
        $script:Owned = $false
        try { $script:Mutex.ReleaseMutex() } catch { }
    }
}

# Cuadro de mensaje delante de las demás ventanas (el dueño invisible va siempre encima).
function Show-Box([string]$Msg, [string]$Buttons, [string]$Icon, [string]$Default = 'Button1') {
    $owner = New-Object System.Windows.Forms.Form
    try {
        $owner.TopMost = $true
        $owner.ShowInTaskbar = $false
        $owner.FormBorderStyle = 'None'
        $owner.StartPosition = 'CenterScreen'
        $owner.Size = New-Object System.Drawing.Size(1, 1)
        $owner.Show()
        $owner.Activate()
        return [System.Windows.Forms.MessageBox]::Show($owner, $Msg, 'Detener MD-Time', $Buttons, $Icon, $Default)
    } finally { $owner.Dispose() }
}

# Los avisos de Show-Msg son siempre el final del programa: se suelta el mutex antes de mostrarlos.
function Show-Msg([string]$Msg, [string]$Icon = 'Information') {
    Write-Log $Msg
    if ($Silencioso -and $Icon -eq 'Information') { return }
    Release-Lock
    [void](Show-Box $Msg 'OK' $Icon)
}

function Invoke-Native([string]$Exe, [string]$ArgLine, [int]$TimeoutSec) {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Exe
    $psi.Arguments = $ArgLine
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8   # docker inspect escribe UTF-8; sin esto PowerShell 5.1 usa la página OEM
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    $p = [System.Diagnostics.Process]::Start($psi)
    $out = $p.StandardOutput.ReadToEndAsync()
    $err = $p.StandardError.ReadToEndAsync()
    if (-not $p.WaitForExit($TimeoutSec * 1000)) {
        try { $p.Kill() } catch { }   # solo el proceso propio que se pasó de tiempo
        return [pscustomobject]@{ Code = -1; Out = ''; TimedOut = $true }
    }
    $p.WaitForExit()
    return [pscustomobject]@{ Code = $p.ExitCode; Out = ($out.Result + $err.Result).Trim(); TimedOut = $false }
}

# Puerto de 127.0.0.1 con que el contenedor está publicado ahora, o $null (parado, sin puertos, ilegible).
function Get-LivePort([string]$Docker) {
    $r = Invoke-Native $Docker "inspect $Container" 15
    if ($r.Code -ne 0) { return [pscustomobject]@{ Existe = $false; Corre = $false; Puerto = $null } }
    try { $ci = ($r.Out | ConvertFrom-Json); if ($ci -is [System.Array]) { $ci = $ci[0] } } catch { return [pscustomobject]@{ Existe = $true; Corre = $true; Puerto = $null } }
    $corre = ($ci.State.Running -eq $true)
    $puerto = $null
    $prop = if ($ci.NetworkSettings.Ports) { $ci.NetworkSettings.Ports.PSObject.Properties["$PortInner/tcp"] } else { $null }
    if ($prop -and $prop.Value) {
        foreach ($b in @($prop.Value)) {
            $n = 0
            if ($b.HostIp -eq '127.0.0.1' -and [int]::TryParse("$($b.HostPort)", [ref]$n) -and $n -ge 1 -and $n -le 65535) { $puerto = $n; break }
        }
    }
    return [pscustomobject]@{ Existe = $true; Corre = $corre; Puerto = $puerto }
}

function Get-DockerExe {
    $cmd = Get-Command 'docker.exe' -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $alt = Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin\docker.exe'
    if (Test-Path -LiteralPath $alt) { return $alt }
    return $null
}

$script:Mutex = New-Object System.Threading.Mutex($false, 'Local\MD-Time-Detener')
try {
    try { $script:Owned = $script:Mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $script:Owned = $true }
    if (-not $script:Owned) { exit 0 }

    Write-Log 'Inicio'
    $docker = Get-DockerExe
    if (-not $docker) { Show-Msg 'Docker no está instalado; no hay nada que detener.'; exit 0 }

    $engine = Invoke-Native $docker 'info --format {{.ServerVersion}}' 15
    if ($engine.Code -ne 0) {
        if (Test-Path -LiteralPath $FlagFile) { Remove-Item -LiteralPath $FlagFile -Force }
        Show-Msg 'Docker no está en marcha; MD-Time ya está detenido.'
        exit 0
    }

    # ¿Hay trabajos activos? Solo se pregunta si el contenedor corre, en su puerto real.
    $info = Get-LivePort $docker
    $active = 0
    $noSePudo = $false
    if ($info.Corre) {
        if ($info.Puerto) {
            try {
                $r = Invoke-WebRequest -Uri "http://127.0.0.1:$($info.Puerto)/api/jobs?limit=50" -UseBasicParsing -TimeoutSec 3
                $jobs = $r.Content | ConvertFrom-Json
                foreach ($j in $jobs) {
                    if ($j.status -in @('running', 'queued')) { $active++ }
                    foreach ($x in @($j.retries)) { if ($x.status -in @('running', 'queued')) { $active++ } }
                }
            } catch { $noSePudo = $true }
        } else {
            $noSePudo = $true
        }
    }
    if ($noSePudo) {
        Write-Log 'No pude consultar los trabajos con el contenedor en marcha'
        $ans = Show-Box (
            "No pude comprobar si hay descargas o conversiones en curso. Si las hay, se interrumpirán al detener MD-Time.`n`n¿Detener de todos modos?") 'YesNo' 'Warning' 'Button2'
        if ($ans -ne 'Yes') { Write-Log 'Cancelado por el usuario'; exit 0 }
    }
    if ($active -gt 0) {
        $ans = Show-Box (
            "Hay $active descargas o conversiones en curso. Si detienes MD-Time ahora se interrumpirán.`n`n¿Detener de todos modos?") 'YesNo' 'Warning' 'Button2'
        if ($ans -ne 'Yes') { Write-Log 'Cancelado por el usuario'; exit 0 }
    }

    $state = Invoke-Native $docker "inspect --format {{.State.Running}} $Container" 15
    if ($state.Code -eq 0 -and $state.Out -eq 'true') {
        $st = Invoke-Native $docker "stop -t 30 $Container" 60
        if ($st.Code -ne 0) {
            Show-Msg "No pude detener el contenedor $Container. Revisa Docker Desktop." 'Error'
            exit 1
        }
        Write-Log 'Contenedor detenido'
    } else {
        Write-Log 'El contenedor ya estaba detenido'
    }

    # Apagar Docker Desktop solo si lo encendió MD-Time y no queda ningún otro contenedor en marcha.
    $note = 'MD-Time detenido.'
    $noteIcon = 'Information'
    if (Test-Path -LiteralPath $FlagFile) {
        $ps = Invoke-Native $docker 'ps -q' 15
        if ($ps.Code -eq 0 -and -not $ps.Out) {
            $off = Invoke-Native $docker 'desktop stop' 120
            if ($off.Code -eq 0) {
                Remove-Item -LiteralPath $FlagFile -Force
                $note = 'MD-Time detenido y Docker Desktop apagado.'
            } else {
                Write-Log "docker desktop stop código $($off.Code)"
                $note = 'MD-Time detenido. No pude apagar Docker Desktop; ciérralo a mano si quieres.'
                $noteIcon = 'Warning'
            }
        } else {
            $note = 'MD-Time detenido. Docker Desktop sigue encendido porque hay otros contenedores en marcha.'
        }
    }
    Show-Msg $note $noteIcon
} catch {
    Show-Msg "Error inesperado: $($_.Exception.Message)" 'Error'
    exit 1
} finally {
    Release-Lock
    $script:Mutex.Dispose()
}
