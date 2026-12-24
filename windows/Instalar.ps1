# Instalador de MD-Time para Windows con Docker Desktop. Se abre con Instalar.cmd (doble clic); sirve también para actualizar y cambiar carpetas.
# Windows PowerShell 5.1, sin permisos de administrador. No descarga programas. Nunca mueve, copia, une ni borra música o bibliotecas.
#   1) Comprueba Docker Desktop (si falta, abre su página oficial y termina).
#   2) Pregunta las dos carpetas (descargas y música) y escribe .env solo tras tu confirmación.
#   3) docker compose up -d --build, accesos del menú Inicio (Instalar-iconos.ps1) y abre la app.
# Cancelar en cualquier paso antes de la confirmación final no cambia nada.
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()
. (Join-Path $PSScriptRoot 'Carpetas.ps1')

$Raiz       = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..')).TrimEnd('\')
$Proyecto   = 'md-time'
$AppDir     = Join-Path $env:LOCALAPPDATA 'MD-Time'
$Powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$DockerWeb  = 'https://www.docker.com/products/docker-desktop/'

$script:Owner = New-Object System.Windows.Forms.Form
$script:Owner.TopMost = $true
$script:Owner.ShowInTaskbar = $false
$script:Owner.FormBorderStyle = 'None'
$script:Owner.StartPosition = 'CenterScreen'
$script:Owner.Size = New-Object System.Drawing.Size(1, 1)
$script:Owner.Show()

function Show-Msg([string]$Texto, [string]$Botones = 'OK', [string]$Icono = 'Information', [string]$Defecto = 'Button1') {
    $script:Owner.Activate()
    return [System.Windows.Forms.MessageBox]::Show($script:Owner, $Texto, 'Instalar MD-Time', $Botones, $Icono, $Defecto)
}

function Finish([int]$Codigo) {
    $script:Owner.Dispose()
    exit $Codigo
}

function Get-DockerExe {
    $cmd = Get-Command 'docker.exe' -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $alt = Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin\docker.exe'
    if (Test-Path -LiteralPath $alt) { return $alt }
    return $null
}

# Ejecuta docker.exe y recoge lo que dice (UTF-8, para los acentos de las rutas). Tiempo máximo en segundos.
function Invoke-DockerCapture([string[]]$Argumentos, [int]$TimeoutSec = 60) {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $script:Docker
    $psi.Arguments = (($Argumentos | ForEach-Object { if ($_ -match '[\s"]') { '"' + $_.Replace('"', '\"') + '"' } else { $_ } }) -join ' ')
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    $p = [System.Diagnostics.Process]::Start($psi)
    $out = $p.StandardOutput.ReadToEndAsync()
    $err = $p.StandardError.ReadToEndAsync()
    if (-not $p.WaitForExit($TimeoutSec * 1000)) {
        try { $p.Kill() } catch { }
        return [pscustomobject]@{ Code = -1; Out = ''; Err = 'Docker no respondió a tiempo.' }
    }
    $p.WaitForExit()
    return [pscustomobject]@{ Code = $p.ExitCode; Out = $out.Result.Trim(); Err = $err.Result.Trim() }
}

# Descargas y conversiones en curso; -1 si no se pudo mirar.
function Get-TrabajosEnCurso($ci) {
    if (-not $ci -or -not $ci.LivePort) { return -1 }
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$($ci.LivePort)/api/jobs?limit=50" -UseBasicParsing -TimeoutSec 4
        $jobs = ConvertFrom-Json -InputObject $r.Content
        $n = 0
        foreach ($j in $jobs) {
            if ($j.status -in @('running', 'queued')) { $n++ }
            foreach ($x in @($j.retries)) { if ($x.status -in @('running', 'queued')) { $n++ } }
        }
        return $n
    } catch { return -1 }
}

function Test-PuertoLibre([int]$Numero) {
    $l = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $Numero)
    $l.ExclusiveAddressUse = $true
    try { $l.Start(); return $true } catch { return $false } finally { try { $l.Stop() } catch { } }
}

try {
    Write-Host 'Instalar MD-Time'
    Write-Host '----------------'

    # Carpeta del proyecto: local y ya descomprimida.
    if ($Raiz.StartsWith('\\')) {
        [void](Show-Msg "MD-Time está en una carpeta de red o de WSL ($Raiz).`n`nDescomprime el ZIP en una carpeta de este equipo, por ejemplo C:\MD-Time, y abre Instalar.cmd desde allí." 'OK' 'Warning')
        Finish 1
    }
    if ($Raiz -match '\\Temp\\Temp\d+_[^\\]*\.zip(\\|$)') {
        [void](Show-Msg "Estás abriendo Instalar.cmd desde dentro del ZIP.`n`nDescomprime el ZIP en una carpeta que vayas a conservar, por ejemplo C:\MD-Time, y ábrelo desde allí." 'OK' 'Warning')
        Finish 1
    }
    foreach ($f in @('compose.yaml', 'Dockerfile', 'windows\Instalar-iconos.ps1', 'windows\MD-Time.ps1')) {
        if (-not (Test-Path -LiteralPath (Join-Path $Raiz $f))) {
            [void](Show-Msg "Falta $f en $Raiz.`n`nDescomprime el ZIP completo y abre Instalar.cmd de nuevo." 'OK' 'Error')
            Finish 1
        }
    }

    # 1) Docker Desktop
    Write-Host '1/4 Comprobando Docker Desktop...'
    $script:Docker = Get-DockerExe
    if (-not $script:Docker) {
        [void](Show-Msg "Docker Desktop no está instalado. MD-Time lo necesita.`n`nSe abrirá la página oficial. Instálalo, ábrelo, espera a que diga que está en marcha y abre Instalar.cmd otra vez." 'OK' 'Warning')
        Start-Process $DockerWeb
        Finish 1
    }
    $motor = Invoke-DockerCapture @('info', '--format', '{{.ServerVersion}}') 30
    if ($motor.Code -ne 0) {
        [void](Show-Msg "Docker Desktop no está en marcha.`n`nÁbrelo, espera a que diga que está en marcha y abre Instalar.cmd otra vez." 'OK' 'Warning')
        Finish 1
    }
    if ((Invoke-DockerCapture @('compose', 'version') 30).Code -ne 0) {
        [void](Show-Msg "Esta versión de Docker no incluye «docker compose». Actualiza Docker Desktop y abre Instalar.cmd otra vez." 'OK' 'Warning')
        Start-Process $DockerWeb
        Finish 1
    }

    # 2) Carpetas
    Write-Host '2/4 Eligiendo carpetas...'
    $musicaProp = [Environment]::GetFolderPath('MyMusic')
    if (-not $musicaProp) { $musicaProp = Join-Path $env:USERPROFILE 'Music' }
    $datosProp = Join-Path $musicaProp 'MD-Time'

    $ui = @{
        Elegir = {
            param($cual, $inicial)
            $titulo = if ($cual -eq 'datos') { 'Dónde guardar las descargas y tu biblioteca de MD-Time' } else { 'Dónde está tu música' }
            if ($inicial -and ($cual -eq 'datos' -or (Test-Path -LiteralPath $inicial -PathType Container))) {
                $q = if ($cual -eq 'datos') { "Descargas de MD-Time: propongo`n`n$inicial`n`n¿Usar esta carpeta?" } else { "Tu música: propongo`n`n$inicial`n`n¿Usar esta carpeta?" }
                $a = Show-Msg "$q`n`nSí = usarla · No = elegir otra · Cancelar = salir sin cambiar nada" 'YesNoCancel' 'Question'
                if ($a -eq 'Yes') { return $inicial }
                if ($a -eq 'Cancel') { return $null }
            }
            $d = New-Object System.Windows.Forms.FolderBrowserDialog
            try {
                $d.Description = $titulo
                $d.ShowNewFolderButton = $true
                $p = $inicial
                while ($p -and -not (Test-Path -LiteralPath $p -PathType Container)) { $p = Split-Path -Parent $p }
                if ($p) { $d.SelectedPath = $p }
                if ($d.ShowDialog($script:Owner) -ne [System.Windows.Forms.DialogResult]::OK) { return $null }
                return $d.SelectedPath
            } finally { $d.Dispose() }
        }
        Si = {
            param($texto)
            return ((Show-Msg $texto 'YesNo' 'Question' 'Button2') -eq 'Yes')   # «No» es la opción por defecto
        }
        Aviso = { param($texto) [void](Show-Msg $texto 'OK' 'Information') }
    }
    # OJO: PowerShell no distingue mayúsculas. Este bloque NO puede llamarse $docker: sería la misma variable que $script:Docker (la ruta de docker.exe).
    $ejecutarDocker = { param($argumentos, $segundos) Invoke-DockerCapture $argumentos $segundos }   # lo que usa Carpetas.ps1 para hablar con Docker
    $entorno = @{
        Contenedores    = { Get-ContenedoresMDTime $ejecutarDocker }
        TrabajosEnCurso = { param($contenedor) Get-TrabajosEnCurso $contenedor }
        ValidarCompose  = {
            param($envTemporal, $datos, $musica)
            $r = Invoke-DockerCapture @('compose', '-p', $Proyecto, '--project-directory', $Raiz, '--env-file', $envTemporal,
                '-f', (Join-Path $Raiz 'compose.yaml'), 'config', '--format', 'json') 60
            if ($r.Code -ne 0) { return "Docker no aceptó esas carpetas: $(Get-PrimeraLinea $r.Err)" }
            return (Compare-ComposeFuentes $r.Out $datos $musica)
        }
    }
    $res = Invoke-AsistenteCarpetas -Raiz $Raiz -Ui $ui -Entorno $entorno -PropuestaDatos $datosProp -PropuestaMusica $musicaProp -Proyecto $Proyecto
    if ($res.Resultado -eq 'Cancelado') {
        Write-Host $res.Mensaje
        Finish 0
    }
    if ($res.Resultado -eq 'Error') {
        [void](Show-Msg $res.Mensaje 'OK' 'Error')
        Write-Host $res.Mensaje
        Finish 1
    }
    Write-Host $res.Mensaje

    # 3) Construir y arrancar. Antes de construir se guarda la imagen del MD-Time anterior que usa el mismo proyecto de Compose (la construcción reutiliza su
    #    nombre). Después se construye (el anterior sigue funcionando), se detienen los anteriores aceptados (sin borrar nada) y se arranca el nuevo.
    #    Si no arranca se vuelven a encender; si Compose ya había recreado el del mismo proyecto, se dice lo que pasó y cómo volver a usarlo.
    Write-Host '3/4 Preparando MD-Time con Docker (la primera vez puede tardar varios minutos)...'
    $todos = Get-ContenedoresMDTime $ejecutarDocker
    $antiguos = @(Select-Aceptados $todos $res.Antiguos)
    $puerto = Get-PuertoInstalacion $todos $antiguos $Proyecto { param($n) Test-PuertoLibre $n }
    if (-not $puerto) {
        [void](Show-Msg 'Los puertos 8780 a 8789 están ocupados por otros programas. Ciérralos y abre Instalar.cmd de nuevo.' 'OK' 'Warning')
        Finish 1
    }
    $env:MUSICA_PUERTO = "$puerto"
    $fallo = 'No se pudo preparar MD-Time. Tus carpetas no cambiaron de contenido.'
    $script:ComposeBase = @('compose', '-p', $Proyecto, '--project-directory', $Raiz, '-f', (Join-Path $Raiz 'compose.yaml'))
    $imagen = Save-ImagenAnterior $ejecutarDocker $antiguos $Proyecto
    if (-not $imagen.Ok) {
        $sigue = Show-Msg "$($imagen.Mensaje)`n`nEse MD-Time será sustituido al arrancar el nuevo. Si el nuevo no arranca, no podré dejarte su imagen a salvo. Su biblioteca y su música no se borran en ningún caso.`n`nTus carpetas ya quedaron guardadas. ¿Continuar de todos modos?" 'YesNo' 'Warning' 'Button2'
        if ($sigue -ne 'Yes') {
            Write-Host "$($imagen.Mensaje) No se construyó ni se detuvo nada."
            Finish 1
        }
    }
    $codigo = Invoke-DockerVisible $script:Docker ($script:ComposeBase + @('build'))
    if ($codigo -ne 0) {
        [void](Show-Msg "$fallo`n`nDocker terminó con el código $codigo al construir (mira el texto de la ventana negra). Tus carpetas ya quedaron guardadas: puedes abrir Instalar.cmd de nuevo. Nada anterior se detuvo." 'OK' 'Error')
        Write-Host $fallo
        Finish 1
    }
    $arrancar = { Invoke-DockerVisible $script:Docker ($script:ComposeBase + @('up', '-d')) }
    $rr = Invoke-ReemplazoAntiguos $ejecutarDocker $antiguos $arrancar $Proyecto $imagen
    if (-not $rr.Ok) {
        [void](Show-Msg "$fallo`n`n$($rr.Mensaje)`n`nTus carpetas ya quedaron guardadas: puedes abrir Instalar.cmd de nuevo (mira también el texto de la ventana negra)." 'OK' 'Error')
        Write-Host $fallo
        Write-Host $rr.Mensaje
        Finish 1
    }
    if ($rr.Sustituidos.Count -gt 0) {
        Write-Host "Se sustituyó el MD-Time anterior ($($rr.Sustituidos -join ', ')). Su biblioteca y su música no se borraron$(if ($imagen.Guardada) { "; su imagen quedó guardada como $($imagen.Etiqueta)" })."
    }
    $soloDetenidos = @($rr.Detenidos | Where-Object { $rr.Sustituidos -notcontains $_ })
    if ($soloDetenidos.Count -gt 0) { Write-Host "Se detuvo el MD-Time anterior ($($soloDetenidos -join ', ')); no se borró." }

    # 4) Accesos y abrir
    Write-Host '4/4 Instalando los accesos del menú Inicio...'
    & $Powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Raiz 'windows\Instalar-iconos.ps1')
    if ($LASTEXITCODE -ne 0) {
        [void](Show-Msg "MD-Time quedó funcionando, pero no pude instalar los accesos del menú Inicio. Abre http://127.0.0.1:$puerto/ en tu navegador." 'OK' 'Warning')
        Finish 1
    }
    $iniciar = Join-Path $AppDir 'MD-Time.ps1'
    Start-Process -FilePath $Powershell -ArgumentList ('-NoProfile -ExecutionPolicy RemoteSigned -WindowStyle Hidden -File "' + $iniciar + '"')
    Write-Host 'Listo. MD-Time se abrirá en unos segundos.'
    Finish 0
} catch {
    $msg = "No se pudo preparar MD-Time. Tus carpetas no cambiaron de contenido.`n`n$($_.Exception.Message)"
    Write-Host $msg
    try { [void](Show-Msg $msg 'OK' 'Error') } catch { }
    Finish 1
}
