# Instala (o con -Quitar, elimina) los accesos de MD-Time en el menú Inicio y los enlaces
# mdtime-encender: / mdtime-apagar: que usan los botones ⏻ de la app.
# Windows PowerShell 5.1, sin permisos de administrador. Repetible.
param([switch]$Quitar)
$ErrorActionPreference = 'Stop'

$AppDir    = Join-Path $env:LOCALAPPDATA 'MD-Time'
$Manifest  = Join-Path $AppDir 'iconos.txt'
$Marca     = 'MD-Time (iconos de Docker)'
$MarcaReg  = 'MarcaMDTime'
$Scripts   = @('MD-Time.ps1', 'Detener-MD-Time.ps1', 'Instalar-iconos.ps1')
$IconoDst  = Join-Path $AppDir 'MD-Time.ico'
$Powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$Esquemas  = @(
    @{ Nombre = 'mdtime-encender'; Texto = 'URL:MD-Time encender'; Script = 'MD-Time.ps1';         Extra = '-SinVentana' },
    @{ Nombre = 'mdtime-apagar';   Texto = 'URL:MD-Time apagar';   Script = 'Detener-MD-Time.ps1'; Extra = '-Silencioso' }
)
$shell = New-Object -ComObject WScript.Shell

function Read-Link([string]$Path) { $shell.CreateShortcut($Path) }
function Get-Hash([string]$Path) { (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash }
function Get-RegPath([string]$Nombre) { "HKCU:\Software\Classes\$Nombre" }
function Test-RegMia([string]$Nombre) {
    $k = Get-RegPath $Nombre
    return ((Test-Path -LiteralPath $k) -and ((Get-ItemProperty -LiteralPath $k).$MarcaReg -eq $Marca))
}

# Manifiesto: «ACCESO|ruta», «ARCHIVO|sha256|ruta», «CLAVE|nombre». Una línea sin prefijo
# (versión anterior, que solo listaba accesos) es una ruta de acceso.
function Read-Manifest {
    $r = @{ Accesos = @(); Archivos = @{}; Claves = @() }
    if (-not (Test-Path -LiteralPath $Manifest)) { return $r }
    foreach ($l in (Get-Content -LiteralPath $Manifest -Encoding UTF8)) {
        if (-not $l) { continue }
        if ($l.StartsWith('ARCHIVO|')) {
            $p = $l.Split('|', 3)
            if ($p.Count -eq 3) { $r.Archivos[$p[2]] = $p[1] }
        } elseif ($l.StartsWith('CLAVE|')) {
            $r.Claves += $l.Substring(6)
        } elseif ($l.StartsWith('ACCESO|')) {
            $r.Accesos += $l.Substring(7)
        } else {
            $r.Accesos += $l
        }
    }
    return $r
}

function Remove-Accesos([string[]]$Rutas) {
    foreach ($p in $Rutas) {
        if ($p -and (Test-Path -LiteralPath $p) -and (Read-Link $p).Description -eq $Marca) {
            Remove-Item -LiteralPath $p -Force
            Write-Host "Eliminado: $p"
        }
    }
}

if ($Quitar) {
    $m = Read-Manifest
    Remove-Accesos $m.Accesos
    # Un enlace se borra solo si consta en el manifiesto y tiene la marca de MD-Time.
    foreach ($n in ($Esquemas | ForEach-Object { $_.Nombre })) {
        if (-not (Test-Path -LiteralPath (Get-RegPath $n))) { continue }
        if (-not (Test-RegMia $n)) {
            Write-Warning "El enlace $n`: existe pero no es de MD-Time; lo dejo."
        } elseif ($m.Claves -notcontains $n) {
            Write-Warning "El enlace $n`: tiene la marca de MD-Time pero no consta en el manifiesto; lo dejo. Repetir la instalación lo anota."
        } else {
            Remove-Item -LiteralPath (Get-RegPath $n) -Recurse -Force
            Write-Host "Eliminado el enlace $n`:"
        }
    }
    # Solo se borra lo que consta en el manifiesto y no ha cambiado desde que se copió.
    foreach ($f in ($Scripts + 'MD-Time.ico' + 'favicon.ico')) {
        $p = Join-Path $AppDir $f
        if (-not (Test-Path -LiteralPath $p)) { continue }
        if (-not $m.Archivos.ContainsKey($p)) {
            Write-Warning "No consta que $p sea de MD-Time; lo dejo."
        } elseif ((Get-Hash $p) -ne $m.Archivos[$p]) {
            Write-Warning "$p cambió desde la instalación; lo dejo."
        } else {
            Remove-Item -LiteralPath $p -Force
            Write-Host "Eliminado: $p"
        }
    }
    # Lo que crea MD-Time.ps1 al arrancar: el último puerto usado (no consta en el manifiesto).
    $ultimoPuerto = Join-Path $AppDir 'ultimo-puerto.txt'
    if (Test-Path -LiteralPath $ultimoPuerto) {
        Remove-Item -LiteralPath $ultimoPuerto -Force
        Write-Host "Eliminado: $ultimoPuerto"
    }
    if (Test-Path -LiteralPath $Manifest) { Remove-Item -LiteralPath $Manifest -Force }
    if ((Test-Path -LiteralPath $AppDir) -and -not (Get-ChildItem -LiteralPath $AppDir -Force)) {
        Remove-Item -LiteralPath $AppDir -Force
    }
    Write-Host 'Quitado. El registro y el archivo de Docker (si existen) se dejaron en la carpeta.'
    exit 0
}

$Origen = $PSScriptRoot
$IconoSrc = Join-Path $Origen '..\frontend\public\favicon.ico'
if (-not (Test-Path -LiteralPath $IconoSrc)) { $IconoSrc = Join-Path $Origen 'favicon.ico' }
if (-not (Test-Path -LiteralPath $IconoSrc)) { throw 'No encuentro favicon.ico (frontend\public).' }

$previo = Read-Manifest
New-Item -ItemType Directory -Path $AppDir -Force | Out-Null
$archivos = @{}
foreach ($f in $Scripts) {
    $src = Join-Path $Origen $f
    if (-not (Test-Path -LiteralPath $src)) { throw "Falta $f junto a este script." }
    $dst = Join-Path $AppDir $f
    if ((Resolve-Path -LiteralPath $src).Path -ne $dst) { Copy-Item -LiteralPath $src -Destination $dst -Force }
    Unblock-File -LiteralPath $dst
    $archivos[$dst] = Get-Hash $dst
}
Copy-Item -LiteralPath $IconoSrc -Destination $IconoDst -Force
$archivos[$IconoDst] = Get-Hash $IconoDst
# La copia de instalación (README) deja también favicon.ico en la carpeta: se anota para poder quitarlo.
$faviconCopia = Join-Path $AppDir 'favicon.ico'
if ((Test-Path -LiteralPath $faviconCopia) -and (Get-Hash $faviconCopia) -eq (Get-Hash $IconoSrc)) {
    $archivos[$faviconCopia] = Get-Hash $faviconCopia
}

# Enlaces mdtime-encender: y mdtime-apagar: (sin %1: nada del enlace llega al script).
$claves = @()
foreach ($e in $Esquemas) {
    $k = Get-RegPath $e.Nombre
    if ((Test-Path -LiteralPath $k) -and -not (Test-RegMia $e.Nombre)) {
        Write-Warning "Ya existe el enlace $($e.Nombre): y no es de MD-Time. No lo toco."
        continue
    }
    New-Item -Path $k -Force | Out-Null
    Set-ItemProperty -LiteralPath $k -Name '(default)' -Value $e.Texto
    Set-ItemProperty -LiteralPath $k -Name 'URL Protocol' -Value ''
    Set-ItemProperty -LiteralPath $k -Name $MarcaReg -Value $Marca
    $cmd = "$k\shell\open\command"
    New-Item -Path $cmd -Force | Out-Null
    $orden = '"' + $Powershell + '" -NoProfile -ExecutionPolicy RemoteSigned -WindowStyle Hidden -File "' +
        (Join-Path $AppDir $e.Script) + '" ' + $e.Extra
    Set-ItemProperty -LiteralPath $cmd -Name '(default)' -Value $orden
    $claves += $e.Nombre
    Write-Host "Enlace registrado: $($e.Nombre):"
}

# Accesos: solo en el menú Inicio. Los propios que dejó la versión anterior en el escritorio se quitan.
$programas = [Environment]::GetFolderPath('Programs')
$escritorio = [Environment]::GetFolderPath('Desktop')
$accesos = @(
    @{ Nombre = 'MD-Time';         Alterno = 'MD-Time (Docker)';         Script = 'MD-Time.ps1' },
    @{ Nombre = 'Detener MD-Time'; Alterno = 'Detener MD-Time (Docker)'; Script = 'Detener-MD-Time.ps1' }
)
if ($escritorio -and (Test-Path -LiteralPath $escritorio)) {
    $viejos = foreach ($a in $accesos) { Join-Path $escritorio "$($a.Nombre).lnk"; Join-Path $escritorio "$($a.Alterno).lnk" }
    Remove-Accesos @($viejos)
}

$creados = @()
if ($programas -and (Test-Path -LiteralPath $programas)) {
    foreach ($a in $accesos) {
        $nombre = $a.Nombre
        $ruta = Join-Path $programas "$nombre.lnk"
        if ((Test-Path -LiteralPath $ruta) -and (Read-Link $ruta).Description -ne $Marca) {
            Write-Warning "Ya existe '$nombre' en $programas y no es de estos iconos (¿la PWA instalada?). Uso '$($a.Alterno)'."
            $nombre = $a.Alterno
            $ruta = Join-Path $programas "$nombre.lnk"
            if ((Test-Path -LiteralPath $ruta) -and (Read-Link $ruta).Description -ne $Marca) {
                Write-Warning "Tampoco puedo usar '$nombre' en ${programas}: ya existe y no es mío. Lo omito."
                continue
            }
        }
        $lnk = $shell.CreateShortcut($ruta)
        $lnk.TargetPath = $Powershell
        $lnk.Arguments = '-NoProfile -ExecutionPolicy RemoteSigned -WindowStyle Hidden -File "' + (Join-Path $AppDir $a.Script) + '"'
        $lnk.WorkingDirectory = $AppDir
        $lnk.WindowStyle = 7
        $lnk.IconLocation = "$IconoDst,0"
        $lnk.Description = $Marca
        $lnk.Save()
        $creados += $ruta
        Write-Host "Creado: $ruta"
    }
}

# Une con lo anterior para que -Quitar elimine también lo de instalaciones previas
# (los accesos del escritorio ya quitados no se vuelven a anotar).
$accesosTodos = @($previo.Accesos + $creados) | Where-Object { $_ -and -not ($escritorio -and $_.StartsWith("$escritorio\", [StringComparison]::OrdinalIgnoreCase)) } | Select-Object -Unique
$lineas = @()
foreach ($a in $accesosTodos) { $lineas += "ACCESO|$a" }
$todosArchivos = @{}
foreach ($k in $previo.Archivos.Keys) { $todosArchivos[$k] = $previo.Archivos[$k] }
foreach ($k in $archivos.Keys) { $todosArchivos[$k] = $archivos[$k] }
foreach ($k in $todosArchivos.Keys) { $lineas += "ARCHIVO|$($todosArchivos[$k])|$k" }
$clavesTodas = @($previo.Claves + $claves) | Where-Object { $_ } | Select-Object -Unique
foreach ($c in $clavesTodas) { $lineas += "CLAVE|$c" }
Set-Content -LiteralPath $Manifest -Value $lineas -Encoding UTF8
Write-Host 'Listo.'
