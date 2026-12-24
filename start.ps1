# Arranque en Windows nativo: crea el venv si falta, instala dependencias,
# compila el frontend y arranca el servidor en http://127.0.0.1:8780 (o el siguiente puerto libre hasta 8789).
# MUSICA_PORT fija el puerto (también en .env): se respeta y, si está ocupado, falla.
# .\start.ps1 -Puerto  solo muestra el puerto que usaría y sale.
param([switch]$Puerto)
$ErrorActionPreference = 'Stop'

$Root = $PSScriptRoot
$Backend = Join-Path $Root 'backend'
$Frontend = Join-Path $Root 'frontend'
$Venv = Join-Path $Backend '.venv'
$Py = Join-Path $Venv 'Scripts\python.exe'
$Req = Join-Path $Backend 'requirements.txt'
$Mark = Join-Path $Venv '.requirements-installed'

# .env opcional: MUSICA_DIR y otras variables (ignorado por git, D1). Mismas reglas que start.sh (tabla común: scripts/env-casos.json):
# una línea es «[export ]NOMBRE=valor» con NOMBRE de letras, cifras y «_» (sin empezar por cifra); el valor va tal cual, o entre comillas
# simples (sin cambios dentro) o dobles (con \" y $$). Una línea que no se puede leer se avisa por su número, sin mostrar su contenido, y se omite.
$EnvFile = Join-Path $Root '.env'
if (Test-Path -LiteralPath $EnvFile) {
    # UTF-8 explícito: sin él, Windows PowerShell 5.1 lee mal rutas con acentos (Música). El BOM, si lo hay, se quita.
    $numero = 0
    foreach ($crudo in ([System.IO.File]::ReadAllText($EnvFile, [System.Text.Encoding]::UTF8) -split "`n")) {
        $numero++
        $line = $crudo
        # Comparaciones por carácter, no con StartsWith/EndsWith: con la cultura del equipo, el BOM (U+FEFF) cuenta como «nada» y «coincidiría» con cualquier texto.
        if ($numero -eq 1 -and $line.Length -gt 0 -and $line[0] -eq [char]0xFEFF) { $line = $line.Substring(1) }
        if ($line.Length -gt 0 -and $line[$line.Length - 1] -eq [char]13) { $line = $line.Substring(0, $line.Length - 1) }
        $line = $line -replace '^[ \t\r\n\v\f]+', ''
        if (-not $line -or $line[0] -ceq '#') { continue }
        if ($line -cmatch '^export[ \t\r\n\v\f]') { $line = $line.Substring(6) -replace '^[ \t\r\n\v\f]+', '' }
        $index = $line.IndexOf('=')
        $name = if ($index -ge 0) { $line.Substring(0, $index) } else { $line }
        if ($index -lt 0 -or $name -cnotmatch '^[A-Za-z_][A-Za-z0-9_]*$') {
            Write-Warning "no se pudo leer la línea $numero del .env (se omite)."
            continue
        }
        $value = $line.Substring($index + 1)
        if ($value.Length -ge 2 -and $value[0] -ceq "'" -and $value[$value.Length - 1] -ceq "'") {
            $value = $value.Substring(1, $value.Length - 2)
        } elseif ($value.Length -ge 2 -and $value[0] -ceq '"' -and $value[$value.Length - 1] -ceq '"') {
            # Como Docker: dentro de comillas dobles, \" es una comilla y $$ es un dólar.
            $value = $value.Substring(1, $value.Length - 2).Replace('\"', '"').Replace('$$', '$')
        }
        # Windows no distingue una variable vacía de una ausente: un valor vacío la deja sin definir.
        [Environment]::SetEnvironmentVariable($name, $value, 'Process')
    }
}

# Escucha de verdad en 127.0.0.1 (no solo conecta), de forma exclusiva: así se ve también un puerto
# que otro programa tiene abierto.
function Test-PuertoLibre([int]$Numero) {
    $l = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $Numero)
    $l.ExclusiveAddressUse = $true
    try { $l.Start(); return $true } catch { return $false } finally { try { $l.Stop() } catch { } }
}

if ($env:MUSICA_PORT) {
    $fijo = 0
    if (-not [int]::TryParse($env:MUSICA_PORT.Trim(), [ref]$fijo) -or $fijo -lt 1 -or $fijo -gt 65535) {
        throw "MUSICA_PORT no es un puerto válido (1-65535): $env:MUSICA_PORT"
    }
    if (-not (Test-PuertoLibre $fijo)) {
        throw "El puerto $fijo (MUSICA_PORT) está ocupado. Cierra el programa que lo usa o elige otro."
    }
    $env:MUSICA_PORT = "$fijo"
} else {
    $elegido = $null
    foreach ($candidato in 8780..8789) {
        if (Test-PuertoLibre $candidato) { $elegido = $candidato; break }
    }
    if (-not $elegido) { throw 'Los puertos 8780 a 8789 están ocupados. Cierra algún programa o fija MUSICA_PORT.' }
    if ($elegido -ne 8780) {
        Write-Warning "El 8780 está ocupado; uso el $elegido (la PWA instalada en 8780 no abrirá esta dirección)."
    }
    $env:MUSICA_PORT = "$elegido"
}
if ($Puerto) { Write-Output $env:MUSICA_PORT; exit 0 }

function Invoke-Checked {
    param([string]$Exe, [string[]]$Args2)
    & $Exe @Args2
    if ($LASTEXITCODE -ne 0) {
        throw "Falló: $Exe $($Args2 -join ' ') (código $LASTEXITCODE)"
    }
}

if (-not (Test-Path $Py)) {
    Write-Host 'Creando venv en backend\.venv ...'
    if (Get-Command py -ErrorAction SilentlyContinue) {
        Invoke-Checked 'py' @('-3', '-m', 'venv', $Venv)
    } elseif (Get-Command python -ErrorAction SilentlyContinue) {
        Invoke-Checked 'python' @('-m', 'venv', $Venv)
    } else {
        throw 'Falta Python 3. Instálalo (python.org o winget) y vuelve a ejecutar.'
    }
}

$needsInstall = (-not (Test-Path $Mark)) -or ((Get-Item $Req).LastWriteTime -gt (Get-Item $Mark).LastWriteTime)
if ($needsInstall) {
    Write-Host 'Instalando dependencias del backend ...'
    Invoke-Checked $Py @('-m', 'pip', 'install', '--quiet', '-r', $Req)
    New-Item -ItemType File -Path $Mark -Force | Out-Null
}

if (-not (Get-Command node -ErrorAction SilentlyContinue) -or -not (Get-Command npm -ErrorAction SilentlyContinue)) {
    throw 'Falta Node.js y npm. Instálalos (nodejs.org o winget) y vuelve a ejecutar.'
}

Push-Location $Frontend
try {
    if (-not (Test-Path (Join-Path $Frontend 'node_modules'))) {
        Write-Host 'Instalando dependencias del frontend ...'
        Invoke-Checked 'npm' @('ci')
    }
    Write-Host 'Compilando frontend ...'
    Invoke-Checked 'npm' @('run', 'build')
} finally {
    Pop-Location
}

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue) -or -not (Get-Command ffprobe -ErrorAction SilentlyContinue)) {
    Write-Warning 'No se encontró ffmpeg o ffprobe en PATH; la edición de audio no funcionará.'
}

$dataDir = if ($env:MUSICA_DIR) { $env:MUSICA_DIR } else { Join-Path $HOME 'Musica-app' }
Write-Host "Datos en: $dataDir"
$localDir = if ($env:MUSICA_LOCAL) { $env:MUSICA_LOCAL } else { Join-Path $HOME 'Music' }
Write-Host "Música local (solo cambia si apruebas un renombrado): $localDir"
Write-Host "Arrancando en http://127.0.0.1:$($env:MUSICA_PORT) (Ctrl+C para detener)"
Push-Location $Backend
try {
    & $Py -m app
} finally {
    Pop-Location
}
