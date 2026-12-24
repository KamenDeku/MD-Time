# Funciones sin ventanas del instalador: clasificar carpetas, leer y escribir .env y el asistente (con la interfaz inyectada).
# Windows PowerShell 5.1. No toca nada fuera de lo que se le pide; nunca mueve, copia, une ni borra música o bibliotecas.
# Se carga con «. .\Carpetas.ps1» desde Instalar.ps1 y desde Carpetas.Pruebas.ps1.

$script:NubePatrones = @('^OneDrive', '^Dropbox$', '^Google ?Drive', '^iCloud', '^MEGA$', '^pCloud')
$script:Utf8SinBom = New-Object System.Text.UTF8Encoding($false)

# ---------- Rutas ----------

# Ruta completa, con «\», sin barra final (salvo la raíz de una unidad). $null si no es absoluta de unidad ni de red.
function ConvertTo-RutaCompleta([string]$Ruta) {
    if ([string]::IsNullOrWhiteSpace($Ruta)) { return $null }
    $r = $Ruta.Trim().Trim('"').Replace('/', '\')
    if ($r -notmatch '^([A-Za-z]:\\|\\\\)') { return $null }
    try { $full = [System.IO.Path]::GetFullPath($r) } catch { return $null }
    if ($full -notmatch '^[A-Za-z]:\\$') { $full = $full.TrimEnd('\') }
    return $full
}

# Forma para comparar: minúsculas y sin barra final.
function Get-RutaClave([string]$Ruta) {
    if (-not $Ruta) { return '' }
    $r = $Ruta.Replace('/', '\')
    if ($r -notmatch '^[A-Za-z]:\\$') { $r = $r.TrimEnd('\') }
    return $r.ToLowerInvariant()
}

function Test-MismaCarpeta([string]$A, [string]$B) {
    return ((Get-RutaClave $A) -eq (Get-RutaClave $B))
}

# $true si $Hijo está dentro de $Padre (no si es la misma).
function Test-CarpetaDentro([string]$Hijo, [string]$Padre) {
    $h = Get-RutaClave $Hijo
    $p = Get-RutaClave $Padre
    if (-not $h -or -not $p) { return $false }
    if ($p -match '^[A-Za-z]:\\$') { return ($h -ne $p -and $h.StartsWith($p)) }
    return $h.StartsWith($p + '\')
}

function Test-RutaDeRed([string]$Completa) {
    if ($Completa.StartsWith('\\')) { return $true }
    try {
        $d = New-Object System.IO.DriveInfo($Completa.Substring(0, 1))
        if ($d.DriveType -eq [System.IO.DriveType]::Network) { return $true }
    } catch { }
    return $false
}

function Test-EnNube([string]$Completa, [string[]]$Raices) {
    foreach ($raiz in @($Raices)) {
        if ($raiz -and ((Test-MismaCarpeta $Completa $raiz) -or (Test-CarpetaDentro $Completa $raiz))) { return $true }
    }
    foreach ($segmento in @($Completa -split '\\')) {
        foreach ($patron in $script:NubePatrones) { if ($segmento -match $patron) { return $true } }
    }
    return $false
}

function Get-RaicesNube {
    return @($env:OneDrive, $env:OneDriveConsumer, $env:OneDriveCommercial | Where-Object { $_ })
}

function New-Clase([string]$Estado, [string]$Ruta, [string]$Mensaje) {
    return [pscustomobject]@{
        Estado = $Estado; Ruta = $Ruta; Mensaje = $Mensaje; Nube = $false; DentroDeMusica = $false
        Propuesta = $null; PropuestaEstado = $null; PropuestaMensaje = $null
    }
}

# Rechazos que valen para descargas y música: ruta inválida, red, \\wsl$, raíz de un disco o unidad que no existe.
function Get-RechazoComun([string]$Completa) {
    if (-not $Completa) { return 'Escribe una ruta completa, por ejemplo C:\Users\TU-USUARIO\Music.' }
    if (Test-RutaDeRed $Completa) { return 'No puedo usar una carpeta de red ni de WSL (\\wsl$). Elige una carpeta de este equipo.' }
    if ($Completa -match '^[A-Za-z]:\\$') { return 'No uses la raíz de un disco. Elige una carpeta dentro de él.' }
    if (-not (Test-Path -LiteralPath ($Completa.Substring(0, 3)))) { return 'No encuentro esa unidad.' }
    return $null
}

# Clasifica la carpeta de descargas según la tabla de la spec (§5.3). No crea ni cambia nada.
# Estados: Nueva (no existe o está vacía), Existente (tiene musica.db), Subcarpeta (tiene otras cosas: se propone Ruta\MD-Time), Rechazada.
function Get-ClasificacionCarpeta {
    param([string]$Ruta, [string]$Musica, [switch]$SinPropuesta, [string[]]$RaicesNube = (Get-RaicesNube))
    $full = ConvertTo-RutaCompleta $Ruta
    $rechazo = Get-RechazoComun $full
    if ($rechazo) { return (New-Clase 'Rechazada' $full $rechazo) }

    $musicaFull = if ($Musica) { ConvertTo-RutaCompleta $Musica } else { $null }
    $dentro = $false
    if ($musicaFull) {
        if (Test-MismaCarpeta $full $musicaFull) {
            return (New-Clase 'Rechazada' $full 'Esa es la carpeta de tu música. Las descargas necesitan su propia carpeta.')
        }
        if (Test-CarpetaDentro $musicaFull $full) {
            return (New-Clase 'Rechazada' $full 'Esa carpeta contiene a la de tu música. Elige una carpeta aparte o una dentro de la música.')
        }
        $dentro = (Test-CarpetaDentro $full $musicaFull)
    }

    if (Test-Path -LiteralPath $full -PathType Leaf) { return (New-Clase 'Rechazada' $full 'Eso es un archivo, no una carpeta.') }
    $nube = (Test-EnNube $full $RaicesNube)

    if (-not (Test-Path -LiteralPath $full -PathType Container)) {
        $c = New-Clase 'Nueva' $full 'Se creará una biblioteca nueva en esta carpeta.'
    } else {
        try { $items = @(Get-ChildItem -LiteralPath $full -Force -ErrorAction Stop) }
        catch { return (New-Clase 'Rechazada' $full 'No puedo leer esa carpeta. Elige otra.') }
        if ($items.Count -eq 0) {
            $c = New-Clase 'Nueva' $full 'Carpeta vacía: se usará para una biblioteca nueva.'
        } elseif (Test-Path -LiteralPath (Join-Path $full 'musica.db') -PathType Leaf) {
            $c = New-Clase 'Existente' $full 'Aquí ya hay una biblioteca de MD-Time. Se usará tal como está.'
        } else {
            $c = New-Clase 'Subcarpeta' $full 'Esa carpeta ya tiene otros archivos, así que MD-Time no la usará directamente.'
            if (-not $SinPropuesta) {
                $sub = Join-Path $full 'MD-Time'
                $cs = Get-ClasificacionCarpeta -Ruta $sub -Musica $Musica -SinPropuesta -RaicesNube $RaicesNube
                if ($cs.Estado -eq 'Subcarpeta') {
                    $cs = New-Clase 'Rechazada' $sub 'La subcarpeta MD-Time ya existe y tiene otros archivos que no son de MD-Time.'
                }
                $c.Propuesta = $cs.Ruta
                $c.PropuestaEstado = $cs.Estado
                $c.PropuestaMensaje = $cs.Mensaje
            }
        }
    }
    $c.Nube = $nube
    $c.DentroDeMusica = $dentro
    return $c
}

# La carpeta de música: tiene que existir y ser local. Solo se comprueba; nunca se escribe.
function Get-ClasificacionMusica {
    param([string]$Ruta)
    $full = ConvertTo-RutaCompleta $Ruta
    $rechazo = Get-RechazoComun $full
    if ($rechazo) { return (New-Clase 'Rechazada' $full $rechazo) }
    if (-not (Test-Path -LiteralPath $full -PathType Container)) {
        return (New-Clase 'Rechazada' $full 'Esa carpeta no existe. Elige la carpeta donde tienes tu música.')
    }
    try { [void]@(Get-ChildItem -LiteralPath $full -Force -ErrorAction Stop | Select-Object -First 1) }
    catch { return (New-Clase 'Rechazada' $full 'No tengo permiso para leer esa carpeta. Elige otra.') }
    return (New-Clase 'Existente' $full 'Se usará para buscar tu música.')
}

# ---------- .env ----------

# Valor listo para .env: comillas simples (sin interpolar); si lleva «'», comillas dobles con «$$» y «\"». Rutas con «/».
function ConvertTo-EnvValor([string]$Valor) {
    if ($Valor -match '[\r\n\x00]') { throw 'El valor tiene caracteres de control.' }
    $v = $Valor.Replace('\', '/')
    if (-not $v.Contains("'")) { return "'" + $v + "'" }
    return '"' + $v.Replace('"', '\"').Replace('$', '$$') + '"'
}

# Lo contrario, para lo que escribe ConvertTo-EnvValor y para valores a mano.
function ConvertFrom-EnvValor([string]$Crudo) {
    $t = $Crudo.Trim()
    if ($t.Length -ge 2 -and $t.StartsWith("'") -and $t.EndsWith("'")) { return $t.Substring(1, $t.Length - 2) }
    if ($t.Length -ge 2 -and $t.StartsWith('"') -and $t.EndsWith('"')) {
        return $t.Substring(1, $t.Length - 2).Replace('\"', '"').Replace('$$', '$')
    }
    return ($t -replace '\s+#.*$', '').Trim()
}

function Read-EnvTexto([string]$Archivo) {
    return [System.IO.File]::ReadAllText($Archivo, $script:Utf8SinBom)   # quita un BOM si lo hubiera
}

# Variables del .env (la última manda, como en Docker). Hashtable vacía si no hay archivo.
function Get-EnvValores([string]$Archivo) {
    $r = @{}
    if (-not (Test-Path -LiteralPath $Archivo -PathType Leaf)) { return $r }
    foreach ($linea in @((Read-EnvTexto $Archivo) -split '\r?\n')) {
        if ($linea -match '^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_.-]*)\s*=(.*)$') {
            $r[$Matches[1]] = ConvertFrom-EnvValor $Matches[2]
        }
    }
    return $r
}

# Texto nuevo del .env: reemplaza las variables dadas, deja todas las demás líneas igual y añade las que falten.
function Get-EnvTextoNuevo([string]$Archivo, [System.Collections.Specialized.OrderedDictionary]$Valores) {
    $texto = ''
    if (Test-Path -LiteralPath $Archivo -PathType Leaf) { $texto = Read-EnvTexto $Archivo }
    $eol = if ($texto.Contains("`r`n")) { "`r`n" } else { "`n" }
    $lineas = @()
    if ($texto.Length -gt 0) {
        $lineas = @($texto -split '\r?\n')
        if ($lineas.Count -gt 0 -and $lineas[$lineas.Count - 1] -eq '') { $lineas = @($lineas[0..($lineas.Count - 2)]) }
    }
    $hechas = @{}
    $salida = New-Object System.Collections.Generic.List[string]
    foreach ($l in $lineas) {
        if ($l -match '^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_.-]*)\s*=' -and $Valores.Contains($Matches[1])) {
            $k = $Matches[1]
            if ($hechas.ContainsKey($k)) { continue }   # una repetición mandaría sobre la nueva
            $hechas[$k] = $true
            $salida.Add($k + '=' + (ConvertTo-EnvValor $Valores[$k]))
        } else {
            $salida.Add($l)
        }
    }
    foreach ($k in $Valores.Keys) {
        if (-not $hechas.ContainsKey($k)) { $salida.Add($k + '=' + (ConvertTo-EnvValor $Valores[$k])) }
    }
    return (($salida -join $eol) + $eol)
}

# Gancho solo para pruebas: se llama con el nombre de cada paso del guardado; si lanza, ese paso falla.
$script:GuardadoHook = $null
function Invoke-PasoGuardado([string]$Paso) { if ($script:GuardadoHook) { & $script:GuardadoHook $Paso } }

# Mensaje legible de un error de .NET (PowerShell envuelve el de verdad en InnerException).
function Get-MensajeError($Ex) {
    if ($Ex.InnerException -and $Ex.InnerException.Message) { return $Ex.InnerException.Message }
    return $Ex.Message
}

function Test-BytesIguales([byte[]]$A, [byte[]]$B) {
    return ([System.Convert]::ToBase64String($A) -ceq [System.Convert]::ToBase64String($B))
}

# Deja un archivo como estaba: con los bytes de antes, o sin existir. Devuelve un texto si no pudo, o $null.
function Restore-Archivo([string]$Ruta, [bool]$Existia, [byte[]]$Bytes) {
    try {
        $hay = Test-Path -LiteralPath $Ruta -PathType Leaf
        if ($Existia) {
            if ($hay -and (Test-BytesIguales ([System.IO.File]::ReadAllBytes($Ruta)) $Bytes)) { return $null }
            [System.IO.File]::WriteAllBytes($Ruta, $Bytes)
        } elseif ($hay) {
            [System.IO.File]::Delete($Ruta)
        }
        return $null
    } catch {
        return "No pude dejar $(Split-Path -Leaf $Ruta) como estaba ($(Get-MensajeError $_.Exception))."
    }
}

# Guarda el .env nuevo y la copia .env.anterior en un solo paso (File.Replace), UTF-8 sin BOM.
# Si falla algo, .env, .env.anterior y los temporales quedan como estaban y se lanza el error. Si ni siquiera eso se pudo,
# el error lleva en Data['Restos'] lo que quedó sin deshacer.
function Save-EnvTexto([string]$Archivo, [string]$Texto) {
    $dir = Split-Path -Parent $Archivo
    $anterior = Join-Path $dir '.env.anterior'
    $tmp = Join-Path $dir ('.env.nuevo-' + [guid]::NewGuid().ToString('N'))
    $aplicando = $false
    $existia = $false; $orig = $null; $antExistia = $false; $antOrig = $null
    try {
        Invoke-PasoGuardado 'escribir-temporal'
        [System.IO.File]::WriteAllText($tmp, $Texto, $script:Utf8SinBom)
        Invoke-PasoGuardado 'leer-actual'
        $existia = Test-Path -LiteralPath $Archivo -PathType Leaf
        if ($existia) { $orig = [System.IO.File]::ReadAllBytes($Archivo) }
        $antExistia = Test-Path -LiteralPath $anterior -PathType Leaf
        if ($antExistia) { $antOrig = [System.IO.File]::ReadAllBytes($anterior) }
        Invoke-PasoGuardado 'reemplazar'
        $aplicando = $true   # desde aquí pudo cambiar algo
        if ($existia) { [System.IO.File]::Replace($tmp, $Archivo, $anterior) } else { [System.IO.File]::Move($tmp, $Archivo) }
        Invoke-PasoGuardado 'despues-de-reemplazar'
    } catch {
        $ex = $_.Exception
        $restos = New-Object System.Collections.Generic.List[string]
        if ($aplicando) {
            $m = Restore-Archivo $Archivo $existia $orig; if ($m) { $restos.Add($m) }
            $m = Restore-Archivo $anterior $antExistia $antOrig; if ($m) { $restos.Add($m) }
        }
        if (Test-Path -LiteralPath $tmp) {
            try { [System.IO.File]::Delete($tmp) } catch { $restos.Add("No pude quitar el temporal $(Split-Path -Leaf $tmp).") }
        }
        if ($restos.Count -gt 0) { $ex.Data['Restos'] = ($restos -join ' ') }
        throw
    }
}

# Crea la carpeta y los padres que falten; anota en $Creadas (List[string]) cada una que crea esta llamada, de fuera adentro.
function New-CarpetaConRastro([string]$Ruta, $Creadas) {
    $faltan = New-Object System.Collections.Generic.List[string]
    $p = $Ruta
    while ($p -and -not (Test-Path -LiteralPath $p -PathType Container)) { $faltan.Insert(0, $p); $p = Split-Path -Parent $p }
    foreach ($f in $faltan) {
        [void][System.IO.Directory]::CreateDirectory($f)
        $Creadas.Add($f)
    }
}

# Quita las carpetas que creó esta ejecución, de dentro afuera, solo si siguen vacías (nunca recursivo).
# Devuelve un texto con lo que no pudo quitar, o $null.
function Remove-CarpetasCreadas($Creadas) {
    for ($i = $Creadas.Count - 1; $i -ge 0; $i--) {
        $p = $Creadas[$i]
        if (-not (Test-Path -LiteralPath $p)) { continue }
        try {
            if (@(Get-ChildItem -LiteralPath $p -Force -ErrorAction Stop).Count -gt 0) { return "La carpeta $p ya tiene archivos y no la quité." }
            [System.IO.Directory]::Delete($p, $false)
        } catch {
            return "No pude quitar la carpeta $p ($(Get-MensajeError $_.Exception))."
        }
    }
    return $null
}

# Compara la salida de «docker compose config --format json» con las rutas elegidas. $null si coinciden; si no, un texto.
function Compare-ComposeFuentes([string]$Json, [string]$Datos, [string]$Musica) {
    try { $cfg = ConvertFrom-Json -InputObject $Json } catch { return 'No entendí lo que Docker devolvió.' }
    $vols = @()
    if ($cfg -and $cfg.services -and $cfg.services.app -and $cfg.services.app.volumes) { $vols = @($cfg.services.app.volumes) }
    # «docker compose config» escribe cada «$» como «$$» en su salida: se deshace antes de comparar.
    $norm = { param($p) (($p -replace '\\', '/').TrimEnd('/')).ToLowerInvariant() }
    foreach ($par in @(@('/data', $Datos), @('/musica', $Musica))) {
        $v = @($vols | Where-Object { $_.target -eq $par[0] })
        if ($v.Count -ne 1) { return "Docker no conectó la carpeta $($par[0])." }
        if ((& $norm ([string]$v[0].source).Replace('$$', '$')) -ne (& $norm $par[1])) {
            return "Docker entiende otra ruta para $($par[0]); no cambio nada."
        }
    }
    return $null
}

# ---------- Contenedores de MD-Time ----------

$script:PuertoInterno = 8765

# Puerto de este equipo (127.0.0.1) publicado para el 8765 de dentro; $null si no hay.
function Get-HostPort($PortsObj) {
    if (-not $PortsObj) { return $null }
    $prop = $PortsObj.PSObject.Properties["$($script:PuertoInterno)/tcp"]
    if (-not $prop -or -not $prop.Value) { return $null }
    foreach ($b in @($prop.Value)) {
        $n = 0
        if ($b.HostIp -eq '127.0.0.1' -and [int]::TryParse("$($b.HostPort)", [ref]$n) -and $n -ge 1 -and $n -le 65535) { return $n }
    }
    return $null
}

# ¿Es un contenedor de MD-Time? Etiqueta de Compose «servicio app» más la señal propia de la imagen: el puerto 8765 y
# MUSICA_DIR=/data (el Dockerfile los pone en todas sus versiones). Otro proyecto con un servicio «app» no cumple lo segundo.
function Test-EsContenedorMDTime($Ci) {
    if (-not $Ci -or -not $Ci.Config) { return $false }
    $labels = $Ci.Config.Labels
    if (-not $labels) { return $false }
    $srv = $labels.PSObject.Properties['com.docker.compose.service']
    if (-not $srv -or "$($srv.Value)" -ne 'app') { return $false }
    if (@($Ci.Config.Env) -cnotcontains 'MUSICA_DIR=/data') { return $false }
    $exp = $Ci.Config.ExposedPorts
    return [bool]($exp -and $exp.PSObject.Properties["$($script:PuertoInterno)/tcp"])
}

# Todos los contenedores de MD-Time, en marcha o parados y con el nombre que sea (md-time-app-1, md-time-main-app-1...).
# $Docker: scriptblock {param($argumentos, $segundos)} -> objeto con Code, Out, Err. Solo lee (ps e inspect).
# Devuelve la lista (vacía si no hay) o $null si no se pudo mirar. Para recogerla: $l = Get-ContenedoresMDTime ... (y @($l) para contarla).
function Get-ContenedoresMDTime([scriptblock]$Docker) {
    $ps = & $Docker @('ps', '-a', '-q', '--no-trunc', '--filter', 'label=com.docker.compose.service=app') 20
    if ($ps.Code -ne 0) { return $null }
    $ids = @("$($ps.Out)" -split '\r?\n' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
    if ($ids.Count -eq 0) { return ,@() }
    $r = & $Docker (@('inspect') + $ids) 30
    if ($r.Code -ne 0) { return $null }
    try { $cis = @($r.Out | ConvertFrom-Json | ForEach-Object { $_ }) } catch { return $null }   # Windows PowerShell 5.1 devuelve la lista entera como un solo objeto: se separa
    $lista = @()
    foreach ($ci in $cis) {
        if (-not (Test-EsContenedorMDTime $ci)) { continue }
        $labels = $ci.Config.Labels
        $lab = { param($k) $p = $labels.PSObject.Properties[$k]; if ($p) { return "$($p.Value)" }; return '' }
        $lista += [pscustomobject]@{
            Id         = "$($ci.Id)"
            Nombre     = "$($ci.Name)".TrimStart('/')
            Proyecto   = (& $lab 'com.docker.compose.project')
            WorkDir    = (& $lab 'com.docker.compose.project.working_dir')
            Distro     = (& $lab 'desktop.docker.io/wsl-distro')
            Running    = ($ci.State.Running -eq $true)
            ImagenId   = "$($ci.Image)"            # sha256:... de la imagen con la que se creó
            ImagenNombre = "$($ci.Config.Image)"   # el nombre con el que Compose la construyó (md-time-app...)
            LivePort   = (Get-HostPort $ci.NetworkSettings.Ports)
            ConfigPort = (Get-HostPort $ci.HostConfig.PortBindings)
        }
    }
    return ,@($lista)   # la coma conserva la lista vacía: $null queda para «no se pudo mirar»
}

# Primera línea no vacía de un texto (para citar el error de Docker sin volcar todo).
function Get-PrimeraLinea([string]$Texto) {
    foreach ($l in @("$Texto" -split '\r?\n')) { $t = $l.Trim(); if ($t) { if ($t.Length -gt 300) { return $t.Substring(0, 300) }; return $t } }
    return '(sin mensaje)'
}

# Ejecuta un programa dejando su texto en la ventana y devuelve SOLO el código de salida (un entero: nada de lo que escriba se mezcla con el valor devuelto).
function Invoke-DockerVisible([string]$Exe, [string[]]$Argumentos) {
    $ErrorActionPreference = 'Continue'   # lo que docker escribe por stderr (el progreso de «build») no es un error de PowerShell
    & $Exe @Argumentos | Out-Host
    return [int]$LASTEXITCODE
}

# Los contenedores de $Todos que el usuario aceptó reemplazar (por Id). Recógelos con @(Select-Aceptados ...).
function Select-Aceptados($Todos, $Antiguos) {
    $ids = @(@($Antiguos) | Where-Object { $_ } | ForEach-Object { $_.Id })
    return @(@($Todos) | Where-Object { $_ -and ($ids -contains $_.Id) })   # quien llame lo recoge con @(...)
}

# Puerto de la instalación: el del MD-Time del mismo proyecto (o el de un antiguo en marcha) si sigue valiendo; si no, el primero libre de 8780 a 8789.
# $PuertoLibre: {param($numero)} -> $true si está libre. Devuelve $null si no hay ninguno.
function Get-PuertoInstalacion($Todos, $Antiguos, [string]$Proyecto, [scriptblock]$PuertoLibre) {
    $ref = @(@($Todos) | Where-Object { $_ -and $_.Proyecto -eq $Proyecto }) | Select-Object -First 1
    if (-not $ref) { $ref = @(@($Antiguos) | Where-Object { $_ -and $_.Running -and ($_.LivePort -or $_.ConfigPort) }) | Select-Object -First 1 }
    if ($ref) {
        $previo = if ($ref.LivePort) { $ref.LivePort } else { $ref.ConfigPort }
        if ($previo -and ($ref.Running -or (& $PuertoLibre $previo))) { return [int]$previo }   # el del anterior se libera al detenerlo
    }
    foreach ($c in 8780..8789) { if (& $PuertoLibre $c) { return $c } }
    return $null
}

# Pasos exactos para volver a usar un MD-Time que estaba en otra carpeta (Windows o una distro de WSL). $ConImagen: su imagen ya está de vuelta, no hace falta construir.
function Get-PasosVolver($Ct, [bool]$ConImagen = $false) {
    $up = if ($ConImagen) { 'docker compose up -d' } else { 'docker compose up -d --build' }
    if ($Ct.Distro) { return "abre una terminal de Windows y ejecuta: wsl -d $($Ct.Distro) · cd '$($Ct.WorkDir)' · $up" }
    if ($Ct.WorkDir) { return "abre Instalar.cmd de $($Ct.WorkDir), o abre una terminal en esa carpeta y ejecuta: $up" }
    return "abre el instalador (o arranca MD-Time) desde la carpeta de la que lo instalaste: $up"
}

# La pregunta de «¿reemplazar?». El MD-Time del mismo proyecto de Compose se SUSTITUYE (Docker lo recrea y puede no poderse reencender);
# los de otro proyecto solo se detienen y se vuelven a encender si el nuevo no arranca. Nunca se borra la biblioteca ni la música.
function Get-PreguntaReemplazo($Antiguos, [string]$Raiz, [string]$Proyecto) {
    $mismos = @(@($Antiguos) | Where-Object { $_.Proyecto -eq $Proyecto })
    $otros = @(@($Antiguos) | Where-Object { $_.Proyecto -ne $Proyecto })
    $lista = (@($Antiguos) | ForEach-Object {
        $donde = if ($_.Distro) { "$($_.WorkDir) (en WSL, distro $($_.Distro))" } elseif ($_.WorkDir) { $_.WorkDir } else { 'carpeta desconocida' }
        "  - $($_.Nombre), $(if ($_.Running) { 'en marcha' } else { 'parado' }), instalado desde: $donde"
    }) -join "`n"
    $q = "Ya hay un MD-Time en Docker que no es el de esta instalación:`n`n$lista`n`nEsta carpeta: $Raiz`n`n" +
        "Dos MD-Time no pueden usar la misma biblioteca a la vez. Tu música y tus bibliotecas no se borran, pero dejarás de ver la biblioteca de la instalación anterior hasta que elijas su carpeta."
    if ($mismos.Count -gt 0) {
        $q += "`n`nOjo: $(($mismos | ForEach-Object { $_.Nombre }) -join ', ') usa el mismo nombre de proyecto de Docker ($Proyecto) que este instalador. Si sigues, ese MD-Time será sustituido: " +
            "Docker lo recreará al arrancar el nuevo y es posible que no se pueda volver a encender tal cual. Su biblioteca y su música no se borran. " +
            "Antes de construir guardaré una copia de su imagen como $Proyecto-app:anterior. Para volver a usarlo después: " +
            (($mismos | ForEach-Object { Get-PasosVolver $_ $false }) -join ' | ') + "."
    }
    if ($otros.Count -gt 0) {
        $q += "`n`nSi sigues, $(($otros | ForEach-Object { $_.Nombre }) -join ', ') se detendrá justo antes de arrancar el nuevo (si el nuevo no arranca, se vuelve a encender). No se borra: ni él ni sus datos."
    }
    return "$q`n`n¿Continuar?"
}

# Antes de construir: la construcción reutiliza el nombre de la imagen ($Proyecto-app), así que la del MD-Time del mismo proyecto que viene de otra
# carpeta se conserva con otra etiqueta ($Proyecto-app:anterior). Solo etiqueta: no borra nada. Ok=$false si no se pudo (el instalador pregunta).
function Save-ImagenAnterior([scriptblock]$Docker, $Antiguos, [string]$Proyecto) {
    $etiqueta = "$Proyecto-app:anterior"
    $mismos = @(@($Antiguos) | Where-Object { $_ -and $_.Proyecto -eq $Proyecto })
    if ($mismos.Count -eq 0) { return [pscustomobject]@{ Ok = $true; Guardada = $false; Etiqueta = ''; Mensaje = '' } }
    $ct = @($mismos | Where-Object { $_.ImagenId }) | Select-Object -First 1
    if (-not $ct) {
        return [pscustomobject]@{ Ok = $false; Guardada = $false; Etiqueta = ''; Mensaje = "No sé qué imagen usa el MD-Time anterior ($($mismos[0].Nombre))." }
    }
    $x = & $Docker @('tag', $ct.ImagenId, $etiqueta) 30
    if ($x.Code -ne 0) {
        return [pscustomobject]@{ Ok = $false; Guardada = $false; Etiqueta = ''; Mensaje = "No pude guardar la imagen del MD-Time anterior ($($ct.Nombre)) como ${etiqueta}: $(Get-PrimeraLinea $x.Err)" }
    }
    return [pscustomobject]@{ Ok = $true; Guardada = $true; Etiqueta = $etiqueta; Mensaje = '' }
}

# Detiene los contenedores antiguos que estén en marcha (no los borra, ni sus volúmenes), llama a $Arrancar (devuelve el código de salida del arranque)
# y, si el nuevo no arranca, cuenta lo que de verdad pasó con cada uno. Nunca borra nada (ni contenedores, ni imágenes, ni volúmenes).
#   - Los de otro proyecto de Compose no los toca «up»: si se detuvieron, se vuelven a encender.
#   - Los del MISMO proyecto (de otra carpeta o de WSL) los recrea Compose: tras un fallo se mira si el contenedor sigue existiendo; si ya no, se vuelve a
#     poner la imagen guardada ($ImagenGuardada, de Save-ImagenAnterior) con su nombre y se dan los pasos exactos para su carpeta.
# Devuelve Ok, Mensaje, Detenidos, Reencendidos, NoReactivados (existen pero no arrancan), Desaparecidos (ya no existen) y Sustituidos (Ok: los recreados).
function Invoke-ReemplazoAntiguos([scriptblock]$Docker, $Antiguos, [scriptblock]$Arrancar, [string]$Proyecto = 'md-time', $ImagenGuardada = $null) {
    $lista = @(@($Antiguos) | Where-Object { $_ })
    $mismos = @($lista | Where-Object { $_.Proyecto -eq $Proyecto })
    $detenidos = New-Object System.Collections.Generic.List[object]
    $nombres = { param($l) @($l | ForEach-Object { $_.Nombre }) }
    $resultado = { param($ok, $m, $enc, $no, $desap, $sust)
        [pscustomobject]@{ Ok = $ok; Mensaje = $m; Detenidos = (& $nombres $detenidos); Reencendidos = (& $nombres $enc); NoReactivados = (& $nombres $no); Desaparecidos = (& $nombres $desap); Sustituidos = (& $nombres $sust) }
    }
    $reactivar = {   # vuelve a encender lo detenido; devuelve los que se encendieron y los que no
        $enc = @(); $fallan = @()
        foreach ($d in $detenidos) {
            $x = & $Docker @('start', $d.Id) 60
            if ($x.Code -eq 0) { $enc += $d } else { $fallan += $d }
        }
        return [pscustomobject]@{ Encendidos = $enc; Fallan = $fallan }
    }
    foreach ($a in $lista) {
        if (-not $a.Running) { continue }
        $x = & $Docker @('stop', $a.Id) 90
        if ($x.Code -ne 0) {
            $r = & $reactivar
            $m = "No pude detener el MD-Time anterior $($a.Nombre) y no arranco el nuevo."
            if ($r.Fallan.Count -gt 0) { $m += " Además no pude volver a encender: $((& $nombres $r.Fallan) -join ', ')." }
            elseif ($detenidos.Count -gt 0) { $m += ' Los que había detenido ya están encendidos otra vez.' }
            return (& $resultado $false $m $r.Encendidos $r.Fallan @() @())
        }
        $detenidos.Add($a)
    }
    $salida = @(& $Arrancar)   # el código es lo último que devuelve (lo anterior es texto de Docker)
    $codigo = if ($salida.Count -gt 0) { $salida[$salida.Count - 1] } else { 1 }
    if ([int]$codigo -eq 0) {
        return (& $resultado $true 'MD-Time arrancó.' @() @() @() $mismos)
    }

    # El nuevo no arrancó. Primero se vuelve a encender lo que se detuvo; después se mira, de los del mismo proyecto, si siguen existiendo.
    $r = & $reactivar
    $existe = {   # 'Existe', 'Desaparecido' o 'Desconocido' (Docker no respondió)
        param($ct)
        $x = & $Docker @('inspect', '--type', 'container', '--format', '{{.Id}}', $ct.Id) 30
        if ($x.Code -eq 0) { return 'Existe' }
        if ("$($x.Err)" -match '(?i)no such') { return 'Desaparecido' }
        return 'Desconocido'
    }
    $noEnc = @(); $desap = @(); $dudas = @()
    foreach ($ct in @($r.Fallan | Where-Object { $_.Proyecto -ne $Proyecto })) { $noEnc += $ct }
    foreach ($ct in @(@($r.Fallan | Where-Object { $_.Proyecto -eq $Proyecto }) + @($mismos | Where-Object { $d = $_; -not ($detenidos | Where-Object { $_.Id -eq $d.Id }) }))) {
        switch (& $existe $ct) {
            'Existe' { if ($r.Fallan | Where-Object { $_.Id -eq $ct.Id }) { $noEnc += $ct } }   # parado como estaba: no hay nada que contar
            'Desaparecido' { $desap += $ct }
            default { $dudas += $ct }
        }
    }
    $m = "El MD-Time nuevo no arrancó (código $codigo)."
    if ($r.Encendidos.Count -gt 0) { $m += " Volví a encender el anterior: $((& $nombres $r.Encendidos) -join ', ')." }
    if ($noEnc.Count -gt 0) { $m += " No pude volver a encender el anterior: $((& $nombres $noEnc) -join ', '). Enciéndelo desde Docker Desktop." }
    $guardada = [bool]($ImagenGuardada -and $ImagenGuardada.Guardada)
    foreach ($ct in $desap) {
        $destino = if ($ct.ImagenNombre -and -not $ct.ImagenNombre.StartsWith('sha256:')) { $ct.ImagenNombre } else { "$Proyecto-app" }
        $restaurada = $false
        if ($guardada) { $restaurada = ((& $Docker @('tag', $ImagenGuardada.Etiqueta, $destino) 30).Code -eq 0) }
        $m += " El MD-Time anterior $($ct.Nombre) ya no existe: Docker lo sustituyó al intentar arrancar el nuevo, así que no pude volver a encenderlo. Su biblioteca y su música no se borraron."
        if ($restaurada) { $m += " Volví a poner su imagen como $destino. Para volver a usarlo, $(Get-PasosVolver $ct $true)." }
        elseif ($guardada) { $m += " No pude volver a poner su imagen: sigue guardada como $($ImagenGuardada.Etiqueta). Para volver a usarlo, ejecuta «docker tag $($ImagenGuardada.Etiqueta) $destino» y después $(Get-PasosVolver $ct $false)." }
        else { $m += " Como no tengo una copia de su imagen, para volver a usarlo $(Get-PasosVolver $ct $false)." }
    }
    foreach ($ct in $dudas) {
        $m += " No pude comprobar si el MD-Time anterior $($ct.Nombre) sigue existiendo (Docker no respondió). Si no aparece en Docker Desktop, para volver a usarlo"
        if ($guardada) { $m += ", ejecuta «docker tag $($ImagenGuardada.Etiqueta) $Proyecto-app» y después $(Get-PasosVolver $ct $true)." }
        else { $m += " $(Get-PasosVolver $ct $false)." }
    }
    return (& $resultado $false $m $r.Encendidos $noEnc $desap @())
}

# ---------- Asistente ----------

function New-Resultado([string]$Resultado, [string]$Mensaje, $Datos = $null, $Musica = $null, $Antiguos = @()) {
    return [pscustomobject]@{ Resultado = $Resultado; Mensaje = $Mensaje; Datos = $Datos; Musica = $Musica; Antiguos = @($Antiguos) }
}

# Pregunta las dos carpetas y deja .env listo. No hace nada hasta la confirmación final; cancelar en cualquier paso no cambia nada.
# $Ui:      Elegir {param($cual,$inicial)} -> ruta o $null (cancelar) · Si {param($texto)} -> $true/$false (el «No» es el valor por defecto) · Aviso {param($texto)}
# $Entorno: Contenedores {} -> lista de los MD-Time de Docker (Get-ContenedoresMDTime; $null si no se pudo mirar) · TrabajosEnCurso {param($contenedor)} -> n (-1 si no se pudo mirar)
#           ValidarCompose {param($envTemporal,$datos,$musica)} -> $null si Docker entiende las rutas, o un texto de error
# Resultado.Antiguos: los MD-Time que el usuario aceptó reemplazar; el instalador los detiene justo antes de arrancar el nuevo (Invoke-ReemplazoAntiguos).
# Resultados: Guardado, SinCambios, Cancelado, Error.
function Invoke-AsistenteCarpetas {
    param(
        [Parameter(Mandatory)][string]$Raiz,
        [Parameter(Mandatory)][hashtable]$Ui,
        [Parameter(Mandatory)][hashtable]$Entorno,
        [Parameter(Mandatory)][string]$PropuestaDatos,
        [Parameter(Mandatory)][string]$PropuestaMusica,
        [string[]]$RaicesNube = (Get-RaicesNube),
        [string]$Proyecto = 'md-time'   # nombre del proyecto de Compose con el que instala el instalador
    )
    $cancelado = New-Resultado 'Cancelado' 'No se cambió nada.'
    $envPath = Join-Path $Raiz '.env'
    $actual = Get-EnvValores $envPath
    $datosActual = $actual['MUSICA_DIR']
    $musicaActual = $actual['MUSICA_LOCAL']
    $datosLocal = Join-Path $Raiz 'data'
    if (-not $datosActual -and (Test-Path -LiteralPath (Join-Path $datosLocal 'musica.db') -PathType Leaf)) {
        $datosActual = $datosLocal   # sin .env, la biblioteca de «data» es la que se ve hoy
    }

    # 1) ¿Ya hay algún MD-Time en Docker (en marcha o parado, con el nombre que tenga)? Con trabajos en curso en cualquiera no se sigue;
    #    si no es el de esta carpeta y este proyecto, se enseñan y se pregunta (dos MD-Time no pueden usar la misma biblioteca a la vez).
    $cts = & $Entorno.Contenedores
    if ($null -eq $cts) {
        if (-not (& $Ui.Si "No pude comprobar si ya hay un MD-Time en Docker. Si lo hay y está haciendo descargas o conversiones, se interrumpirán.`n`n¿Continuar de todos modos?")) { return $cancelado }
        $cts = @()
    }
    $cts = @($cts)
    $conTrabajos = @(); $sinMirar = @()
    foreach ($ct in @($cts | Where-Object { $_.Running })) {
        $n = [int](& $Entorno.TrabajosEnCurso $ct)
        if ($n -gt 0) { $conTrabajos += "$($ct.Nombre): $n" } elseif ($n -lt 0) { $sinMirar += $ct.Nombre }
    }
    if ($conTrabajos.Count -gt 0) {
        $total = 0; foreach ($t in $conTrabajos) { $total += [int]($t -replace '^.*: ', '') }
        & $Ui.Aviso "Hay $total descargas o conversiones en curso ($($conTrabajos -join '; ')). Si sigues se interrumpirían.`n`nEspera a que terminen y abre Instalar.cmd otra vez."
        return (New-Resultado 'Cancelado' 'Hay trabajos en curso. No se cambió nada.')
    }
    if ($sinMirar.Count -gt 0 -and -not (& $Ui.Si "No pude comprobar si hay descargas o conversiones en curso en $($sinMirar -join ', '). Si las hay, se interrumpirán.`n`n¿Continuar de todos modos?")) {
        return $cancelado
    }
    $antiguos = @($cts | Where-Object { -not ((-not $_.Distro) -and $_.Proyecto -eq $Proyecto -and $_.WorkDir -and (Test-MismaCarpeta $_.WorkDir $Raiz)) })
    if ($antiguos.Count -gt 0 -and -not (& $Ui.Si (Get-PreguntaReemplazo $antiguos $Raiz $Proyecto))) { return $cancelado }

    # 2) Las dos carpetas.
    $iniDatos = if ($datosActual) { $datosActual } else { $PropuestaDatos }
    $iniMusica = if ($musicaActual) { $musicaActual } else { $PropuestaMusica }
    $datos = $null; $musica = $null; $claseDatos = $null
    while ($true) {
        $datos = $null
        while (-not $datos) {
            $sel = & $Ui.Elegir 'datos' $iniDatos
            if (-not $sel) { return $cancelado }
            $cl = Get-ClasificacionCarpeta -Ruta $sel -Musica $musica -RaicesNube $RaicesNube
            if ($cl.Estado -eq 'Rechazada') { & $Ui.Aviso $cl.Mensaje; $iniDatos = $sel; continue }
            if ($cl.Estado -eq 'Subcarpeta') {
                if ($cl.PropuestaEstado -eq 'Rechazada') { & $Ui.Aviso "$($cl.Mensaje)`n$($cl.PropuestaMensaje)"; $iniDatos = $sel; continue }
                if (-not (& $Ui.Si "$($cl.Mensaje)`n`n¿Usar en su lugar la subcarpeta $($cl.Propuesta)?")) { $iniDatos = $sel; continue }
                $cl = Get-ClasificacionCarpeta -Ruta $cl.Propuesta -Musica $musica -SinPropuesta -RaicesNube $RaicesNube
                if ($cl.Estado -eq 'Rechazada') { & $Ui.Aviso $cl.Mensaje; continue }
            }
            if ($cl.Nube -and -not (& $Ui.Si "Esa carpeta está en OneDrive u otra nube. Los programas de sincronización pueden bloquear o duplicar archivos de la base de datos; se recomienda otra.`n`n¿Usarla de todos modos?")) {
                $iniDatos = $sel; continue
            }
            if ($cl.Estado -eq 'Existente') { & $Ui.Aviso $cl.Mensaje }
            $datos = $cl.Ruta; $claseDatos = $cl
        }
        $musica = $null
        while (-not $musica) {
            $sel = & $Ui.Elegir 'musica' $iniMusica
            if (-not $sel) { return $cancelado }
            $cm = Get-ClasificacionMusica -Ruta $sel
            if ($cm.Estado -eq 'Rechazada') { & $Ui.Aviso $cm.Mensaje; $iniMusica = $sel; continue }
            $musica = $cm.Ruta
        }
        $cruce = Get-ClasificacionCarpeta -Ruta $datos -Musica $musica -SinPropuesta -RaicesNube $RaicesNube
        if ($cruce.Estado -eq 'Rechazada') { & $Ui.Aviso $cruce.Mensaje; $iniDatos = $datos; $iniMusica = $musica; continue }
        break
    }

    # 3) Resumen y confirmación (el «No» es lo que queda si se cierra la ventana).
    $cambiaDatos = [bool]$datosActual -and -not (Test-MismaCarpeta $datosActual $datos)
    $cambiaMusica = [bool]$musicaActual -and -not (Test-MismaCarpeta $musicaActual $musica)
    $hayEnv = (Test-Path -LiteralPath $envPath -PathType Leaf)
    $sinCambios = $hayEnv -and $datosActual -and $musicaActual -and -not $cambiaDatos -and -not $cambiaMusica
    if ($sinCambios) {
        return (New-Resultado 'SinCambios' 'Las carpetas ya eran esas. No se cambió nada.' $datos $musica $antiguos)
    }
    $estado = switch ($claseDatos.Estado) { 'Existente' { 'biblioteca existente, se usa tal como está' } default { 'biblioteca nueva' } }
    $resumen = "Descargas: $datos ($estado)`nMúsica: $musica`n`nMD-Time no mueve, copia ni borra tu música."
    if ($cambiaDatos -and (Test-Path -LiteralPath $datosActual -PathType Container)) {
        $mostrar = ConvertTo-RutaCompleta $datosActual
        if (-not $mostrar) { $mostrar = $datosActual }
        $resumen += "`n`nTu biblioteca actual ($mostrar) no se borra, pero dejarás de verla hasta que vuelvas a elegirla."
    }
    if (-not (& $Ui.Si "$resumen`n`n¿Guardar estas carpetas?")) { return $cancelado }

    # 4) Comprobar con Docker, crear la carpeta de descargas si falta y escribir .env. Hasta aquí no se cambió nada.
    #    Si algo falla desde que se crea la carpeta, se deshace todo: .env y .env.anterior como estaban y se quitan las carpetas que creó este intento (si siguen vacías).
    $valores = New-Object System.Collections.Specialized.OrderedDictionary
    $valores['MUSICA_DIR'] = $datos
    $valores['MUSICA_LOCAL'] = $musica
    $creadas = New-Object System.Collections.Generic.List[string]
    $prueba = $null
    try {
        $texto = Get-EnvTextoNuevo $envPath $valores
        $tmp = Join-Path ([System.IO.Path]::GetTempPath()) ('mdtime-env-' + [guid]::NewGuid().ToString('N') + '.tmp')
        try {
            [System.IO.File]::WriteAllText($tmp, $texto, $script:Utf8SinBom)
            $problema = & $Entorno.ValidarCompose $tmp $datos $musica
        } finally {
            if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue }
        }
        if ($problema) { return (New-Resultado 'Error' "$problema No se cambió nada.") }

        Invoke-PasoGuardado 'crear-carpeta'
        New-CarpetaConRastro $datos $creadas
        Invoke-PasoGuardado 'prueba-escritura'
        $prueba = Join-Path $datos ('.md-time-prueba-' + [guid]::NewGuid().ToString('N'))
        [System.IO.File]::WriteAllText($prueba, 'x')
        [System.IO.File]::Delete($prueba)
        $prueba = $null
        Invoke-PasoGuardado 'guardar-env'
        Save-EnvTexto $envPath $texto
    } catch {
        $restos = New-Object System.Collections.Generic.List[string]
        $detalle = Get-MensajeError $_.Exception
        if ($_.Exception.Data.Contains('Restos')) { $restos.Add([string]$_.Exception.Data['Restos']) }
        if ($prueba -and (Test-Path -LiteralPath $prueba)) {
            try { [System.IO.File]::Delete($prueba) } catch { $restos.Add("No pude quitar el archivo de prueba $prueba.") }
        }
        $m = Remove-CarpetasCreadas $creadas; if ($m) { $restos.Add($m) }
        if ($restos.Count -gt 0) {
            return (New-Resultado 'Error' "No pude guardar las carpetas: $detalle`n`nNo pude deshacerlo todo: $($restos -join ' ')")
        }
        return (New-Resultado 'Error' "No pude guardar las carpetas: $detalle`n`nNo se cambió nada.")
    }
    return (New-Resultado 'Guardado' 'Carpetas guardadas.' $datos $musica $antiguos)
}
