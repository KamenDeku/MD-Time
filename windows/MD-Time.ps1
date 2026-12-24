# MD-Time: abre la app con Docker. Windows PowerShell 5.1, sin permisos de administrador.
# Enciende Docker Desktop si hace falta, arranca el contenedor ya creado y abre la ventana.
# Puerto: prefiere 127.0.0.1:8780; si está ocupado usa el siguiente libre hasta 8789 (el 8765 de Windows lo usa otro programa).
# -SinVentana: no abre ninguna ventana (lo usa el botón ⏻ de la app, que ya está abierta); el aviso de progreso se mantiene.
param([switch]$SinVentana)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$Container   = 'md-time-app-1'
$PortPref    = 8780
$PortMax     = 8789
$PortInner   = 8765          # el de dentro del contenedor; no cambia
$Port        = $PortPref     # el real se decide más abajo
$AppDir      = Join-Path $env:LOCALAPPDATA 'MD-Time'
$LogFile     = Join-Path $AppDir 'md-time.log'
$FlagFile    = Join-Path $AppDir 'docker-encendido-por-md-time.flag'
$PortFile    = Join-Path $AppDir 'ultimo-puerto.txt'
$DockerWaitS = 180
$AppWaitS    = 60
$ColdWaitS   = 90          # tope total de reintentos si el contenedor sale nada más arrancar (Docker recién encendido)
$ColdShortS  = 15          # mismo plazo si Docker ya estaba encendido: un error permanente no debe hacer esperar
$CheckEveryS = 3           # cada cuánto se mira si el contenedor sigue vivo mientras se espera a la app
$WslExe      = Join-Path $env:SystemRoot 'System32\wsl.exe'
$BusyPattern = 'port is already allocated|Ports are not available|address already in use|Only one usage of each socket address'
$script:Cancelled = $false
$script:Form = $null
$script:Mutex = $null
$script:Owned = $false

New-Item -ItemType Directory -Path $AppDir -Force | Out-Null

function Write-Log([string]$Msg) {
    try {
        if ((Test-Path -LiteralPath $LogFile) -and (Get-Item -LiteralPath $LogFile).Length -gt 200KB) {
            Move-Item -LiteralPath $LogFile -Destination "$LogFile.old" -Force
        }
        $line = '{0} [iniciar] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Msg
        Add-Content -LiteralPath $LogFile -Value $line -Encoding UTF8
    } catch { }
}

# Suelta el mutex una sola vez: así, mientras el aviso sigue abierto, otro clic en ⏻ puede arrancar.
function Release-Lock {
    if ($script:Owned -and $script:Mutex) {
        $script:Owned = $false
        try { $script:Mutex.ReleaseMutex() } catch { }
    }
}

# Aviso de error delante de las demás ventanas (el dueño invisible va siempre encima).
function Show-Error([string]$Msg) {
    Write-Log "ERROR: $Msg"
    if ($script:Form) { $script:Form.Hide() }
    Release-Lock
    $owner = New-Object System.Windows.Forms.Form
    try {
        $owner.TopMost = $true
        $owner.ShowInTaskbar = $false
        $owner.FormBorderStyle = 'None'
        $owner.StartPosition = 'CenterScreen'
        $owner.Size = New-Object System.Drawing.Size(1, 1)
        $owner.Show()
        $owner.Activate()
        [void][System.Windows.Forms.MessageBox]::Show($owner, $Msg, 'MD-Time', 'OK', 'Error')
    } finally { $owner.Dispose() }
}

# Espera sin congelar la ventana; devuelve $false si el usuario canceló.
function Wait-Ui([int]$Ms) {
    $end = [DateTime]::UtcNow.AddMilliseconds($Ms)
    while ([DateTime]::UtcNow -lt $end) {
        [System.Windows.Forms.Application]::DoEvents()
        if ($script:Cancelled) { return $false }
        Start-Sleep -Milliseconds 50
    }
    return (-not $script:Cancelled)
}

# Ejecuta un programa con tiempo máximo. Solo se termina el proceso propio que se pasó de tiempo.
function Invoke-Native([string]$Exe, [string]$ArgLine, [int]$TimeoutSec, [hashtable]$EnvVars = @{}) {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Exe
    $psi.Arguments = $ArgLine
    $psi.UseShellExecute = $false
    foreach ($k in $EnvVars.Keys) { $psi.EnvironmentVariables[$k] = [string]$EnvVars[$k] }
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8   # docker inspect escribe UTF-8; sin esto PowerShell 5.1 usa la página OEM
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    $p = [System.Diagnostics.Process]::Start($psi)
    $out = $p.StandardOutput.ReadToEndAsync()
    $err = $p.StandardError.ReadToEndAsync()
    $end = [DateTime]::UtcNow.AddSeconds($TimeoutSec)
    while (-not $p.HasExited) {
        if ([DateTime]::UtcNow -gt $end -or $script:Cancelled) {
            try { $p.Kill() } catch { }
            return [pscustomobject]@{ Code = -1; Out = ''; TimedOut = $true }
        }
        [System.Windows.Forms.Application]::DoEvents()
        Start-Sleep -Milliseconds 50
    }
    $p.WaitForExit()
    return [pscustomobject]@{ Code = $p.ExitCode; Out = ($out.Result + $err.Result).Trim(); TimedOut = $false }
}

# Primera línea no vacía de lo que dijo un programa, recortada a 200 caracteres.
function Get-FirstLine([string]$Text) {
    foreach ($l in @("$Text" -split '\r?\n')) {
        $t = $l.Trim()
        if ($t) { if ($t.Length -gt 200) { return $t.Substring(0, 200) }; return $t }
    }
    return '(sin mensaje)'
}

function Get-DockerExe {
    $cmd = Get-Command 'docker.exe' -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $alt = Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin\docker.exe'
    if (Test-Path -LiteralPath $alt) { return $alt }
    return $null
}

# 'mdtime' = responde MD-Time; 'otro' = algo responde pero no es MD-Time; 'nada' = sin respuesta.
function Test-App([int]$P) {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$P/api/health" -UseBasicParsing -TimeoutSec 2
        $j = $r.Content | ConvertFrom-Json
        if ($j.status -eq 'ok' -and ($j.PSObject.Properties.Name -contains 'yt_dlp')) { return 'mdtime' }
        return 'otro'
    } catch {
        if ($_.Exception.Response) { return 'otro' }
        return 'nada'
    }
}

# Libre = se puede escuchar de verdad en 127.0.0.1 (no basta con que nadie conteste: otro programa puede escuchar y no ser MD-Time).
function Test-PortFree([int]$P) {
    $l = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $P)
    $l.ExclusiveAddressUse = $true
    try { $l.Start(); return $true } catch { return $false } finally { try { $l.Stop() } catch { } }
}

# Primer puerto libre de 8780 a 8789 que no esté en $Skip; $null si no queda ninguno.
function Find-FreePort([int[]]$Skip) {
    foreach ($c in $PortPref..$PortMax) {
        if ($Skip -contains $c) { continue }
        if (Test-PortFree $c) { return $c }
    }
    return $null
}

# Último puerto con el que arrancó MD-Time; $PortPref si no hay archivo o no es un puerto. Un valor fuera del rango
# actual (p. ej. el 8767 de la versión anterior) se devuelve igual: el camino rápido lo comprueba y, si no responde, sigue el arranque normal.
function Get-LastPort {
    try {
        $t = (Get-Content -LiteralPath $PortFile -TotalCount 1 -ErrorAction Stop).Trim()
        $n = 0
        if ([int]::TryParse($t, [ref]$n) -and $n -ge 1 -and $n -le 65535) { return $n }
    } catch { }
    return $PortPref
}

function Save-LastPort([int]$P) {
    try { Set-Content -LiteralPath $PortFile -Value "$P" -Encoding ASCII } catch { Write-Log 'No pude guardar el último puerto' }
}

# Puerto de 127.0.0.1 publicado para el 8765 interno, o $null. $PortsObj sale de «docker inspect»
# (NetworkSettings.Ports si corre, HostConfig.PortBindings si no).
function Get-HostPort($PortsObj) {
    if (-not $PortsObj) { return $null }
    $prop = $PortsObj.PSObject.Properties["$PortInner/tcp"]
    if (-not $prop -or -not $prop.Value) { return $null }
    foreach ($b in @($prop.Value)) {
        $n = 0
        if ($b.HostIp -eq '127.0.0.1' -and [int]::TryParse("$($b.HostPort)", [ref]$n) -and $n -ge 1 -and $n -le 65535) { return $n }
    }
    return $null
}

# Estado del contenedor: $null si no existe o no se pudo leer.
function Get-ContainerInfo([string]$Docker) {
    $r = Invoke-Native $Docker "inspect $Container" 15
    if ($script:Cancelled -or $r.Code -ne 0) { return $null }
    try { $ci = ($r.Out | ConvertFrom-Json); if ($ci -is [System.Array]) { $ci = $ci[0] } } catch { return $null }
    if (-not $ci -or -not $ci.State) { return $null }
    $running = ($ci.State.Running -eq $true)
    $labels = $ci.Config.Labels
    $lab = { param($k) if ($labels) { $p = $labels.PSObject.Properties[$k]; if ($p) { return "$($p.Value)" } }; return '' }
    return [pscustomobject]@{
        Running    = $running
        ExitCode   = $ci.State.ExitCode
        Status     = "$($ci.State.Status)"
        LivePort   = (Get-HostPort $ci.NetworkSettings.Ports)
        ConfigPort = (Get-HostPort $ci.HostConfig.PortBindings)
        Distro     = (& $lab 'desktop.docker.io/wsl-distro')
        WorkDir    = (& $lab 'com.docker.compose.project.working_dir')
        Project    = (& $lab 'com.docker.compose.project')
        Files      = (& $lab 'com.docker.compose.project.config_files')
    }
}

# Con -SinVentana (botón ⏻ de una página ya abierta en 8780) solo se abre ventana si la dirección cambió.
function Open-App([int]$P, [int]$Last) {
    if ($SinVentana -and $P -eq $PortPref -and $Last -eq $PortPref) { Write-Log 'Sin ventana: no se abre'; return }
    if ($SinVentana) { Write-Log "Sin ventana, pero la dirección cambió: se abre en el puerto $P" }
    Write-Log "Abriendo la ventana en el puerto $P"
    $BaseUrl = "http://127.0.0.1:$P/"
    $args1 = "--app=$BaseUrl"
    $edge = Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'
    $edge2 = Join-Path $env:ProgramFiles 'Microsoft\Edge\Application\msedge.exe'
    $chrome = Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'
    $chrome2 = Join-Path ${env:ProgramFiles(x86)} 'Google\Chrome\Application\chrome.exe'
    $chrome3 = Join-Path $env:LOCALAPPDATA 'Google\Chrome\Application\chrome.exe'
    foreach ($exe in @($edge, $edge2, $chrome, $chrome2, $chrome3)) {
        if ($exe -and (Test-Path -LiteralPath $exe)) {
            Start-Process -FilePath $exe -ArgumentList $args1
            return
        }
    }
    Start-Process $BaseUrl
}

# Aviso pequeño con botón de cancelar.
function New-Splash {
    $f = New-Object System.Windows.Forms.Form
    $f.Text = 'MD-Time'
    $f.Size = New-Object System.Drawing.Size(320, 120)
    $f.StartPosition = 'CenterScreen'
    $f.FormBorderStyle = 'FixedDialog'
    $f.MaximizeBox = $false
    $f.MinimizeBox = $false
    $f.TopMost = $true
    $f.ControlBox = $false
    $l = New-Object System.Windows.Forms.Label
    $l.Name = 'estado'
    $l.Text = 'Iniciando MD-Time…'
    $l.AutoSize = $false
    $l.Size = New-Object System.Drawing.Size(290, 36)
    $l.Location = New-Object System.Drawing.Point(12, 12)
    $b = New-Object System.Windows.Forms.Button
    $b.Text = 'Cancelar'
    $b.Size = New-Object System.Drawing.Size(90, 26)
    $b.Location = New-Object System.Drawing.Point(212, 54)
    $b.Add_Click({ $script:Cancelled = $true })
    $f.Controls.Add($l)
    $f.Controls.Add($b)
    return $f
}

function Set-Status([string]$Text) {
    Write-Log $Text
    $script:Form.Controls['estado'].Text = $Text
    [System.Windows.Forms.Application]::DoEvents()
}

# Valida una ruta de Linux (carpeta o archivo) leída de las etiquetas del contenedor: absoluta, sin espacios
# ni comillas ni «..», para pasarla a wsl.exe sin ambigüedad de comillas.
function Test-LinuxPath([string]$P) {
    return ($P -match '^/[A-Za-z0-9._/+@-]+$' -and $P -notmatch '(^|/)\.\.(/|$)')
}

# Ruta de Windows leída de las etiquetas del contenedor: unidad con letra, sin red, comillas ni «..».
function Test-WinPath([string]$P) {
    return ($P -match '^[A-Za-z]:\\[^"<>|?*\x00-\x1f]*$' -and $P -notmatch '(^|\\)\.\.(\\|$)')
}

function Test-WinDentro([string]$Hijo, [string]$Padre) {
    return $Hijo.TrimEnd('\').ToLowerInvariant().StartsWith($Padre.TrimEnd('\').ToLowerInvariant() + '\')
}

# Recrear un contenedor creado desde una carpeta de Windows (C:\...): docker.exe directo, sin pasar por otra consola,
# con la carpeta del proyecto y los archivos de compose de las etiquetas (que tienen que existir y estar dentro de ella).
# Devuelve @{Ok; Msg; Exe; Args; Env}. Sin construir ni descargar nada.
function Resolve-WinRecreate($ci, [int]$P, [string]$Docker) {
    $fallo = { param($m) [pscustomobject]@{ Ok = $false; Msg = $m; Exe = $null; Args = $null; Env = @{} } }
    $manual = 'Abre Instalar.cmd (en la carpeta de MD-Time) para volver a prepararlo.'
    $wd = "$($ci.WorkDir)".Replace('/', '\').TrimEnd('\')
    if (-not (Test-WinPath $wd) -or $wd -match '^[A-Za-z]:\\?$') { return (& $fallo "No sé la carpeta de MD-Time o su ruta no es válida. $manual") }
    if (-not (Test-Path -LiteralPath $wd -PathType Container)) { return (& $fallo "La carpeta de MD-Time ($wd) ya no existe. $manual") }
    if ($ci.Project -notmatch '^[a-z0-9][a-z0-9_-]*$') { return (& $fallo "No sé el nombre del proyecto de compose del contenedor. $manual") }
    if (-not $Docker) { return (& $fallo "No encuentro docker.exe. $manual") }
    $files = ''
    foreach ($f in @("$($ci.Files)" -split ',' | Where-Object { $_ })) {
        $ff = $f.Replace('/', '\')
        if (-not (Test-WinPath $ff) -or -not (Test-WinDentro $ff $wd)) { return (& $fallo "Un archivo de compose del contenedor está fuera de la carpeta de MD-Time. $manual") }
        if (-not (Test-Path -LiteralPath $ff -PathType Leaf)) { return (& $fallo "Falta un archivo de compose del contenedor ($ff). $manual") }
        $files += " -f `"$ff`""
    }
    return [pscustomobject]@{
        Ok = $true; Msg = ''; Exe = $Docker
        Args = "compose -p $($ci.Project) --project-directory `"$wd`"$files up -d --no-build --pull never --force-recreate"
        Env = @{ MUSICA_PUERTO = "$P" }
    }
}

# Cómo recrear el contenedor en el puerto $P: @{Exe; Args; Env}, o $null (tras avisar) si falta algo o no es válido.
# Creado desde WSL (hay etiqueta de distro): wsl.exe, como siempre. Creado desde una carpeta de Windows: docker.exe.
function Get-RecreateArgs($ci, [int]$P) {
    if (-not $ci.Distro -and "$($ci.WorkDir)" -match '^[A-Za-z]:[\\/]') {
        $w = Resolve-WinRecreate $ci $P (Get-DockerExe)
        if (-not $w.Ok) { Show-Error $w.Msg; return $null }
        return @{ Exe = $w.Exe; Args = $w.Args; Env = $w.Env }
    }
    $manual = "Desde WSL, en la carpeta del proyecto: MUSICA_PUERTO=$P docker compose up -d --no-build --pull never --force-recreate"
    if ($ci.Distro -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]*$') {
        Show-Error "No sé en qué distro de WSL está MD-Time (falta la etiqueta del contenedor). $manual"
        return $null
    }
    if (-not (Test-LinuxPath $ci.WorkDir)) {
        Show-Error "No sé la carpeta de MD-Time en WSL o su ruta tiene caracteres que no admito. $manual"
        return $null
    }
    if ($ci.Project -notmatch '^[a-z0-9][a-z0-9_-]*$') {
        Show-Error "No sé el nombre del proyecto de compose del contenedor. $manual"
        return $null
    }
    if (-not (Test-Path -LiteralPath $WslExe)) {
        Show-Error "No encuentro wsl.exe. $manual"
        return $null
    }
    $files = ''
    foreach ($f in @($ci.Files -split ',' | Where-Object { $_ })) {
        if (-not (Test-LinuxPath $f)) {
            Show-Error "Un archivo de compose del contenedor tiene una ruta que no admito. $manual"
            return $null
        }
        $files += " -f $f"
    }
    return @{
        Exe  = $WslExe
        Args = "-d $($ci.Distro) --cd $($ci.WorkDir) --exec env MUSICA_PUERTO=$P docker compose -p $($ci.Project)$files up -d --no-build --pull never --force-recreate"
        Env  = @{}
    }
}

$script:Mutex = New-Object System.Threading.Mutex($false, 'Local\MD-Time-Iniciar')
try {
    try { $script:Owned = $script:Mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $script:Owned = $true }
    if (-not $script:Owned) { exit 0 }   # ya hay otro arranque en curso

    Write-Log 'Inicio'
    $last = Get-LastPort
    # Camino rápido: ya responde MD-Time en el último puerto usado o en el preferido.
    foreach ($cand in @($last, $PortPref | Select-Object -Unique)) {
        if ((Test-App $cand) -eq 'mdtime') {
            Write-Log "Ya responde en el puerto $cand"
            Save-LastPort $cand
            Open-App $cand $last
            exit 0
        }
    }

    $script:Form = New-Splash
    $script:Form.Show()
    [System.Windows.Forms.Application]::DoEvents()

    $docker = Get-DockerExe
    if (-not $docker) {
        Show-Error 'Docker no está instalado. Instala Docker Desktop y vuelve a intentarlo.'
        exit 1
    }

    # 1) Motor de Docker
    $engine = Invoke-Native $docker 'info --format {{.ServerVersion}}' 15
    if ($script:Cancelled) { Write-Log 'Cancelado'; exit 0 }
    $coldS = if ($engine.Code -eq 0) { $ColdShortS } else { $ColdWaitS }   # plazo total de reintentos en frío
    if ($engine.Code -ne 0) {
        $desktop = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
        if (-not (Test-Path -LiteralPath $desktop)) {
            Show-Error 'No encuentro Docker Desktop. Ábrelo a mano o reinstálalo.'
            exit 1
        }
        Set-Status 'Encendiendo Docker Desktop…'
        Start-Process -FilePath $desktop -WindowStyle Hidden
        Set-Content -LiteralPath $FlagFile -Value (Get-Date -Format 's') -Encoding ASCII
        $ready = $false
        $limit = [DateTime]::UtcNow.AddSeconds($DockerWaitS)
        while ([DateTime]::UtcNow -lt $limit) {
            if (-not (Wait-Ui 3000)) { break }
            $engine = Invoke-Native $docker 'info --format {{.ServerVersion}}' 15
            if ($engine.Code -eq 0) { $ready = $true; break }
        }
        if ($script:Cancelled) { Write-Log 'Cancelado'; exit 0 }
        if (-not $ready) {
            Show-Error 'Docker Desktop no respondió en 3 minutos. Ábrelo a mano, espera a que termine de iniciar y vuelve a intentarlo.'
            exit 1
        }
    }

    # 2) y 3) Contenedor y espera a la app. Se repite entero solo si un reintento topa con el puerto ocupado.
    $tried = @()
    $coldEnd = $null          # fin del plazo total de reintentos (se fija en el primer fallo pasajero)
    $lastGood = $null         # última lectura buena del contenedor: sus etiquetas permiten recrearlo si desaparece
    $ready = $false
    while (-not $ready) {
        $ci = Get-ContainerInfo $docker
        if ($script:Cancelled) { Write-Log 'Cancelado'; exit 0 }
        if (-not $ci -and $lastGood) {
            # Un fallo previo (compose lo borró y no llegó a crearlo) lo dejó sin leer: se recrea con las etiquetas de antes.
            Write-Log 'El contenedor no existe ahora; se recreará con las etiquetas leídas antes'
            $ci = $lastGood.PSObject.Copy()
            $ci.Running = $false; $ci.Status = 'missing'; $ci.LivePort = $null
        }
        if (-not $ci) {
            Show-Error "No puedo leer el contenedor $Container (¿existe?). Abre Instalar.cmd (en la carpeta de MD-Time) para prepararlo."
            exit 1
        }
        if ($ci.Status -ne 'missing') { $lastGood = $ci }
        Write-Log "Contenedor: estado $($ci.Status), puerto en uso $($ci.LivePort), puerto configurado $($ci.ConfigPort)"

        if ($ci.Running -and $ci.LivePort) {
            # Ya corre: su puerto real es el que manda (puede no ser 8780 si se movió otra vez).
            $Port = $ci.LivePort
            Write-Log "Ya está en marcha en el puerto $Port"
        } else {
            # Parado (created/exited) o en marcha sin puertos publicados: se elige puerto libre de 8780 a 8789.
            $configured = if ($ci.Running -or $ci.Status -eq 'missing') { $null } else { $ci.ConfigPort }
            $started = $false
            while (-not $started) {
                $Port = Find-FreePort $tried
                if (-not $Port) {
                    Show-Error "Los puertos $PortPref a $PortMax están ocupados por otros programas. Ciérralos y vuelve a intentarlo."
                    exit 1
                }
                if ($Port -ne $PortPref) { Write-Log "El puerto $PortPref está ocupado; pruebo el $Port" }
                if ($configured -eq $Port) {
                    Set-Status 'Arrancando MD-Time…'
                    $r = Invoke-Native $docker "start $Container" 60
                } else {
                    Set-Status "Preparando MD-Time en el puerto $Port…"
                    $cmd = Get-RecreateArgs $ci $Port
                    if (-not $cmd) { exit 1 }
                    $r = Invoke-Native $cmd.Exe $cmd.Args 180 $cmd.Env
                    $configured = $Port   # el contenedor queda creado con este puerto aunque falle al arrancar
                }
                if ($script:Cancelled) { Write-Log 'Cancelado'; exit 0 }
                if ($r.Code -eq 0) { $started = $true; break }
                Write-Log "Arranque en el puerto ${Port}: código $($r.Code)"
                if ($r.Out -match $BusyPattern) {
                    $tried += $Port   # Docker ve el puerto ocupado aunque la comprobación dijo libre: el siguiente
                    continue
                }
                # Cualquier otro fallo es pasajero con Docker recién encendido (carpetas de Windows sin montar, Docker aún
                # sin integrar en la distro…): se reintenta cada pocos segundos dentro del plazo total.
                $first = Get-FirstLine $r.Out
                Write-Log "Fallo al arrancar: $first"
                if (-not $coldEnd) { $coldEnd = [DateTime]::UtcNow.AddSeconds($coldS) }
                if ([DateTime]::UtcNow -ge $coldEnd) {
                    Show-Error "No pude arrancar MD-Time en el puerto $Port. Docker dijo: $first Registro: $LogFile"
                    exit 1
                }
                Set-Status 'Esperando a que Windows conecte tus carpetas…'
                if (-not (Wait-Ui ($CheckEveryS * 1000))) { Write-Log 'Cancelado'; exit 0 }
                # El estado pudo cambiar (quedó 'created' o no existe): se vuelve a leer antes de elegir entre start y recrear.
                $ci2 = Get-ContainerInfo $docker
                if ($script:Cancelled) { Write-Log 'Cancelado'; exit 0 }
                if ($ci2) {
                    $ci = $ci2
                    $lastGood = $ci2
                    if ($ci.Running -and $ci.LivePort) { $Port = $ci.LivePort; $started = $true; break }
                    $configured = if ($ci.Running) { $null } else { $ci.ConfigPort }
                } else {
                    Write-Log 'El contenedor no existe tras el fallo; se recreará con las etiquetas de antes'
                    if ($lastGood) { $ci = $lastGood.PSObject.Copy(); $ci.Running = $false; $ci.Status = 'missing'; $ci.LivePort = $null }
                    $configured = $null
                }
            }
        }

        # Esperar a la app. Mientras tanto, cada pocos segundos se mira si el contenedor salió (p. ej. Windows aún no
        # conectaba la carpeta de datos con Docker recién encendido): se reintenta hasta $ColdWaitS en total.
        Set-Status 'Esperando a que responda…'
        $limit = [DateTime]::UtcNow.AddSeconds($AppWaitS)
        $nextCheck = [DateTime]::UtcNow.AddSeconds($CheckEveryS)
        $lastState = 'nada'
        $again = $false
        while ([DateTime]::UtcNow -lt $limit) {
            $lastState = Test-App $Port
            if ($lastState -eq 'mdtime') { $ready = $true; break }
            if ([DateTime]::UtcNow -ge $nextCheck) {
                $cur = Get-ContainerInfo $docker
                if ($script:Cancelled) { break }
                $nextCheck = [DateTime]::UtcNow.AddSeconds($CheckEveryS)
                if ($cur -and -not $cur.Running -and $cur.Status -ne 'created') {
                    Write-Log "El contenedor salió con código $($cur.ExitCode)"
                    if ($cur.ExitCode -eq 4) {   # biblioteca en uso: reintentar no sirve
                        Show-Error 'Tu biblioteca ya está abierta en la app de Windows. Ciérrala y vuelve a intentarlo.'
                        exit 1
                    }
                    if (-not $coldEnd) { $coldEnd = [DateTime]::UtcNow.AddSeconds($coldS) }
                    if ([DateTime]::UtcNow -ge $coldEnd) {
                        Show-Error "MD-Time se cierra nada más arrancar (código de salida $($cur.ExitCode)) y sigue igual tras reintentar durante $coldS segundos. Si Docker acaba de encender, ábrelo de nuevo en un minuto; si no, mira el registro del contenedor en Docker Desktop. Registro: $LogFile"
                        exit 1
                    }
                    Set-Status 'Esperando a que Windows conecte tus carpetas…'
                    if (-not (Wait-Ui 3000)) { break }
                    $r = Invoke-Native $docker "start $Container" 60
                    if ($script:Cancelled) { break }
                    Write-Log "Reintento de arranque: código $($r.Code)"
                    if ($r.Code -ne 0) { Write-Log "Docker dijo: $(Get-FirstLine $r.Out)" }
                    if ($r.Code -ne 0 -and $r.Out -match $BusyPattern) {
                        $tried += $Port   # el puerto se ocupó entre tanto: vuelta al camino de elegir otro
                        $again = $true
                        break
                    }
                    # Con otro error se sigue: el plazo total decide cuándo rendirse.
                    $limit = [DateTime]::UtcNow.AddSeconds($AppWaitS)
                    $nextCheck = [DateTime]::UtcNow.AddSeconds($CheckEveryS)
                    continue
                }
            }
            if (-not (Wait-Ui 1000)) { break }
        }
        if ($script:Cancelled) { Write-Log 'Cancelado'; exit 0 }
        if ($again) { continue }
        if (-not $ready) {
            if ($lastState -eq 'otro') {
                Show-Error "El puerto $Port lo usa otro programa que no es MD-Time."
            } else {
                Show-Error 'MD-Time no respondió en 60 segundos. Revisa el registro o los registros del contenedor en Docker Desktop.'
            }
            exit 1
        }
    }
    Save-LastPort $Port
    $script:Form.Hide()
    Open-App $Port $last
    Write-Log 'Listo'
} catch {
    Show-Error "Error inesperado: $($_.Exception.Message)"
    exit 1
} finally {
    if ($script:Form) { $script:Form.Dispose() }
    Release-Lock
    $script:Mutex.Dispose()
}
