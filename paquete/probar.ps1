# Prueba real del instalador: instala, usa y desinstala MD-Time sin Python, Node ni ffmpeg en el PATH.
# Para el flujo de GitHub (equipo desechable): usa %LOCALAPPDATA%\MD-Time-App y se niega si ya existe.
# Windows PowerShell 5.1.
param([Parameter(Mandatory)][string]$Instalador)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

if (-not $env:CI) { throw 'Esta prueba instala y desinstala MD-Time: solo se ejecuta en CI.' }
$app = Join-Path $env:LOCALAPPDATA 'MD-Time-App'
if (Test-Path -LiteralPath $app) { throw "Ya existe $app; no sigo." }

$raiz = Join-Path $env:RUNNER_TEMP "Prueba de instalación ñ $PID"
$dir = Join-Path $raiz 'Programa MD-Time'
$datos = Join-Path $raiz 'Biblioteca ñ'
$musica = Join-Path $raiz 'Música de prueba'
$exe = Join-Path $dir 'MD-Time.exe'
[void](New-Item -ItemType Directory -Force $musica)
$shell = New-Object -ComObject WScript.Shell
$carpetas = @([Environment]::GetFolderPath('Programs'), [Environment]::GetFolderPath('Desktop'))
$ajenos = @($carpetas | ForEach-Object { Join-Path $_ 'MD-Time.lnk' })
$propios = @($carpetas | ForEach-Object { Join-Path $_ 'MD-Time (app).lnk' })
foreach ($l in $ajenos + $propios) { if (Test-Path -LiteralPath $l) { throw "Ya existe $l; no sigo." } }

function Comprobar($condicion, [string]$texto) {
    if (-not $condicion) { throw "FALLO: $texto" }
    Write-Host "OK  $texto"
}

function Esperar([scriptblock]$condicion, [string]$texto, [int]$segundos = 90) {
    $fin = (Get-Date).AddSeconds($segundos)
    while ((Get-Date) -lt $fin) {
        $r = & $condicion
        if ($r) { return $r }
        Start-Sleep -Milliseconds 300
    }
    throw "FALLO: no llegó a pasar: $texto"
}

function Ejecutar([string]$programa, [string[]]$argumentos, [int]$segundos = 120) {
    $p = Start-Process -FilePath $programa -ArgumentList $argumentos -PassThru
    $null = $p.Handle   # sin esto PowerShell 5.1 no conserva el código de salida
    if (-not $p.WaitForExit($segundos * 1000)) { $p.Kill(); throw "FALLO: $programa no terminó en $segundos s" }
    return $p.ExitCode
}

# Arranca MD-Time con solo Windows en el PATH.
function Arrancar {
    $path = $env:PATH
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
    try { $p = Start-Process -FilePath $exe -ArgumentList '--sin-ventana' -PassThru } finally { $env:PATH = $path }
    $null = $p.Handle
    return $p
}

function Get-Url($proceso) {
    return Esperar {
        if ($proceso.HasExited) { throw "FALLO: MD-Time.exe terminó con código $($proceso.ExitCode)" }
        $instancia = Join-Path $app 'instancia.json'
        if (Test-Path -LiteralPath $instancia) {
            "http://127.0.0.1:$((Get-Content -LiteralPath $instancia -Raw | ConvertFrom-Json).port)"
        }
    } 'MD-Time arranca y responde'
}

function Enviar([string]$url, [string]$ruta, [string]$cuerpo = '{}') {
    return Invoke-RestMethod -Method Post -Uri "$url$ruta" -Headers @{ Origin = $url } -ContentType 'application/json' -Body $cuerpo
}

function Get-Sueltos {
    return @(Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith($dir, [StringComparison]::OrdinalIgnoreCase) })
}

function Apagar($proceso, [string]$url) {
    [void](Enviar $url '/api/desktop/quit')
    Comprobar ($proceso.WaitForExit(30000)) 'MD-Time.exe termina al apagar'
    Comprobar ($proceso.ExitCode -eq 0) "apaga con código 0 (fue $($proceso.ExitCode))"
    [void](Esperar { (Get-Sueltos).Count -eq 0 } 'no quedan procesos sueltos' 30)
    Write-Host 'OK  no quedan procesos sueltos'
}

function Test-Destino([string[]]$accesos) {
    return @($accesos | Where-Object { (Test-Path -LiteralPath $_) -and $shell.CreateShortcut($_).TargetPath -eq $exe }).Count -eq $accesos.Count
}

function Test-Ajenos { return (@($ajenos | ForEach-Object { (Get-FileHash -LiteralPath $_).Hash }) -join ',') -eq $huellasAjenas }

function Desinstalar {
    Comprobar ((Ejecutar (Join-Path $dir 'unins000.exe') @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART')) -eq 0) 'desinstala'
    [void](Esperar { -not (Test-Path -LiteralPath $exe) } 'se borra el programa')
    Start-Sleep -Seconds 3
}

try {
    # Como los de la versión con Docker: el instalador no debe tocarlos.
    foreach ($l in $ajenos) {
        $lnk = $shell.CreateShortcut($l)
        $lnk.TargetPath = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        $lnk.Arguments = '-File MD-Time.ps1'
        $lnk.Save()
    }
    $huellasAjenas = @($ajenos | ForEach-Object { (Get-FileHash -LiteralPath $_).Hash }) -join ','

    $instalar = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/TASKS=escritorio', "/DIR=`"$dir`"")
    Comprobar ((Ejecutar $Instalador $instalar 600) -eq 0) 'instala en silencio en una ruta con espacios y acentos'
    Comprobar (Test-Path -LiteralPath $exe) 'MD-Time.exe instalado'
    Comprobar (Test-Destino $propios) 'con un MD-Time ajeno crea «MD-Time (app)» en el menú y el escritorio'
    Comprobar (Test-Ajenos) 'los accesos ajenos no cambian al instalar'
    Comprobar (Test-Path -LiteralPath (Join-Path $dir 'licencias\ffmpeg-LICENSE.txt')) 'licencias instaladas'
    Comprobar ((Ejecutar $exe @('--autocomprobar')) -eq 0) 'el supervisor lleva tkinter y app.carpetas (parte A)'

    # Un audio real, hecho con el ffmpeg instalado.
    $audio = Join-Path $musica 'Canción de prueba.wav'
    & (Join-Path $dir 'herramientas\ffmpeg.exe') -nostdin -v error -f lavfi -i 'sine=frequency=440:duration=2' $audio
    Comprobar ($LASTEXITCODE -eq 0) 'el ffmpeg instalado funciona'
    $huella = (Get-FileHash -LiteralPath $audio).Hash

    [void](New-Item -ItemType Directory -Force $app)
    $config = @{ version = 1; data_dir = $datos; music_dir = $musica } | ConvertTo-Json
    [System.IO.File]::WriteAllText((Join-Path $app 'config.json'), $config, (New-Object System.Text.UTF8Encoding($false)))

    $p = Arrancar
    $url = Get-Url $p
    $salud = Invoke-RestMethod "$url/api/health"
    foreach ($campo in 'ffmpeg', 'node', 'js_runtime', 'yt_dlp', 'ejs') {
        Comprobar ($salud.$campo) "salud: $campo = $($salud.$campo)"
    }
    Comprobar ((Invoke-WebRequest "$url/" -UseBasicParsing).Content -match '<html') 'la página carga'
    try { $escritorio = Invoke-RestMethod "$url/api/desktop" }
    catch { throw "FALLO: falta /api/desktop (parte A): $($_.Exception.Message)" }
    Comprobar ($escritorio.desktop) 'el servidor está en modo escritorio (parte A)'

    # Exportar el audio.
    $archivos = (Invoke-RestMethod "$url/api/local").files
    Comprobar (@($archivos).Count -eq 1) 've la música'
    $trabajo = Enviar $url '/api/local/exports' (@{ files = @($archivos[0].id); format = 'mp3' } | ConvertTo-Json)
    $estado = Esperar {
        $t = Invoke-RestMethod "$url/api/jobs/$($trabajo.job_id)"
        if ($t.status -notin 'queued', 'running') { $t.status }
    } 'termina la exportación'
    Comprobar ($estado -eq 'done') "exporta a mp3 (estado $estado)"
    Comprobar (@(Get-ChildItem -LiteralPath $musica -Recurse -Filter *.mp3).Count -ge 1) 'el mp3 existe'
    Comprobar ((Get-FileHash -LiteralPath $audio).Hash -eq $huella) 'el original no cambió'

    # Segunda instancia.
    Comprobar ((Ejecutar $exe @('--sin-ventana') 30) -eq 0) 'la segunda instancia sale sola'
    Comprobar (@(Get-Process md-time-server -ErrorAction SilentlyContinue).Count -eq 1) 'sigue habiendo un solo servidor'
    Apagar $p $url

    # Puerto ocupado y cierre por orden (como el instalador al actualizar).
    $ocupado = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, 8780)
    $ocupado.Start()
    try {
        $p = Arrancar
        $url = Get-Url $p
        Comprobar ($url -ne 'http://127.0.0.1:8780') "con el 8780 ocupado usa otro puerto ($url)"
        [void](Esperar { try { (Invoke-RestMethod "$url/api/health").status -eq 'ok' } catch { $false } } 'responde')
    } finally { $ocupado.Stop() }
    Comprobar ((Ejecutar $Instalador $instalar 600) -eq 0) 'actualiza encima con MD-Time abierto'
    Comprobar ($p.WaitForExit(30000)) 'la actualización lo cerró'
    Comprobar ((Get-Sueltos).Count -eq 0) 'sin procesos sueltos tras actualizar'
    Comprobar ((Test-Destino $propios) -and (Test-Ajenos)) 'al actualizar los nombres se mantienen y los ajenos no cambian'

    # Desinstalar: el desinstalador sigue en una copia, así que se espera a que desaparezca.
    Desinstalar
    Comprobar (@($propios | Where-Object { Test-Path -LiteralPath $_ }).Count -eq 0) 'desaparece «MD-Time (app)»'
    Comprobar (Test-Ajenos) 'los accesos ajenos no cambian al desinstalar'
    Comprobar ((Get-FileHash -LiteralPath $audio).Hash -eq $huella) 'la música sigue intacta'
    Comprobar (Test-Path -LiteralPath (Join-Path $datos 'musica.db')) 'la biblioteca sigue'
    Comprobar (Test-Path -LiteralPath (Join-Path $app 'config.json')) 'por defecto conserva la configuración'

    # Sin accesos previos: el nombre normal. (Los ajenos los creó esta prueba.)
    foreach ($l in $ajenos) { Remove-Item -LiteralPath $l -Force }
    Comprobar ((Ejecutar $Instalador $instalar 600) -eq 0) 'reinstala sin accesos previos'
    Comprobar (Test-Destino $ajenos) 'crea «MD-Time»'
    Desinstalar
    Comprobar (@(($ajenos + $propios) | Where-Object { Test-Path -LiteralPath $_ }).Count -eq 0) 'desinstalar quita «MD-Time»'
    Write-Host 'Instalación probada.'
} finally {
    Get-Sueltos | Stop-Process -Force -ErrorAction SilentlyContinue
}
