# Pruebas de Carpetas.ps1 y de la recreación desde C:\ de MD-Time.ps1. Sin dependencias.
# Trabajan solo en una carpeta temporal propia (se borra al terminar); no tocan Docker, el registro ni %LOCALAPPDATA%\MD-Time.
# Uso: powershell -NoProfile -ExecutionPolicy Bypass -File windows\Carpetas.Pruebas.ps1   (sale con código 1 si algo falla)
$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }
. (Join-Path $PSScriptRoot 'Carpetas.ps1')

$script:Total = 0
$script:Fallos = New-Object System.Collections.Generic.List[string]
function Prueba([string]$Nombre, [scriptblock]$Cuerpo) {
    $script:Total++
    try { & $Cuerpo; Write-Host "  ok   $Nombre" }
    catch { $script:Fallos.Add("${Nombre}: $($_.Exception.Message)"); Write-Host "  FALLA $Nombre -> $($_.Exception.Message)" }
}
function Igual($Real, $Esperado, [string]$Que = '') {
    if ("$Real" -cne "$Esperado") { throw "$Que esperaba «$Esperado» y fue «$Real»" }
}
function Cierto([bool]$Cond, [string]$Que) { if (-not $Cond) { throw $Que } }
function Contiene([string]$Texto, [string]$Trozo) { if (-not $Texto.Contains($Trozo)) { throw "no contiene «$Trozo»: $Texto" } }

$Base = Join-Path ([System.IO.Path]::GetTempPath()) ('mdtime-pruebas-' + [guid]::NewGuid().ToString('N'))
[void](New-Item -ItemType Directory -Path $Base)
$script:N = 0
function Nueva-Carpeta([string]$Nombre = 'c') {
    $script:N++
    $d = Join-Path $Base ('{0:D3}' -f $script:N)
    [void](New-Item -ItemType Directory -Path $d)
    if ($Nombre -eq '') { return $d }
    $c = Join-Path $d $Nombre
    return $c
}
function Hash-Carpeta([string]$Dir) {   # nombres + contenido de todo lo que hay
    if (-not (Test-Path -LiteralPath $Dir)) { return 'AUSENTE' }
    $partes = foreach ($f in @(Get-ChildItem -LiteralPath $Dir -Recurse -Force | Sort-Object FullName)) {
        if ($f.PSIsContainer) { "D $($f.FullName)" } else { "F $($f.FullName) $((Get-FileHash -LiteralPath $f.FullName).Hash)" }
    }
    return ($partes -join "`n")
}
$Sin = @()   # sin raíces de nube del equipo real

try {
    Write-Host 'Clasificar carpetas (spec §5.3)'
    Prueba 'no existe -> Nueva (y no la crea)' {
        $d = Nueva-Carpeta 'MD-Time'
        $c = Get-ClasificacionCarpeta -Ruta $d -RaicesNube $Sin
        Igual $c.Estado 'Nueva'; Cierto (-not (Test-Path -LiteralPath $d)) 'creó la carpeta al clasificar'
    }
    Prueba 'vacía -> Nueva' {
        $d = Nueva-Carpeta; [void](New-Item -ItemType Directory $d)
        Igual (Get-ClasificacionCarpeta -Ruta $d -RaicesNube $Sin).Estado 'Nueva'
    }
    Prueba 'con musica.db -> Existente, con el aviso exacto' {
        $d = Nueva-Carpeta; [void](New-Item -ItemType Directory $d); Set-Content -LiteralPath (Join-Path $d 'musica.db') 'x'
        Set-Content -LiteralPath (Join-Path $d 'otra.txt') 'x'
        $c = Get-ClasificacionCarpeta -Ruta $d -RaicesNube $Sin
        Igual $c.Estado 'Existente'; Igual $c.Mensaje 'Aquí ya hay una biblioteca de MD-Time. Se usará tal como está.'
    }
    Prueba 'con otras cosas -> Subcarpeta y propone \MD-Time' {
        $d = Nueva-Carpeta; [void](New-Item -ItemType Directory $d); Set-Content -LiteralPath (Join-Path $d 'foto.jpg') 'x'
        $c = Get-ClasificacionCarpeta -Ruta $d -RaicesNube $Sin
        Igual $c.Estado 'Subcarpeta'; Igual $c.Propuesta (Join-Path $d 'MD-Time'); Igual $c.PropuestaEstado 'Nueva'
    }
    Prueba 'con una sola carpeta oculta también cuenta como «otras cosas»' {
        $d = Nueva-Carpeta; $o = Join-Path $d '.oculta'; [void](New-Item -ItemType Directory $o -Force)
        Igual (Get-ClasificacionCarpeta -Ruta $d -RaicesNube $Sin).Estado 'Subcarpeta'
    }
    Prueba 'subcarpeta MD-Time que ya tiene otras cosas -> propuesta rechazada' {
        $d = Nueva-Carpeta; $s = Join-Path $d 'MD-Time'; [void](New-Item -ItemType Directory $s -Force)
        Set-Content -LiteralPath (Join-Path $s 'x.txt') 'x'
        $c = Get-ClasificacionCarpeta -Ruta $d -RaicesNube $Sin
        Igual $c.Estado 'Subcarpeta'; Igual $c.PropuestaEstado 'Rechazada'
    }
    Prueba 'subcarpeta MD-Time que ya es una biblioteca -> propuesta Existente' {
        $d = Nueva-Carpeta; $s = Join-Path $d 'MD-Time'; [void](New-Item -ItemType Directory $s -Force)
        Set-Content -LiteralPath (Join-Path $s 'musica.db') 'x'; Set-Content -LiteralPath (Join-Path $d 'z.txt') 'x'
        Igual (Get-ClasificacionCarpeta -Ruta $d -RaicesNube $Sin).PropuestaEstado 'Existente'
    }
    Prueba 'es la carpeta de música -> Rechazada' {
        $m = Nueva-Carpeta; [void](New-Item -ItemType Directory $m)
        Igual (Get-ClasificacionCarpeta -Ruta $m -Musica $m -RaicesNube $Sin).Estado 'Rechazada'
        Igual (Get-ClasificacionCarpeta -Ruta ($m + '\') -Musica $m.ToUpper() -RaicesNube $Sin).Estado 'Rechazada' 'barra final y mayúsculas'
    }
    Prueba 'contiene a la de música -> Rechazada' {
        $d = Nueva-Carpeta; $m = Join-Path $d 'Musica'; [void](New-Item -ItemType Directory $m -Force)
        Igual (Get-ClasificacionCarpeta -Ruta $d -Musica $m -RaicesNube $Sin).Estado 'Rechazada'
    }
    Prueba 'dentro de la de música -> aceptada' {
        $m = Nueva-Carpeta; [void](New-Item -ItemType Directory $m); $d = Join-Path $m 'MD-Time'
        $c = Get-ClasificacionCarpeta -Ruta $d -Musica $m -RaicesNube $Sin
        Igual $c.Estado 'Nueva'; Cierto $c.DentroDeMusica 'no marcó DentroDeMusica'
    }
    Prueba 'una carpeta hermana con el mismo prefijo NO se toma por contenida' {
        $d = Nueva-Carpeta ''; $m = Join-Path $d 'Musica'; $x = Join-Path $d 'Musica2'
        [void](New-Item -ItemType Directory $m); [void](New-Item -ItemType Directory $x)
        $c = Get-ClasificacionCarpeta -Ruta $x -Musica $m -RaicesNube $Sin
        Igual $c.Estado 'Nueva'; Cierto (-not $c.DentroDeMusica) 'la tomó por contenida'
    }
    Prueba 'OneDrive (por nombre y por raíz del sistema) -> aviso de nube' {
        $c = Get-ClasificacionCarpeta -Ruta 'C:\Users\TU-USUARIO\OneDrive\Música\MD-Time' -RaicesNube $Sin
        Cierto $c.Nube 'OneDrive por nombre'
        $c = Get-ClasificacionCarpeta -Ruta 'C:\Users\TU-USUARIO\OneDrive - Empresa\MD-Time' -RaicesNube $Sin
        Cierto $c.Nube 'OneDrive - Empresa'
        $raiz = Nueva-Carpeta; [void](New-Item -ItemType Directory $raiz)
        $c = Get-ClasificacionCarpeta -Ruta (Join-Path $raiz 'datos') -RaicesNube @($raiz)
        Cierto $c.Nube 'raíz de nube del sistema'
        Cierto (-not (Get-ClasificacionCarpeta -Ruta (Join-Path $raiz 'datos') -RaicesNube $Sin).Nube) 'falso positivo'
        Cierto (Get-ClasificacionCarpeta -Ruta 'C:\Users\x\Dropbox\MD-Time' -RaicesNube $Sin).Nube 'Dropbox'
    }
    Prueba 'red, \\wsl$, \\wsl.localhost y raíz de un disco -> Rechazada' {
        foreach ($r in @('\\servidor\recurso\MD-Time', '\\wsl$\Debian\home\x', '\\wsl.localhost\Debian\home\x', '//servidor/recurso/x')) {
            Igual (Get-ClasificacionCarpeta -Ruta $r -RaicesNube $Sin).Estado 'Rechazada' $r
        }
        foreach ($r in @('C:\', 'C:/', 'c:')) { Igual (Get-ClasificacionCarpeta -Ruta $r -RaicesNube $Sin).Estado 'Rechazada' $r }
    }
    Prueba 'ruta relativa, vacía, archivo o unidad inexistente -> Rechazada' {
        foreach ($r in @('', '  ', 'datos\MD-Time', '.\x', 'Música')) { Igual (Get-ClasificacionCarpeta -Ruta $r -RaicesNube $Sin).Estado 'Rechazada' "«$r»" }
        $d = Nueva-Carpeta; Set-Content -LiteralPath $d 'x'
        Igual (Get-ClasificacionCarpeta -Ruta $d -RaicesNube $Sin).Estado 'Rechazada' 'archivo'
        $libre = [char[]]'ZYXWVUTSRQPONMLKJIHGFED' | Where-Object { -not (Test-Path -LiteralPath "${_}:\") } | Select-Object -First 1
        if ($libre) { Igual (Get-ClasificacionCarpeta -Ruta "${libre}:\datos" -RaicesNube $Sin).Estado 'Rechazada' 'unidad inexistente' }
    }
    Prueba 'acepta «/», comillas y acentos/espacios en la ruta' {
        $d = Nueva-Carpeta 'Música ñandú O''Brien $x #y'
        $c = Get-ClasificacionCarpeta -Ruta ('"' + $d.Replace('\', '/') + '"') -RaicesNube $Sin
        Igual $c.Estado 'Nueva'; Igual $c.Ruta $d
    }
    Prueba 'música: debe existir, ser local y no ser raíz; solo se consulta' {
        $m = Nueva-Carpeta; Igual (Get-ClasificacionMusica -Ruta $m).Estado 'Rechazada' 'no existe'
        [void](New-Item -ItemType Directory $m); Set-Content -LiteralPath (Join-Path $m 'a.mp3') 'x'
        $antes = Hash-Carpeta $m
        Igual (Get-ClasificacionMusica -Ruta $m).Estado 'Existente'
        Igual (Hash-Carpeta $m) $antes 'cambió la carpeta de música'
        Igual (Get-ClasificacionMusica -Ruta '\\wsl$\Debian\home').Estado 'Rechazada'
        Igual (Get-ClasificacionMusica -Ruta 'C:\').Estado 'Rechazada'
    }

    Write-Host '.env: comillas y lectura (O''Brien, Música, $, #, espacios)'
    Prueba 'comillas exactas' {
        Igual (ConvertTo-EnvValor 'C:\Users\x\Música') "'C:/Users/x/Música'"
        Igual (ConvertTo-EnvValor 'C:/a b/c#d') "'C:/a b/c#d'"
        Igual (ConvertTo-EnvValor 'C:/a/$HOME') "'C:/a/`$HOME'"
        Igual (ConvertTo-EnvValor "C:/O'Brien/m") '"C:/O''Brien/m"'
        Igual (ConvertTo-EnvValor "C:/O'Brien/`$x `"q`"") '"C:/O''Brien/$$x \"q\""'
    }
    Prueba 'ida y vuelta de nombres difíciles' {
        foreach ($v in @('C:/Users/Música/MD-Time', "C:/Users/O'Brien/Música", 'C:/Users/a $b/#c', "C:/O'Brien/`$x #y `"z`"", 'C:/Users/ñandú  doble', 'C:/Users/a=b/c', "C:/it's/`$`$/x")) {
            Igual (ConvertFrom-EnvValor (ConvertTo-EnvValor $v)) $v $v
        }
    }
    Prueba 'valores a mano: sin comillas, con comillas, comentario al final' {
        Igual (ConvertFrom-EnvValor ' C:/x ') 'C:/x'
        Igual (ConvertFrom-EnvValor 'C:/x # nota') 'C:/x'
        Igual (ConvertFrom-EnvValor 'C:/x#no') 'C:/x#no'
        Igual (ConvertFrom-EnvValor '"C:/a b"') 'C:/a b'
    }
    Prueba 'valor con salto de línea se rechaza' {
        $r = $false; try { [void](ConvertTo-EnvValor "a`nb") } catch { $r = $true }; Cierto $r 'no lo rechazó'
    }

    Write-Host '.env: escribir sin perder nada'
    function Valores([string]$d, [string]$m) { $o = New-Object System.Collections.Specialized.OrderedDictionary; $o['MUSICA_DIR'] = $d; $o['MUSICA_LOCAL'] = $m; return $o }
    Prueba '.env nuevo: sin BOM, UTF-8, primera variable intacta' {
        $d = Nueva-Carpeta ''; $e = Join-Path $d '.env'
        Save-EnvTexto $e (Get-EnvTextoNuevo $e (Valores 'C:/Música/MD-Time' 'C:/Música'))
        $b = [System.IO.File]::ReadAllBytes($e)
        Cierto (-not ($b[0] -eq 0xEF -and $b[1] -eq 0xBB)) 'tiene BOM'
        Igual ([System.Text.Encoding]::UTF8.GetString($b)) "MUSICA_DIR='C:/Música/MD-Time'`nMUSICA_LOCAL='C:/Música'`n"
        Cierto (-not (Test-Path -LiteralPath (Join-Path $d '.env.anterior'))) 'creó .env.anterior sin haber .env'
        Cierto (@(Get-ChildItem -LiteralPath $d -Force -Filter '.env.nuevo-*').Count -eq 0) 'dejó un temporal'
    }
    Prueba 'conserva las demás líneas, el orden, los comentarios y las líneas en blanco; guarda .env.anterior' {
        $d = Nueva-Carpeta ''; $e = Join-Path $d '.env'
        $orig = "# mi config`nUID=1000`n`nMUSICA_DIR=/viejo`nGID=1000`n# MUSICA_LOCAL=comentada`nMUSICA_COOKIES=/x/cookies.txt`n"
        [System.IO.File]::WriteAllText($e, $orig, (New-Object System.Text.UTF8Encoding($false)))
        Save-EnvTexto $e (Get-EnvTextoNuevo $e (Valores 'C:/n' 'C:/m'))
        Igual (Read-EnvTexto $e) "# mi config`nUID=1000`n`nMUSICA_DIR='C:/n'`nGID=1000`n# MUSICA_LOCAL=comentada`nMUSICA_COOKIES=/x/cookies.txt`nMUSICA_LOCAL='C:/m'`n"
        Igual (Read-EnvTexto (Join-Path $d '.env.anterior')) $orig '.env.anterior'
    }
    Prueba 'repetir con los mismos valores da el mismo archivo' {
        $d = Nueva-Carpeta ''; $e = Join-Path $d '.env'
        Save-EnvTexto $e (Get-EnvTextoNuevo $e (Valores 'C:/n' 'C:/m'))
        $uno = Read-EnvTexto $e
        Save-EnvTexto $e (Get-EnvTextoNuevo $e (Valores 'C:/n' 'C:/m'))
        Igual (Read-EnvTexto $e) $uno
    }
    Prueba 'saltos de Windows se conservan; un BOM previo se quita; una variable repetida no manda sobre la nueva' {
        $d = Nueva-Carpeta ''; $e = Join-Path $d '.env'
        [System.IO.File]::WriteAllText($e, "MUSICA_DIR=/a`r`nOTRA=1`r`nMUSICA_DIR=/b`r`n", (New-Object System.Text.UTF8Encoding($true)))
        Save-EnvTexto $e (Get-EnvTextoNuevo $e (Valores 'C:/n' 'C:/m'))
        $b = [System.IO.File]::ReadAllBytes($e)
        Cierto (-not ($b[0] -eq 0xEF)) 'sigue con BOM'
        Igual (Read-EnvTexto $e) "MUSICA_DIR='C:/n'`r`nOTRA=1`r`nMUSICA_LOCAL='C:/m'`r`n"
    }
    Prueba 'lee un .env con BOM y con «export»' {
        $d = Nueva-Carpeta ''; $e = Join-Path $d '.env'
        [System.IO.File]::WriteAllText($e, "export MUSICA_DIR='C:/Música'`nMUSICA_LOCAL=`"C:/O'Brien`"`n", (New-Object System.Text.UTF8Encoding($true)))
        $v = Get-EnvValores $e
        Igual $v['MUSICA_DIR'] 'C:/Música'; Igual $v['MUSICA_LOCAL'] "C:/O'Brien"
    }
    Prueba 'si falla al escribir, el .env original queda igual' {
        $d = Nueva-Carpeta ''; $e = Join-Path $d '.env'
        Set-Content -LiteralPath $e 'MUSICA_DIR=/a' -Encoding ASCII
        $antes = (Get-FileHash -LiteralPath $e).Hash
        # el nombre del temporal choca con una carpeta: WriteAllText falla antes de tocar nada
        $r = $false
        try { Save-EnvTexto ($e + 'x\no-existe\.env') 'x' } catch { $r = $true }
        Cierto $r 'no falló'
        Igual (Get-FileHash -LiteralPath $e).Hash $antes
    }

    Write-Host 'Comprobación de Docker (compose config)'
    $jsonOk = '{"services":{"app":{"volumes":[{"type":"bind","source":"C:\\Users\\x\\Música\\MD-Time","target":"/data"},{"type":"bind","source":"C:\\Users\\x\\Música","target":"/musica"}]}}}'
    Prueba 'coincide aunque Docker use «\» o mayúsculas' {
        Igual (Compare-ComposeFuentes $jsonOk 'c:/users/x/música/MD-Time' 'C:/Users/x/Música/') $null
    }
    Prueba 'Docker escribe «$» como «$$» en su salida: se deshace al comparar' {
        $j = '{"services":{"app":{"volumes":[{"source":"C:\\a $$HOME #1\\O''Brien","target":"/data"},{"source":"C:\\m","target":"/musica"}]}}}'
        Igual (Compare-ComposeFuentes $j 'C:/a $HOME #1/O''Brien' 'C:/m') $null
        Cierto ([bool](Compare-ComposeFuentes $j 'C:/a $$HOME #1/O''Brien' 'C:/m')) 'dio por buena una ruta con «$$»'
    }
    Prueba 'otra ruta, volumen que falta o salida rota -> texto de error' {
        Cierto ([bool](Compare-ComposeFuentes $jsonOk 'C:/otra' 'C:/Users/x/Música')) 'datos distintos'
        Cierto ([bool](Compare-ComposeFuentes '{"services":{"app":{"volumes":[]}}}' 'C:/a' 'C:/b')) 'sin volúmenes'
        Cierto ([bool](Compare-ComposeFuentes 'no es json' 'C:/a' 'C:/b')) 'json roto'
    }

    Write-Host 'Asistente (A10: cancelar no cambia nada)'
    function Nuevo-Ui($Elegir, $Si) {
        $e = [pscustomobject]@{ Elegir = [System.Collections.Queue]@($Elegir); Si = [System.Collections.Queue]@($Si); Preguntas = @(); Avisos = @(); Iniciales = @() }
        $ui = @{
            Elegir = { param($cual, $ini) $e.Iniciales += "${cual}:$ini"; if ($e.Elegir.Count -eq 0) { return $null }; return $e.Elegir.Dequeue() }.GetNewClosure()
            Si     = { param($t) $e.Preguntas += $t; if ($e.Si.Count -eq 0) { return $false }; return [bool]$e.Si.Dequeue() }.GetNewClosure()
            Aviso  = { param($t) $e.Avisos += $t }.GetNewClosure()
        }
        return @{ Ui = $ui; Estado = $e }
    }
    function Nuevo-Entorno($Contenedores = @(), $Trabajos = 0, $Problema = $null) {
        # $Trabajos: un número para todos, o un hashtable Nombre -> número
        $info = [pscustomobject]@{ Compose = 0 }
        return @{
            Contenedores = { if ($null -eq $Contenedores) { $null } else { ,@($Contenedores) } }.GetNewClosure()
            TrabajosEnCurso = { param($c) if ($Trabajos -is [hashtable]) { [int]$Trabajos[$c.Nombre] } else { [int]$Trabajos } }.GetNewClosure()
            ValidarCompose = { param($tmp, $d, $m) $info.Compose++; if (-not (Test-Path -LiteralPath $tmp)) { return 'sin archivo temporal' }; $Problema }.GetNewClosure()
            Info = $info
        }
    }
    function Nuevo-Ct([string]$Nombre, [string]$WorkDir, [bool]$Running = $false, [string]$Proyecto = 'md-time', [string]$Distro = '') {
        return [pscustomobject]@{ Id = ('id' + $Nombre); Nombre = $Nombre; Proyecto = $Proyecto; WorkDir = $WorkDir; Distro = $Distro; Running = $Running; LivePort = 8780; ConfigPort = 8780; ImagenId = ('sha256:img-' + $Nombre); ImagenNombre = ($Proyecto + '-app') }
    }
    function Escenario([string]$EnvTexto = $null) {   # raíz con .env opcional, música con un archivo y carpeta de descargas por crear
        $raiz = Nueva-Carpeta ''
        $musica = Join-Path $raiz 'Musica'; [void](New-Item -ItemType Directory $musica); Set-Content -LiteralPath (Join-Path $musica 'a.mp3') 'x'
        $datos = Join-Path $raiz 'Descargas\MD-Time'
        if ($EnvTexto) { [System.IO.File]::WriteAllText((Join-Path $raiz '.env'), $EnvTexto, (New-Object System.Text.UTF8Encoding($false))) }
        return [pscustomobject]@{ Raiz = $raiz; Musica = $musica; Datos = $datos; Env = (Join-Path $raiz '.env') }
    }
    function Correr($s, $u, $e) {
        return (Invoke-AsistenteCarpetas -Raiz $s.Raiz -Ui $u.Ui -Entorno $e -PropuestaDatos $s.Datos -PropuestaMusica $s.Musica -RaicesNube $Sin)
    }
    function SinRastro($s, [string]$HashEnv, [string]$HashMusica) {
        Igual (Hash-Carpeta $s.Musica) $HashMusica 'la música cambió'
        Cierto (-not (Test-Path -LiteralPath $s.Datos)) 'creó la carpeta de descargas'
        Cierto (-not (Test-Path -LiteralPath (Join-Path $s.Raiz '.env.anterior'))) 'creó .env.anterior'
        if ($HashEnv) { Igual (Get-FileHash -LiteralPath $s.Env).Hash $HashEnv 'cambió .env' } else { Cierto (-not (Test-Path -LiteralPath $s.Env)) 'creó .env' }
    }

    foreach ($conEnv in @($false, $true)) {
        $suf = if ($conEnv) { 'con .env' } else { 'sin .env' }
        $envTxt = if ($conEnv) { "UID=1000`nMUSICA_DIR='C:/viejo'`n" } else { $null }
        Prueba "cancelar al elegir descargas ($suf)" {
            $s = Escenario $envTxt; $h = if ($conEnv) { (Get-FileHash -LiteralPath $s.Env).Hash }; $hm = Hash-Carpeta $s.Musica
            $r = Correr $s (Nuevo-Ui @() @()) (Nuevo-Entorno)
            Igual $r.Resultado 'Cancelado'; SinRastro $s $h $hm
        }
        Prueba "cancelar al elegir música ($suf)" {
            $s = Escenario $envTxt; $h = if ($conEnv) { (Get-FileHash -LiteralPath $s.Env).Hash }; $hm = Hash-Carpeta $s.Musica
            $r = Correr $s (Nuevo-Ui @($s.Datos) @()) (Nuevo-Entorno)
            Igual $r.Resultado 'Cancelado'; SinRastro $s $h $hm
        }
        Prueba "decir «No» en la confirmación final ($suf)" {
            $s = Escenario $envTxt; $h = if ($conEnv) { (Get-FileHash -LiteralPath $s.Env).Hash }; $hm = Hash-Carpeta $s.Musica
            $ui = Nuevo-Ui @($s.Datos, $s.Musica) @($false)
            $r = Correr $s $ui (Nuevo-Entorno)
            Igual $r.Resultado 'Cancelado'; SinRastro $s $h $hm
            Contiene $ui.Estado.Preguntas[-1] 'no mueve, copia ni borra tu música'
        }
        Prueba "cerrar la ventana (sin respuesta) en la confirmación equivale a No ($suf)" {
            $s = Escenario $envTxt; $h = if ($conEnv) { (Get-FileHash -LiteralPath $s.Env).Hash }; $hm = Hash-Carpeta $s.Musica
            $r = Correr $s (Nuevo-Ui @($s.Datos, $s.Musica) @()) (Nuevo-Entorno)
            Igual $r.Resultado 'Cancelado'; SinRastro $s $h $hm
        }
        Prueba "Docker rechaza las rutas: Error y nada cambia ($suf)" {
            $s = Escenario $envTxt; $h = if ($conEnv) { (Get-FileHash -LiteralPath $s.Env).Hash }; $hm = Hash-Carpeta $s.Musica
            $r = Correr $s (Nuevo-Ui @($s.Datos, $s.Musica) @($true)) (Nuevo-Entorno -Problema 'Docker entiende otra ruta para /data;')
            Igual $r.Resultado 'Error'; Contiene $r.Mensaje 'No se cambió nada'; SinRastro $s $h $hm
        }
    }

    Prueba 'guardar con éxito: crea la carpeta de descargas, escribe .env, la música intacta, sin .env.anterior' {
        $s = Escenario; $hm = Hash-Carpeta $s.Musica
        $ui = Nuevo-Ui @($s.Datos, $s.Musica) @($true); $en = Nuevo-Entorno
        $r = Correr $s $ui $en
        Igual $r.Resultado 'Guardado'; Cierto (Test-Path -LiteralPath $s.Datos -PathType Container) 'no creó descargas'
        Cierto (@(Get-ChildItem -LiteralPath $s.Datos -Force).Count -eq 0) 'dejó archivos de prueba en descargas'
        Igual (Hash-Carpeta $s.Musica) $hm 'la música cambió'
        $v = Get-EnvValores $s.Env
        Igual $v['MUSICA_DIR'] $s.Datos.Replace('\', '/'); Igual $v['MUSICA_LOCAL'] $s.Musica.Replace('\', '/')
        Cierto (-not (Test-Path -LiteralPath (Join-Path $s.Raiz '.env.anterior'))) 'creó .env.anterior sin .env previo'
        Igual $en.Info.Compose 1 'veces que se comprobó con Docker'
    }
    Prueba 'actualizar un .env con otras líneas: se conservan y queda .env.anterior' {
        $orig = "UID=1000`nMUSICA_COOKIES=/x`nMUSICA_DIR='C:/viejo'`n"
        $s = Escenario $orig
        $r = Correr $s (Nuevo-Ui @($s.Datos, $s.Musica) @($true)) (Nuevo-Entorno)
        Igual $r.Resultado 'Guardado'
        $v = Get-EnvValores $s.Env
        Igual $v['UID'] '1000'; Igual $v['MUSICA_COOKIES'] '/x'
        Igual (Read-EnvTexto (Join-Path $s.Raiz '.env.anterior')) $orig
    }
    Prueba 'repetir sin cambios -> SinCambios, sin tocar .env' {
        $s = Escenario
        [void](Correr $s (Nuevo-Ui @($s.Datos, $s.Musica) @($true)) (Nuevo-Entorno))
        $h = (Get-FileHash -LiteralPath $s.Env).Hash
        $ui = Nuevo-Ui @($s.Datos, $s.Musica) @($true)
        $r = Correr $s $ui (Nuevo-Entorno)
        Igual $r.Resultado 'SinCambios'; Igual (Get-FileHash -LiteralPath $s.Env).Hash $h
        Cierto (-not (Test-Path -LiteralPath (Join-Path $s.Raiz '.env.anterior'))) 'creó .env.anterior'
        Igual $ui.Estado.Preguntas.Count 0 'preguntó algo'
    }
    Prueba 'cambiar una biblioteca existente: avisa que no se borra, «No» por defecto' {
        $viejo = Nueva-Carpeta 'Vieja'; [void](New-Item -ItemType Directory $viejo); Set-Content -LiteralPath (Join-Path $viejo 'musica.db') 'x'
        $s = Escenario ("MUSICA_DIR='" + $viejo.Replace('\', '/') + "'`n")
        $h = (Get-FileHash -LiteralPath $s.Env).Hash; $hv = Hash-Carpeta $viejo
        $ui = Nuevo-Ui @($s.Datos, $s.Musica) @()   # sin respuestas: el valor por defecto es No
        $r = Correr $s $ui (Nuevo-Entorno)
        Igual $r.Resultado 'Cancelado'
        Contiene $ui.Estado.Preguntas[-1] "Tu biblioteca actual ($viejo) no se borra, pero dejarás de verla hasta que vuelvas a elegirla."
        Igual (Get-FileHash -LiteralPath $s.Env).Hash $h; Igual (Hash-Carpeta $viejo) $hv 'cambió la biblioteca vieja'
        Cierto (-not (Test-Path -LiteralPath $s.Datos)) 'creó la carpeta nueva'
    }
    Prueba 'sin .env pero con data\musica.db: propone esa biblioteca y avisa si se cambia' {
        $s = Escenario; $dd = Join-Path $s.Raiz 'data'; [void](New-Item -ItemType Directory $dd); Set-Content -LiteralPath (Join-Path $dd 'musica.db') 'x'
        $ui = Nuevo-Ui @($s.Datos, $s.Musica) @()
        $r = Correr $s $ui (Nuevo-Entorno)
        Contiene $ui.Estado.Iniciales[0] "datos:$dd"
        Contiene $ui.Estado.Preguntas[-1] "Tu biblioteca actual ($dd) no se borra"
        Igual $r.Resultado 'Cancelado'
        $ui2 = Nuevo-Ui @($dd, $s.Musica) @($true)
        $r2 = Correr $s $ui2 (Nuevo-Entorno)
        Igual $r2.Resultado 'Guardado'; Igual (Get-EnvValores $s.Env)['MUSICA_DIR'] $dd.Replace('\', '/')
        Cierto (Test-Path -LiteralPath (Join-Path $dd 'musica.db')) 'perdió la biblioteca'
    }
    Prueba 'carpeta con otras cosas: pregunta por la subcarpeta; «No» vuelve a pedir y cancelar no cambia nada' {
        $s = Escenario; $otra = Nueva-Carpeta 'Fotos'; [void](New-Item -ItemType Directory $otra); Set-Content -LiteralPath (Join-Path $otra 'f.jpg') 'x'
        $ho = Hash-Carpeta $otra
        $ui = Nuevo-Ui @($otra) @($false)
        $r = Correr $s $ui (Nuevo-Entorno)
        Igual $r.Resultado 'Cancelado'; Contiene $ui.Estado.Preguntas[0] (Join-Path $otra 'MD-Time')
        Igual (Hash-Carpeta $otra) $ho 'cambió la carpeta con otras cosas'
        $ui = Nuevo-Ui @($otra, $s.Musica) @($true, $true)   # sí a la subcarpeta, sí a guardar
        $r = Correr $s $ui (Nuevo-Entorno)
        Igual $r.Resultado 'Guardado'; Igual $r.Datos (Join-Path $otra 'MD-Time')
        Cierto (Test-Path -LiteralPath (Join-Path $otra 'MD-Time') -PathType Container) 'no creó la subcarpeta'
        Igual (@(Get-ChildItem -LiteralPath $otra -Force | Where-Object { $_.Name -ne 'MD-Time' }).Count) 1 'tocó los archivos de la carpeta'
    }
    Prueba 'carpeta con musica.db: avisa y la usa tal como está (sin tocarla)' {
        $s = Escenario; $b = Nueva-Carpeta 'Bib'; [void](New-Item -ItemType Directory $b); Set-Content -LiteralPath (Join-Path $b 'musica.db') 'x'
        $hb = Hash-Carpeta $b
        $ui = Nuevo-Ui @($b, $s.Musica) @($true)
        $r = Correr $s $ui (Nuevo-Entorno)
        Igual $r.Resultado 'Guardado'; Contiene $ui.Estado.Avisos[0] 'Aquí ya hay una biblioteca de MD-Time. Se usará tal como está.'
        Igual (Hash-Carpeta $b) $hb 'cambió la biblioteca'
    }
    Prueba 'elegir como descargas la de música: avisa, rechaza y vuelve a pedir' {
        $s = Escenario; $v = Nueva-Carpeta 'Vacia'; [void](New-Item -ItemType Directory $v)
        $ui = Nuevo-Ui @($v, $v) @($true)   # la misma carpeta (vacía) como descargas y como música
        $r = Correr $s $ui (Nuevo-Entorno)
        Igual $r.Resultado 'Cancelado'; Cierto ($ui.Estado.Avisos.Count -ge 1) 'no avisó del cruce'
        Contiene $ui.Estado.Avisos[0] 'carpeta de tu música'
        $ui = Nuevo-Ui @($s.Datos, $s.Datos) @()   # la música no existe todavía
        $r = Correr $s $ui (Nuevo-Entorno)
        Igual $r.Resultado 'Cancelado'; Cierto ($ui.Estado.Avisos.Count -ge 1) 'no avisó de que la música no existe'
        Cierto (-not (Test-Path -LiteralPath (Join-Path $s.Raiz '.env'))) 'escribió .env'
    }
    Prueba 'descargas que contienen a la música: rechazadas' {
        $s = Escenario
        $ui = Nuevo-Ui @($s.Raiz, $s.Datos, $s.Musica) @($true)
        $r = Correr $s $ui (Nuevo-Entorno)
        Igual $r.Resultado 'Cancelado' ; Cierto ($ui.Estado.Avisos.Count -ge 1) 'no avisó'
    }
    Prueba 'carpeta en OneDrive: «No» por defecto vuelve a pedir' {
        $s = Escenario
        $od = 'C:\Users\TU-USUARIO\OneDrive\MD-Time'
        $ui = Nuevo-Ui @($od) @()
        $r = Correr $s $ui (Nuevo-Entorno)
        Igual $r.Resultado 'Cancelado'; Contiene $ui.Estado.Preguntas[0] 'OneDrive'
    }
    Prueba 'ya hay un MD-Time de otra carpeta (WSL o C:\): enseña ambas y pregunta; «No» no cambia nada' {
        foreach ($c in @(
            (Nuevo-Ct 'md-time-app-1' '/home/yo/MD-Time' $false 'md-time' 'Debian'),
            (Nuevo-Ct 'md-time-app-1' 'C:\Otra\MD-Time' $false))) {
            $s = Escenario; $hm = Hash-Carpeta $s.Musica
            $ui = Nuevo-Ui @($s.Datos, $s.Musica) @($false)
            $r = Correr $s $ui (Nuevo-Entorno -Contenedores @($c))
            Igual $r.Resultado 'Cancelado'; Igual $ui.Estado.Elegir.Count 2 'llegó a preguntar carpetas'
            Contiene $ui.Estado.Preguntas[0] $c.WorkDir; Contiene $ui.Estado.Preguntas[0] $s.Raiz
            SinRastro $s $null $hm
        }
    }
    Prueba 'MD-Time ya instalado desde esta misma carpeta y proyecto: no pregunta por reemplazarlo' {
        $s = Escenario
        $c = Nuevo-Ct 'md-time-app-1' $s.Raiz.ToUpper().Replace('\', '/')
        $ui = Nuevo-Ui @($s.Datos, $s.Musica) @($true)
        $r = Correr $s $ui (Nuevo-Entorno -Contenedores @($c))
        Igual $r.Resultado 'Guardado'; Igual $ui.Estado.Preguntas.Count 1 'preguntas'; Igual @($r.Antiguos).Count 0 'antiguos'
    }
    Prueba 'con descargas en curso no sigue ni cambia nada' {
        $s = Escenario; $hm = Hash-Carpeta $s.Musica
        $c = Nuevo-Ct 'md-time-app-1' $s.Raiz $true
        $ui = Nuevo-Ui @($s.Datos, $s.Musica) @($true, $true)
        $r = Correr $s $ui (Nuevo-Entorno -Contenedores @($c) -Trabajos 2)
        Igual $r.Resultado 'Cancelado'; Contiene $ui.Estado.Avisos[0] '2 descargas o conversiones en curso'
        Igual $ui.Estado.Elegir.Count 2 'llegó a preguntar carpetas'; SinRastro $s $null $hm
    }
    Prueba 'sin poder mirar los trabajos: pregunta, «No» por defecto' {
        $s = Escenario; $hm = Hash-Carpeta $s.Musica
        $c = Nuevo-Ct 'md-time-app-1' $s.Raiz $true
        $r = Correr $s (Nuevo-Ui @($s.Datos, $s.Musica) @()) (Nuevo-Entorno -Contenedores @($c) -Trabajos -1)
        Igual $r.Resultado 'Cancelado'; SinRastro $s $null $hm
    }
    Prueba 'nombres difíciles de punta a punta (O''Brien, Música, $, #, espacios)' {
        $raiz = Nueva-Carpeta ''
        $musica = Join-Path $raiz "Música O'Brien `$x #y"; [void](New-Item -ItemType Directory $musica)
        $datos = Join-Path $raiz "Descargas ñ `$HOME #1\MD-Time"
        $s = [pscustomobject]@{ Raiz = $raiz; Musica = $musica; Datos = $datos; Env = (Join-Path $raiz '.env') }
        $r = Correr $s (Nuevo-Ui @($datos, $musica) @($true)) (Nuevo-Entorno)
        Igual $r.Resultado 'Guardado'
        $v = Get-EnvValores $s.Env
        Igual $v['MUSICA_DIR'] $datos.Replace('\', '/'); Igual $v['MUSICA_LOCAL'] $musica.Replace('\', '/')
    }

    Write-Host 'Guardado atómico (M-1): si falla un paso, .env, .env.anterior y las carpetas quedan como estaban'
    function B64([string]$p) { if (Test-Path -LiteralPath $p -PathType Leaf) { [Convert]::ToBase64String([System.IO.File]::ReadAllBytes($p)) } else { 'AUSENTE' } }
    function Abrir-Bloqueado([string]$p, [System.IO.FileShare]$Compartir) {   # abierto de verdad, como lo tendría otro programa
        return [System.IO.File]::Open($p, [System.IO.FileMode]::Open, [System.IO.FileAccess]::Read, $Compartir)
    }
    function Escribir([string]$p, [string]$t) { [System.IO.File]::WriteAllText($p, $t, (New-Object System.Text.UTF8Encoding($false))) }
    function Sin-Temporales([string]$Dir) { Cierto (@(Get-ChildItem -LiteralPath $Dir -Force -Filter '.env.nuevo-*').Count -eq 0) 'dejó un temporal .env.nuevo-*' }
    function Estado-Env([string]$Dir) { return "$(B64 (Join-Path $Dir '.env'))|$(B64 (Join-Path $Dir '.env.anterior'))" }
    function Con-Hook([string]$Paso, [scriptblock]$Cuerpo) {
        $script:GuardadoHook = { param($p) if ($p -eq $Paso) { throw "fallo simulado en $p" } }.GetNewClosure()
        try { & $Cuerpo } finally { $script:GuardadoHook = $null }
    }
    function Preparar-Env([bool]$ConEnv = $true, [bool]$ConAnterior = $true) {
        $d = Nueva-Carpeta ''
        if ($ConEnv) { Escribir (Join-Path $d '.env') "MUSICA_DIR='C:/viejo'`nOTRA=1`n" }
        if ($ConAnterior) { Escribir (Join-Path $d '.env.anterior') "de una vez anterior`n" }
        return $d
    }
    $textoNuevo = "MUSICA_DIR='C:/nuevo'`nOTRA=1`n"

    Prueba 'archivo abierto sin compartir (FileShare.None): falla, nada cambia, sin temporales' {
        $d = Preparar-Env; $antes = Estado-Env $d; $h = $null
        $e = Join-Path $d '.env'
        $h = Abrir-Bloqueado $e ([System.IO.FileShare]::None)
        try { $r = $false; try { Save-EnvTexto $e $textoNuevo } catch { $r = $true }; Cierto $r 'no falló' } finally { $h.Dispose() }
        Igual (Estado-Env $d) $antes 'estado'; Sin-Temporales $d
    }
    Prueba '.env abierto para leer (FileShare.Read): el reemplazo falla y todo queda igual' {
        $d = Preparar-Env; $antes = Estado-Env $d
        $e = Join-Path $d '.env'
        $h = Abrir-Bloqueado $e ([System.IO.FileShare]::Read)
        try { $r = $false; try { Save-EnvTexto $e $textoNuevo } catch { $r = $true }; Cierto $r 'no falló' } finally { $h.Dispose() }
        Igual (Estado-Env $d) $antes 'estado'; Sin-Temporales $d
    }
    Prueba '.env.anterior abierto para leer: el reemplazo falla, .env y .env.anterior quedan igual' {
        $d = Preparar-Env; $antes = Estado-Env $d
        $h = Abrir-Bloqueado (Join-Path $d '.env.anterior') ([System.IO.FileShare]::Read)
        try { $r = $false; try { Save-EnvTexto (Join-Path $d '.env') $textoNuevo } catch { $r = $true }; Cierto $r 'no falló' } finally { $h.Dispose() }
        Igual (Estado-Env $d) $antes 'estado'; Sin-Temporales $d
    }
    foreach ($paso in @('escribir-temporal', 'leer-actual', 'reemplazar', 'despues-de-reemplazar')) {
        foreach ($variante in @('con .env y .env.anterior', 'con .env sin .env.anterior', 'sin .env')) {
            Prueba "fallo en el paso «$paso» ($variante): todo queda como estaba" {
                $d = Preparar-Env ($variante -ne 'sin .env') ($variante -eq 'con .env y .env.anterior'); $antes = Estado-Env $d
                $fallo = Con-Hook $paso { try { Save-EnvTexto (Join-Path $d '.env') $textoNuevo; $false } catch { $true } }
                Cierto $fallo 'no falló'
                Igual (Estado-Env $d) $antes 'estado'; Sin-Temporales $d
            }
        }
    }
    Prueba 'sin fallos: .env.anterior es el .env de antes y .env es el nuevo (File.Replace)' {
        $d = Preparar-Env; $e = Join-Path $d '.env'; $orig = B64 $e
        Save-EnvTexto $e $textoNuevo
        Igual (B64 (Join-Path $d '.env.anterior')) $orig '.env.anterior'; Igual (Read-EnvTexto $e) $textoNuevo '.env'; Sin-Temporales $d
    }

    # Asistente completo: la carpeta de descargas que creó este intento se quita si no se pudo guardar.
    function Correr-Guardando($s, [string]$Paso = $null) {
        $ui = Nuevo-Ui @($s.Datos, $s.Musica) @($true)
        if ($Paso) { return (Con-Hook $Paso { Correr $s $ui (Nuevo-Entorno) }) }
        return (Correr $s $ui (Nuevo-Entorno))
    }
    foreach ($paso in @('crear-carpeta', 'prueba-escritura', 'guardar-env', 'escribir-temporal', 'leer-actual', 'reemplazar', 'despues-de-reemplazar')) {
        Prueba "asistente: fallo en «$paso» -> Error, sin carpeta nueva ni padres, .env y .env.anterior iguales, y dice la verdad" {
            $s = Escenario "MUSICA_DIR='C:/viejo'`nOTRA=1`n"
            Escribir (Join-Path $s.Raiz '.env.anterior') "de antes`n"
            $hm = Hash-Carpeta $s.Musica; $antes = Estado-Env $s.Raiz
            $r = Correr-Guardando $s $paso
            Igual $r.Resultado 'Error'; Contiene $r.Mensaje 'No se cambió nada'
            Cierto (-not (Test-Path -LiteralPath $s.Datos)) 'quedó la carpeta de descargas'
            Cierto (-not (Test-Path -LiteralPath (Split-Path -Parent $s.Datos))) 'quedó el padre que creó este intento'
            Igual (Estado-Env $s.Raiz) $antes 'estado'; Sin-Temporales $s.Raiz; Igual (Hash-Carpeta $s.Musica) $hm 'música'
        }
    }
    Prueba 'asistente: un .env.anterior abierto de verdad -> Error, nada cambia, no deja la carpeta' {
        $s = Escenario "MUSICA_DIR='C:/viejo'`n"
        Escribir (Join-Path $s.Raiz '.env.anterior') "de antes`n"; $antes = Estado-Env $s.Raiz
        $h = Abrir-Bloqueado (Join-Path $s.Raiz '.env.anterior') ([System.IO.FileShare]::Read)
        try { $r = Correr-Guardando $s } finally { $h.Dispose() }
        Igual $r.Resultado 'Error'; Contiene $r.Mensaje 'No se cambió nada'
        Cierto (-not (Test-Path -LiteralPath $s.Datos)) 'quedó la carpeta de descargas'; Igual (Estado-Env $s.Raiz) $antes 'estado'; Sin-Temporales $s.Raiz
    }
    Prueba 'asistente: solo quita lo que creó: los padres que ya existían y sus archivos se quedan' {
        $s = Escenario
        $padre = Join-Path $s.Raiz 'Descargas'; [void](New-Item -ItemType Directory $padre); Set-Content -LiteralPath (Join-Path $padre 'mio.txt') 'x'
        $s.Datos = Join-Path $padre 'a\b\MD-Time'
        $r = Correr-Guardando $s 'guardar-env'
        Igual $r.Resultado 'Error'; Contiene $r.Mensaje 'No se cambió nada'
        Cierto (Test-Path -LiteralPath (Join-Path $padre 'mio.txt')) 'borró un archivo del usuario'
        Cierto (-not (Test-Path -LiteralPath (Join-Path $padre 'a'))) 'quedó una carpeta que creó este intento'
    }
    Prueba 'asistente: una carpeta de descargas que ya existía (vacía) no se borra' {
        $s = Escenario; [void](New-Item -ItemType Directory $s.Datos -Force)
        $r = Correr-Guardando $s 'guardar-env'
        Igual $r.Resultado 'Error'; Cierto (Test-Path -LiteralPath $s.Datos -PathType Container) 'borró la carpeta que ya existía'
    }
    Prueba 'asistente: si la carpeta creada ya tiene un archivo no la borra y NO dice «No se cambió nada»' {
        $s = Escenario
        $datos = $s.Datos
        $script:GuardadoHook = { param($p) if ($p -eq 'guardar-env') { Set-Content -LiteralPath (Join-Path $datos 'aparecio.txt') 'x'; throw 'fallo simulado' } }.GetNewClosure()
        try { $r = Correr-Guardando $s } finally { $script:GuardadoHook = $null }
        Igual $r.Resultado 'Error'
        Cierto (Test-Path -LiteralPath (Join-Path $datos 'aparecio.txt')) 'borró un archivo que no era suyo'
        Cierto (-not $r.Mensaje.Contains('No se cambió nada')) 'dijo «No se cambió nada» y no es verdad'
        Contiene $r.Mensaje $datos
    }
    Prueba 'asistente: si no puede deshacer el .env lo dice (nunca «No se cambió nada»)' {
        $s = Escenario "MUSICA_DIR='C:/viejo'`n"
        $envPath = $s.Env; $abierto = [pscustomobject]@{ F = $null }
        # Tras reemplazar, otro programa abre el .env sin dejar escribir: el deshacer falla.
        $script:GuardadoHook = { param($p) if ($p -eq 'despues-de-reemplazar') { $abierto.F = [System.IO.File]::Open($envPath, 'Open', 'Read', 'Read'); throw 'fallo simulado' } }.GetNewClosure()
        try { $r = Correr-Guardando $s } finally { $script:GuardadoHook = $null; if ($abierto.F) { $abierto.F.Dispose() } }
        Igual $r.Resultado 'Error'
        Cierto (-not $r.Mensaje.Contains('No se cambió nada')) 'dijo «No se cambió nada» y no es verdad'
        Contiene $r.Mensaje '.env'
    }

    Write-Host 'Contenedores de MD-Time (M-2): cualquier nombre, en marcha o parados, sin confundir otros proyectos'
    function Ct-Json([string]$Nombre, [string]$Proyecto, [string]$WorkDir, [bool]$Running, [string]$Servicio = 'app', [bool]$Propio = $true, [int]$Puerto = 8780) {
        $env = @('PATH=/usr/bin'); $exp = @{}
        if ($Propio) { $env += 'MUSICA_DIR=/data'; $env += 'MUSICA_HOST=0.0.0.0'; $exp['8765/tcp'] = @{} }
        $ports = @{}; if ($Running) { $ports['8765/tcp'] = @(@{ HostIp = '127.0.0.1'; HostPort = "$Puerto" }) }
        return @{
            Id = ('id' + $Nombre); Name = ('/' + $Nombre)
            State = @{ Running = $Running }
            Config = @{ Env = $env; ExposedPorts = $exp; Labels = @{ 'com.docker.compose.service' = $Servicio; 'com.docker.compose.project' = $Proyecto; 'com.docker.compose.project.working_dir' = $WorkDir; 'desktop.docker.io/wsl-distro' = 'Debian' } }
            NetworkSettings = @{ Ports = $ports }
            HostConfig = @{ PortBindings = @{ '8765/tcp' = @(@{ HostIp = '127.0.0.1'; HostPort = "$Puerto" }) } }
        }
    }
    # Docker falso: «ps» devuelve los ids de los que tienen service=app; «inspect» sus datos. Guarda cada orden.
    function Docker-Falso([object[]]$Cts, [bool]$FalloPs = $false, [string]$JsonInspect = $null) {
        $reg = New-Object System.Collections.Generic.List[string]
        $f = {
            param($a, $t)
            $reg.Add(($a -join ' '))
            switch ($a[0]) {
                'ps' {
                    if ($FalloPs) { return [pscustomobject]@{ Code = 1; Out = ''; Err = 'daemon' } }
                    $ids = @($Cts | Where-Object { $_.Config.Labels['com.docker.compose.service'] -eq 'app' } | ForEach-Object { $_.Id })
                    return [pscustomobject]@{ Code = 0; Out = ($ids -join "`n"); Err = '' }
                }
                'inspect' {
                    if ($JsonInspect) { return [pscustomobject]@{ Code = 0; Out = $JsonInspect; Err = '' } }
                    $ids = @($a | Select-Object -Skip 1)
                    $sel = @($Cts | Where-Object { $ids -contains $_.Id })
                    return [pscustomobject]@{ Code = 0; Out = (ConvertTo-Json -InputObject $sel -Depth 10); Err = '' }
                }
                default { return [pscustomobject]@{ Code = 0; Out = ''; Err = '' } }
            }
        }.GetNewClosure()
        return [pscustomobject]@{ Docker = $f; Registro = $reg }
    }
    Prueba 'detecta md-time-main-app-1 (proyecto con otro nombre), en marcha y parado' {
        $f = Docker-Falso @((Ct-Json 'md-time-main-app-1' 'md-time-main' 'C:\Users\x\MD-Time-main' $true), (Ct-Json 'md-time-app-1' 'md-time' 'C:\otra' $false))
        $l = Get-ContenedoresMDTime $f.Docker
        Igual @($l).Count 2 'cuántos'
        $m = $l | Where-Object { $_.Nombre -eq 'md-time-main-app-1' }
        Igual $m.Proyecto 'md-time-main'; Igual $m.WorkDir 'C:\Users\x\MD-Time-main'; Cierto $m.Running 'Running'; Igual $m.LivePort 8780; Igual $m.Distro 'Debian'
        Cierto (-not ($l | Where-Object { $_.Nombre -eq 'md-time-app-1' }).Running) 'el parado figura en marcha'
        Cierto (@($f.Registro | Where-Object { $_ -like 'ps -a*label=com.docker.compose.service=app*' }).Count -eq 1) 'no buscó por etiqueta de Compose con «ps -a»'
    }
    Prueba 'nihon-time-app-1 (otro proyecto con un servicio «app») no se confunde con MD-Time' {
        $f = Docker-Falso @((Ct-Json 'nihon-time-app-1' 'nihon-time' 'C:\Users\x\nihon-time' $true 'app' $false 8000), (Ct-Json 'md-time-main-app-1' 'md-time-main' 'C:\a' $true))
        $l = Get-ContenedoresMDTime $f.Docker
        Igual @($l).Count 1 'cuántos'; Igual @($l)[0].Nombre 'md-time-main-app-1'
        Cierto (@($f.Registro | Where-Object { $_ -match '^(stop|start|rm|kill|restart|volume)' }).Count -eq 0) 'tocó algo'
    }
    Prueba 'un servicio con otro nombre que «app» o sin las señales propias no cuenta' {
        $f = Docker-Falso @((Ct-Json 'md-time-web-1' 'md-time' 'C:\a' $true 'web'), (Ct-Json 'otro-app-1' 'otro' 'C:\b' $false 'app' $false))
        $l = Get-ContenedoresMDTime $f.Docker; Cierto ($null -ne $l) 'dio $null'; Igual @($l).Count 0
    }
    Prueba 'sin contenedores -> lista vacía; si Docker falla o devuelve algo roto -> $null (no se pudo mirar)' {
        $l = Get-ContenedoresMDTime (Docker-Falso @()).Docker; Cierto ($null -ne $l) 'dio $null'; Igual @($l).Count 0
        Cierto ($null -eq (Get-ContenedoresMDTime (Docker-Falso @() $true).Docker)) 'ps fallido'
        Cierto ($null -eq (Get-ContenedoresMDTime (Docker-Falso @((Ct-Json 'a-app-1' 'a' 'C:\a' $true)) $false 'esto no es json').Docker)) 'json roto'
    }
    Prueba 'asistente: contenedor con otro nombre, parado: lo enseña, pregunta y «No» no cambia nada' {
        $s = Escenario; $hm = Hash-Carpeta $s.Musica
        $c = Nuevo-Ct 'md-time-main-app-1' 'C:\Users\x\MD-Time-main' $false 'md-time-main'
        $ui = Nuevo-Ui @($s.Datos, $s.Musica) @($false)
        $r = Correr $s $ui (Nuevo-Entorno -Contenedores @($c))
        Igual $r.Resultado 'Cancelado'; Igual $ui.Estado.Elegir.Count 2 'llegó a preguntar carpetas'
        Contiene $ui.Estado.Preguntas[0] 'md-time-main-app-1'; Contiene $ui.Estado.Preguntas[0] 'C:\Users\x\MD-Time-main'; Contiene $ui.Estado.Preguntas[0] 'detendrá'
        SinRastro $s $null $hm
    }
    Prueba 'asistente: el contenedor de esta carpeta pero con otro proyecto también se pregunta (el nuevo usaría la misma biblioteca)' {
        $s = Escenario
        $c = Nuevo-Ct 'md-time-main-app-1' $s.Raiz $true 'md-time-main'
        $ui = Nuevo-Ui @($s.Datos, $s.Musica) @($false)
        $r = Correr $s $ui (Nuevo-Entorno -Contenedores @($c))
        Igual $r.Resultado 'Cancelado'; Contiene $ui.Estado.Preguntas[0] 'md-time-main-app-1'
    }
    Prueba 'asistente: varios contenedores: los enseña todos en una pregunta; «Sí» -> Guardado y los devuelve como Antiguos' {
        $s = Escenario
        $a = Nuevo-Ct 'md-time-main-app-1' 'C:\a' $true 'md-time-main'; $b = Nuevo-Ct 'viejo-app-1' 'C:\b' $false 'viejo'
        $ui = Nuevo-Ui @($s.Datos, $s.Musica) @($true, $true)
        $r = Correr $s $ui (Nuevo-Entorno -Contenedores @($a, $b))
        Igual $r.Resultado 'Guardado'; Igual $ui.Estado.Preguntas.Count 2 'preguntas'
        Contiene $ui.Estado.Preguntas[0] 'md-time-main-app-1'; Contiene $ui.Estado.Preguntas[0] 'viejo-app-1'
        Igual (@($r.Antiguos | ForEach-Object { $_.Nombre }) -join ',') 'md-time-main-app-1,viejo-app-1'
    }
    Prueba 'asistente: trabajos en curso en CUALQUIERA de los contenedores en marcha -> no sigue' {
        $s = Escenario; $hm = Hash-Carpeta $s.Musica
        $a = Nuevo-Ct 'md-time-app-1' $s.Raiz $true; $b = Nuevo-Ct 'md-time-main-app-1' 'C:\b' $true 'md-time-main'
        $ui = Nuevo-Ui @($s.Datos, $s.Musica) @($true, $true)
        $r = Correr $s $ui (Nuevo-Entorno -Contenedores @($a, $b) -Trabajos @{ 'md-time-app-1' = 0; 'md-time-main-app-1' = 3 })
        Igual $r.Resultado 'Cancelado'; Contiene $ui.Estado.Avisos[0] '3 descargas o conversiones en curso'; Contiene $ui.Estado.Avisos[0] 'md-time-main-app-1'
        Igual $ui.Estado.Elegir.Count 2 'llegó a preguntar carpetas'; SinRastro $s $null $hm
    }
    Prueba 'asistente: no se pudo mirar los contenedores ($null): pregunta con «No» por defecto' {
        $s = Escenario; $hm = Hash-Carpeta $s.Musica
        $ui = Nuevo-Ui @($s.Datos, $s.Musica) @()
        $r = Correr $s $ui (Nuevo-Entorno -Contenedores $null)
        Igual $r.Resultado 'Cancelado'; Contiene $ui.Estado.Preguntas[0] 'No pude comprobar'; SinRastro $s $null $hm
    }

    Write-Host 'Reemplazo (M-2): detener el antiguo justo antes del nuevo, sin borrar nada, y volver a encenderlo si el nuevo no arranca'
    function Ordenes([object]$f) { return @($f.Registro) }
    Prueba 'detiene solo los que están en marcha, luego arranca, y no borra nada' {
        $a = Nuevo-Ct 'md-time-main-app-1' 'C:\a' $true; $b = Nuevo-Ct 'viejo-app-1' 'C:\b' $false
        $f = Docker-Falso @(); $orden = New-Object System.Collections.Generic.List[string]
        $arr = { $orden.Add('ARRANCAR'); 0 }.GetNewClosure()
        $dock = { param($x, $t) $orden.Add(($x -join ' ')); & $f.Docker $x $t }.GetNewClosure()
        $r = Invoke-ReemplazoAntiguos $dock @($a, $b) $arr
        Cierto $r.Ok $r.Mensaje; Igual ($orden -join '|') 'stop idmd-time-main-app-1|ARRANCAR'
    }
    Prueba 'si el nuevo no arranca, vuelve a encender el antiguo y lo dice' {
        $a = Nuevo-Ct 'md-time-main-app-1' 'C:\a' $true; $b = Nuevo-Ct 'otro-app-1' 'C:\b' $true 'otro'
        $f = Docker-Falso @(); $orden = New-Object System.Collections.Generic.List[string]
        $arr = { $orden.Add('ARRANCAR'); 1 }.GetNewClosure()
        $dock = { param($x, $t) $orden.Add(($x -join ' ')); & $f.Docker $x $t }.GetNewClosure()
        $r = Invoke-ReemplazoAntiguos $dock @($a, $b) $arr
        Cierto (-not $r.Ok) 'dio Ok'; Igual ($orden -join '|') 'stop idmd-time-main-app-1|stop idotro-app-1|ARRANCAR|start idmd-time-main-app-1|start idotro-app-1'
        Contiene $r.Mensaje 'Volví a encender'; Cierto (-not $r.Mensaje.Contains('No pude volver')) 'dijo que falló'
        Igual @($r.NoReactivados).Count 0
    }
    Prueba 'si no se puede detener el segundo: no arranca el nuevo y reenciende el primero' {
        $a = Nuevo-Ct 'a-app-1' 'C:\a' $true 'a'; $b = Nuevo-Ct 'b-app-1' 'C:\b' $true 'b'
        $orden = New-Object System.Collections.Generic.List[string]; $arr = { $orden.Add('ARRANCAR'); 0 }.GetNewClosure()
        $dock = { param($x, $t) $orden.Add(($x -join ' ')); if ($x[0] -eq 'stop' -and $x[1] -eq 'idb-app-1') { return [pscustomobject]@{ Code = 1; Out = ''; Err = 'no se pudo' } }; [pscustomobject]@{ Code = 0; Out = ''; Err = '' } }.GetNewClosure()
        $r = Invoke-ReemplazoAntiguos $dock @($a, $b) $arr
        Cierto (-not $r.Ok) 'dio Ok'; Igual ($orden -join '|') 'stop ida-app-1|stop idb-app-1|start ida-app-1'; Contiene $r.Mensaje 'b-app-1'
    }
    Prueba 'si no puede volver a encender el antiguo, lo dice con su nombre' {
        $a = Nuevo-Ct 'md-time-main-app-1' 'C:\a' $true
        $arr = { 1 }
        $dock = { param($x, $t) if ($x[0] -eq 'start') { return [pscustomobject]@{ Code = 1; Out = ''; Err = 'ya no existe' } }; [pscustomobject]@{ Code = 0; Out = ''; Err = '' } }
        $r = Invoke-ReemplazoAntiguos $dock @($a) $arr
        Cierto (-not $r.Ok) 'dio Ok'; Igual (@($r.NoReactivados) -join ',') 'md-time-main-app-1'; Contiene $r.Mensaje 'No pude volver a encender'; Contiene $r.Mensaje 'md-time-main-app-1'
    }
    Prueba 'sin antiguos: solo arranca' {
        $orden = New-Object System.Collections.Generic.List[string]
        $r = Invoke-ReemplazoAntiguos { param($x, $t) $orden.Add('docker'); [pscustomobject]@{ Code = 0; Out = ''; Err = '' } }.GetNewClosure() @() { $orden.Add('ARRANCAR'); 0 }.GetNewClosure()
        Cierto $r.Ok $r.Mensaje; Igual ($orden -join '|') 'ARRANCAR'
    }

    Write-Host 'Mismo proyecto de Compose desde otra carpeta (MAJOR-2): se sustituye, se guarda su imagen y se puede volver'
    # Docker falso con estado: contenedores que existen o no, imágenes con etiqueta, y cada orden queda en el registro.
    function Docker-Estado([object[]]$Cts) {
        $st = [pscustomobject]@{ Cts = @{}; Imgs = @{}; Log = (New-Object System.Collections.Generic.List[string]); FalloTag = ''; FalloStart = $false; InspectCaido = $false }
        foreach ($c in $Cts) { $st.Cts[$c.Id] = [pscustomobject]@{ Existe = $true; Corre = [bool]$c.Running }; $st.Imgs["$($c.ImagenNombre):latest"] = $c.ImagenId }
        $norm = { param($n) if ($n -notmatch ':' ) { "${n}:latest" } else { $n } }
        $st | Add-Member -NotePropertyName Run -NotePropertyValue ({
            param($a, $t)
            $st.Log.Add(($a -join ' '))
            $ok = [pscustomobject]@{ Code = 0; Out = ''; Err = '' }
            $no = { param($e) [pscustomobject]@{ Code = 1; Out = ''; Err = $e } }
            switch ($a[0]) {
                'stop'    { $c = $st.Cts[$a[1]]; if (-not $c -or -not $c.Existe) { return (& $no "Error response from daemon: No such container: $($a[1])") }; $c.Corre = $false; return $ok }
                'start'   {
                    $c = $st.Cts[$a[1]]
                    if (-not $c -or -not $c.Existe) { return (& $no "Error response from daemon: No such container: $($a[1])") }
                    if ($st.FalloStart) { return (& $no 'Bind for 127.0.0.1:8780 failed: port is already allocated') }
                    $c.Corre = $true; return $ok
                }
                'inspect' {
                    if ($st.InspectCaido) { return (& $no 'error during connect: Cannot connect to the Docker daemon') }
                    $c = $st.Cts[$a[-1]]; if ($c -and $c.Existe) { return [pscustomobject]@{ Code = 0; Out = '[{}]'; Err = '' } }
                    return (& $no "Error: No such object: $($a[-1])")
                }
                'tag' {
                    if ($st.FalloTag -and ("$($a[2])" -like $st.FalloTag)) { return (& $no 'tag falló (simulado)') }
                    $src = "$($a[1])"; $id = if ($src.StartsWith('sha256:')) { $src } else { $st.Imgs[(& $norm $src)] }
                    if (-not $id) { return (& $no "Error response from daemon: No such image: $src") }
                    $st.Imgs[(& $norm "$($a[2])")] = $id; return $ok
                }
                default { return $ok }
            }
        }.GetNewClosure())
        return $st
    }
    # «Arrancar» falso: modo ok (Compose recrea el contenedor del mismo proyecto), falla-pronto (no toca nada), falla-tras-recrear (borra el antiguo y falla).
    function Arrancador($st, [string]$Modo, [string[]]$Recreados = @()) {
        return { 
            if ($Modo -ne 'falla-pronto') { foreach ($id in $Recreados) { $st.Cts[$id].Existe = $false } }
            $st.Log.Add("UP $Modo")
            if ($Modo -eq 'ok') { return 0 }; return 1
        }.GetNewClosure()
    }
    function Sin-Borrados($st) { Cierto (@($st.Log | Where-Object { $_ -match '^(rm|rmi|down|volume|system|image rm|container rm|kill|prune)' }).Count -eq 0) "borró algo: $($st.Log -join ' | ')" }
    function Dock($st) { return { param($a, $t) & $st.Run $a $t }.GetNewClosure() }
    $wsl = Nuevo-Ct 'md-time-app-1' '/home/ana/projects/MD-Time' $true 'md-time' 'Debian'
    $win = Nuevo-Ct 'md-time-app-1' 'D:\Otra\MD-Time' $true 'md-time'
    $otro = Nuevo-Ct 'md-time-main-app-1' 'C:\Users\x\MD-Time-main' $true 'md-time-main'

    Prueba 'la pregunta distingue al sustituido (mismo proyecto) del que solo se detiene, con su ruta y cómo volver' {
        $t = Get-PreguntaReemplazo @($wsl, $otro) 'C:\MD-Time' 'md-time'
        Contiene $t 'sustituido'; Contiene $t 'no se borran'; Contiene $t '/home/ana/projects/MD-Time'; Contiene $t 'wsl -d Debian'
        Contiene $t 'md-time-main-app-1'; Contiene $t 'detendrá'; Contiene $t 'C:\MD-Time'
        Cierto (-not $t.Contains('Debian) se vuelve a encender')) 'promete reencender'
        $t2 = Get-PreguntaReemplazo @($win) 'C:\MD-Time' 'md-time'
        Contiene $t2 'sustituido'; Contiene $t2 'D:\Otra\MD-Time'; Contiene $t2 'Instalar.cmd'
        $t3 = Get-PreguntaReemplazo @($otro) 'C:\MD-Time' 'md-time'
        Cierto (-not $t3.Contains('sustituido')) 'dijo sustituido de otro proyecto'; Contiene $t3 'se vuelve a encender'
    }
    Prueba 'asistente: mismo proyecto desde WSL: avisa «sustituido», «No» por defecto no cambia nada' {
        $s = Escenario; $hm = Hash-Carpeta $s.Musica
        $ui = Nuevo-Ui @($s.Datos, $s.Musica) @($false)
        $r = Correr $s $ui (Nuevo-Entorno -Contenedores @($wsl))
        Igual $r.Resultado 'Cancelado'; Contiene $ui.Estado.Preguntas[0] 'sustituido'; Contiene $ui.Estado.Preguntas[0] '/home/ana/projects/MD-Time'
        SinRastro $s $null $hm
    }
    Prueba 'Save-ImagenAnterior: etiqueta la imagen del anterior como md-time-app:anterior y no toca nada más' {
        $st = Docker-Estado @($wsl)
        $r = Save-ImagenAnterior (Dock $st) @($wsl) 'md-time'
        Cierto $r.Ok $r.Mensaje; Cierto $r.Guardada 'no la guardó'; Igual $r.Etiqueta 'md-time-app:anterior'
        Igual $st.Imgs['md-time-app:anterior'] $wsl.ImagenId; Igual $st.Log.Count 1 'órdenes'; Igual $st.Log[0] "tag $($wsl.ImagenId) md-time-app:anterior"; Sin-Borrados $st
    }
    Prueba 'Save-ImagenAnterior: otro proyecto o ninguno: no hace nada' {
        $st = Docker-Estado @($otro)
        $r = Save-ImagenAnterior (Dock $st) @($otro) 'md-time'
        Cierto $r.Ok 'Ok'; Cierto (-not $r.Guardada) 'guardó'; Igual $st.Log.Count 0 'órdenes'
        $r = Save-ImagenAnterior (Dock $st) @() 'md-time'; Cierto $r.Ok 'Ok'; Igual $st.Log.Count 0 'órdenes'
    }
    Prueba 'Save-ImagenAnterior: si no se puede etiquetar (o no se sabe la imagen) dice que no está a salvo' {
        $st = Docker-Estado @($wsl); $st.FalloTag = '*:anterior'
        $r = Save-ImagenAnterior (Dock $st) @($wsl) 'md-time'
        Cierto (-not $r.Ok) 'dio Ok'; Cierto (-not $r.Guardada) 'dijo guardada'; Contiene $r.Mensaje 'No pude guardar'; Contiene $r.Mensaje 'md-time-app-1'
        $sin = Nuevo-Ct 'md-time-app-1' 'C:\x' $true; $sin.ImagenId = ''
        $r = Save-ImagenAnterior (Dock (Docker-Estado @($sin))) @($sin) 'md-time'
        Cierto (-not $r.Ok) 'sin imagen dio Ok'; Contiene $r.Mensaje 'No sé qué imagen'
    }
    Prueba 'recreación y el nuevo arranca: Ok, sustituido (sin «docker start»), la imagen anterior queda guardada' {
        $st = Docker-Estado @($wsl); $g = Save-ImagenAnterior (Dock $st) @($wsl) 'md-time'
        $r = Invoke-ReemplazoAntiguos (Dock $st) @($wsl) (Arrancador $st 'ok' @($wsl.Id)) 'md-time' $g
        Cierto $r.Ok $r.Mensaje; Igual (@($r.Sustituidos) -join ',') 'md-time-app-1'; Cierto (-not ($st.Log -match '^start')) 'hizo start'
        Igual $st.Imgs['md-time-app:anterior'] $wsl.ImagenId; Sin-Borrados $st
    }
    Prueba 'up falla y el antiguo sigue existiendo: lo reenciende y lo dice' {
        $st = Docker-Estado @($wsl); $g = Save-ImagenAnterior (Dock $st) @($wsl) 'md-time'
        $r = Invoke-ReemplazoAntiguos (Dock $st) @($wsl) (Arrancador $st 'falla-pronto') 'md-time' $g
        Cierto (-not $r.Ok) 'dio Ok'; Contiene $r.Mensaje 'Volví a encender'; Cierto $st.Cts[$wsl.Id].Corre 'no quedó en marcha'
        Igual @($r.Desaparecidos).Count 0; Igual @($r.NoReactivados).Count 0; Sin-Borrados $st
    }
    Prueba 'up falla DESPUÉS de recrear (el antiguo ya no existe): no dice que quedó como estaba; restaura la imagen y da los pasos de WSL' {
        $st = Docker-Estado @($wsl); $g = Save-ImagenAnterior (Dock $st) @($wsl) 'md-time'
        $st.Imgs['md-time-app:latest'] = 'sha256:NUEVA'   # la construcción reutilizó el nombre
        $r = Invoke-ReemplazoAntiguos (Dock $st) @($wsl) (Arrancador $st 'falla-tras-recrear' @($wsl.Id)) 'md-time' $g
        Cierto (-not $r.Ok) 'dio Ok'; Igual (@($r.Desaparecidos) -join ',') 'md-time-app-1'
        Contiene $r.Mensaje 'ya no existe'; Contiene $r.Mensaje 'no se borraron'
        Cierto (-not $r.Mensaje.Contains('Volví a encender')) 'dijo que lo reenceió'; Cierto (-not $r.Mensaje.Contains('como estaba')) 'dijo «como estaba»'
        Igual $st.Imgs['md-time-app:latest'] $wsl.ImagenId 'imagen sin restaurar'
        Contiene $r.Mensaje 'wsl -d Debian'; Contiene $r.Mensaje "cd '/home/ana/projects/MD-Time'"; Contiene $r.Mensaje 'docker compose up -d'
        Sin-Borrados $st
    }
    Prueba 'up falla tras recrear, anterior en una carpeta de Windows: pasos para Windows' {
        $st = Docker-Estado @($win); $g = Save-ImagenAnterior (Dock $st) @($win) 'md-time'
        $r = Invoke-ReemplazoAntiguos (Dock $st) @($win) (Arrancador $st 'falla-tras-recrear' @($win.Id)) 'md-time' $g
        Contiene $r.Mensaje 'D:\Otra\MD-Time'; Contiene $r.Mensaje 'Instalar.cmd'; Cierto (-not $r.Mensaje.Contains('wsl -d')) 'pasos de WSL para una carpeta de Windows'
    }
    Prueba 'up falla tras recrear y la imagen no se puede restaurar: lo dice y da el «docker tag» exacto' {
        $st = Docker-Estado @($wsl); $g = Save-ImagenAnterior (Dock $st) @($wsl) 'md-time'
        $st.FalloTag = 'md-time-app'
        $r = Invoke-ReemplazoAntiguos (Dock $st) @($wsl) (Arrancador $st 'falla-tras-recrear' @($wsl.Id)) 'md-time' $g
        Contiene $r.Mensaje 'No pude volver a poner su imagen'; Contiene $r.Mensaje 'docker tag md-time-app:anterior md-time-app'; Contiene $r.Mensaje 'docker compose up -d --build'
        Sin-Borrados $st
    }
    Prueba 'up falla tras recrear y no había imagen guardada: dice que no tenía copia y da el «--build»' {
        $st = Docker-Estado @($wsl)
        $r = Invoke-ReemplazoAntiguos (Dock $st) @($wsl) (Arrancador $st 'falla-tras-recrear' @($wsl.Id)) 'md-time' $null
        Contiene $r.Mensaje 'ya no existe'; Contiene $r.Mensaje 'no tengo una copia de su imagen'; Contiene $r.Mensaje 'docker compose up -d --build'
        Cierto (-not ($st.Log -match '^tag')) 'etiquetó sin tener imagen'
    }
    Prueba 'el antiguo existe pero no arranca (p. ej. puerto ocupado): NoReactivados, sin tocar la imagen ni decir que no existe' {
        $st = Docker-Estado @($wsl); $g = Save-ImagenAnterior (Dock $st) @($wsl) 'md-time'
        $st.FalloStart = $true; $antes = $st.Imgs['md-time-app:latest']
        $r = Invoke-ReemplazoAntiguos (Dock $st) @($wsl) (Arrancador $st 'falla-pronto') 'md-time' $g
        Igual (@($r.NoReactivados) -join ',') 'md-time-app-1'; Igual @($r.Desaparecidos).Count 0
        Contiene $r.Mensaje 'No pude volver a encender'; Contiene $r.Mensaje 'Docker Desktop'; Cierto (-not $r.Mensaje.Contains('ya no existe')) 'dijo que no existe'
        Igual $st.Imgs['md-time-app:latest'] $antes 'tocó la imagen'
    }
    Prueba 'no se sabe si existe (Docker no responde): lo dice, no afirma nada y da los pasos' {
        $st = Docker-Estado @($wsl); $g = Save-ImagenAnterior (Dock $st) @($wsl) 'md-time'
        $st.FalloStart = $true; $st.InspectCaido = $true
        $r = Invoke-ReemplazoAntiguos (Dock $st) @($wsl) (Arrancador $st 'falla-pronto') 'md-time' $g
        Contiene $r.Mensaje 'No pude comprobar si'; Contiene $r.Mensaje 'md-time-app-1'; Contiene $r.Mensaje 'wsl -d Debian'
        Cierto (-not $r.Mensaje.Contains('Volví a encender')) 'dijo que lo reenceió'; Cierto (-not $r.Mensaje.Contains('ya no existe')) 'afirmó que no existe'
    }
    Prueba 'el mismo proyecto estaba PARADO: no se detiene ni se enciende, pero si Compose lo recrea y el nuevo falla se detecta' {
        $p = Nuevo-Ct 'md-time-app-1' '/home/x/MD-Time' $false 'md-time' 'Debian'
        $st = Docker-Estado @($p); $g = Save-ImagenAnterior (Dock $st) @($p) 'md-time'
        $r = Invoke-ReemplazoAntiguos (Dock $st) @($p) (Arrancador $st 'falla-tras-recrear' @($p.Id)) 'md-time' $g
        Cierto (-not ($st.Log -match '^(stop|start)')) 'paró o encendió uno que estaba parado'
        Igual (@($r.Desaparecidos) -join ',') 'md-time-app-1'; Contiene $r.Mensaje 'ya no existe'
        $st2 = Docker-Estado @($p)
        $r2 = Invoke-ReemplazoAntiguos (Dock $st2) @($p) (Arrancador $st2 'falla-pronto') 'md-time' $null
        Igual @($r2.Desaparecidos).Count 0; Cierto (-not $r2.Mensaje.Contains('ya no existe')) 'dijo que no existe'; Cierto (-not ($st2.Log -match '^start')) 'encendió uno que estaba parado'
    }
    Prueba 'un sustituido y otro proyecto a la vez: el otro se reenciende y el sustituido se explica' {
        $st = Docker-Estado @($wsl, $otro); $g = Save-ImagenAnterior (Dock $st) @($wsl, $otro) 'md-time'
        $r = Invoke-ReemplazoAntiguos (Dock $st) @($wsl, $otro) (Arrancador $st 'falla-tras-recrear' @($wsl.Id)) 'md-time' $g
        Contiene $r.Mensaje 'Volví a encender el anterior: md-time-main-app-1'; Contiene $r.Mensaje 'md-time-app-1 ya no existe'; Cierto $st.Cts[$otro.Id].Corre 'el otro no volvió a encenderse'
        Sin-Borrados $st
    }
    Prueba 'no puede detener el sustituido: no arranca el nuevo y no pierde nada' {
        $st = Docker-Estado @($wsl); $g = Save-ImagenAnterior (Dock $st) @($wsl) 'md-time'
        $st.Cts[$wsl.Id].Existe = $false   # se fue antes de detenerlo
        $r = Invoke-ReemplazoAntiguos (Dock $st) @($wsl) (Arrancador $st 'ok') 'md-time' $g
        Cierto (-not $r.Ok) 'dio Ok'; Cierto (-not ($st.Log -match '^UP')) 'arrancó'; Contiene $r.Mensaje 'No pude detener'
    }

    Write-Host 'Instalar.ps1 línea a línea: lo que se pudo mover a funciones'
    Prueba 'Select-Aceptados: solo los que el usuario aceptó, ni nulos ni $null' {
        $a = Nuevo-Ct 'a' 'C:\a'; $b = Nuevo-Ct 'b' 'C:\b'
        Igual (@(Select-Aceptados @($a, $b) @($a)) | ForEach-Object { $_.Nombre }) 'a'
        Igual @(Select-Aceptados $null @($a)).Count 0; Igual @(Select-Aceptados @($a, $b) @()).Count 0
    }
    Prueba 'Get-PuertoInstalacion: reutiliza el del contenedor del proyecto, el del antiguo en marcha, o el primero libre de 8780 a 8789' {
        $libre = { param($n) $true }; $ocupado = { param($n) $false }
        $p = Nuevo-Ct 'md-time-app-1' 'C:\a' $true; $p.LivePort = 8783
        Igual (Get-PuertoInstalacion @($p) @() 'md-time' $libre) 8783
        $q = Nuevo-Ct 'md-time-app-1' 'C:\a' $false; $q.LivePort = $null; $q.ConfigPort = 8785
        Igual (Get-PuertoInstalacion @($q) @() 'md-time' $libre) 8785 'parado y libre'
        Igual (Get-PuertoInstalacion @($q) @() 'md-time' { param($n) $n -eq 8782 }) 8782 'parado y ocupado: barrido'
        $o = Nuevo-Ct 'md-time-main-app-1' 'C:\b' $true 'md-time-main'; $o.LivePort = 8788
        Igual (Get-PuertoInstalacion @($o) @($o) 'md-time' $ocupado) 8788 'antiguo en marcha de otro proyecto'
        Igual (Get-PuertoInstalacion @() @() 'md-time' $libre) 8780; Igual (Get-PuertoInstalacion $null @() 'md-time' $libre) 8780
        Cierto ($null -eq (Get-PuertoInstalacion @() @() 'md-time' $ocupado)) 'dio puerto con todo ocupado'
    }
    Prueba 'Invoke-DockerVisible: devuelve solo el código de salida (aunque el programa escriba en stdout y stderr) y no falla con $ErrorActionPreference=Stop' {
        $r = Invoke-DockerVisible 'cmd.exe' @('/c', 'echo hola& echo problema 1>&2& exit 3')
        Igual @($r).Count 1 'valores devueltos'; Igual $r 3
        Igual (Invoke-DockerVisible 'cmd.exe' @('/c', 'echo ok& exit 0')) 0
    }
    Prueba 'Invoke-ReemplazoAntiguos: el código de salida es el último valor aunque el arranque escriba otras cosas' {
        $st = Docker-Estado @(); $arr = { 'texto de docker'; 'más texto'; 1 }
        $r = Invoke-ReemplazoAntiguos (Dock $st) @() $arr 'md-time' $null
        Cierto (-not $r.Ok) 'dio Ok'; Contiene $r.Mensaje 'código 1'
        $r = Invoke-ReemplazoAntiguos (Dock $st) @() { 'texto'; 0 } 'md-time' $null; Cierto $r.Ok $r.Mensaje
    }
    Prueba 'ningún .ps1 de windows\ asigna a nivel de script una variable que difiera solo en mayúsculas de otra «$script:» (PowerShell no distingue: $docker pisaba a $script:Docker)' {
        foreach ($arch in @('Instalar.ps1', 'MD-Time.ps1', 'Instalar-iconos.ps1', 'Detener-MD-Time.ps1', 'Carpetas.ps1')) {
            $a = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $PSScriptRoot $arch), [ref]$null, [ref]$null)
            $asig = $a.FindAll({ param($n) $n -is [System.Management.Automation.Language.AssignmentStatementAst] -and $n.Left -is [System.Management.Automation.Language.VariableExpressionAst] }, $true)
            $deScript = @{}; $locales = @{}
            foreach ($x in $asig) {
                $vp = $x.Left.VariablePath; $nombre = ($vp.UserPath -replace '^script:', '').ToLowerInvariant()
                $p = $x.Parent; $dentro = $false
                while ($p) { if ($p -is [System.Management.Automation.Language.FunctionDefinitionAst] -or $p -is [System.Management.Automation.Language.ScriptBlockExpressionAst]) { $dentro = $true; break }; $p = $p.Parent }
                if ($vp.IsScript) { $deScript[$nombre] = $true } elseif ($vp.IsUnqualified -and -not $dentro) { $locales[$nombre] = $x.Left.VariablePath.UserPath }
            }
            foreach ($n in $deScript.Keys) { if ($locales.ContainsKey($n)) { throw "$arch asigna `$$($locales[$n]) y `$script:${n}: son la MISMA variable" } }
        }
    }

    Write-Host 'MD-Time.ps1: recrear desde C:\ (A11)'
    $fuente = Join-Path $PSScriptRoot 'MD-Time.ps1'
    $ast = [System.Management.Automation.Language.Parser]::ParseFile($fuente, [ref]$null, [ref]$null)
    foreach ($nombre in @('Test-WinPath', 'Test-WinDentro', 'Resolve-WinRecreate')) {
        $f = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $nombre }, $true)
        if (-not $f) { throw "No encuentro $nombre en MD-Time.ps1" }
        Invoke-Expression $f.Extent.Text
    }
    function Ci($wd, $files, $project = 'md-time') { [pscustomobject]@{ WorkDir = $wd; Files = $files; Project = $project; Distro = '' } }
    Prueba 'carpeta con acentos, espacios y comilla simple: docker.exe, -p, --project-directory, -f y MUSICA_PUERTO' {
        $raiz = Nueva-Carpeta "MD-Time ñ O'Brien"; [void](New-Item -ItemType Directory $raiz)
        $yaml = Join-Path $raiz 'compose.yaml'; Set-Content -LiteralPath $yaml 'x'
        $r = Resolve-WinRecreate (Ci $raiz.Replace('\', '/') $yaml.Replace('\', '/')) 8783 'C:\Docker\docker.exe'
        Cierto $r.Ok $r.Msg
        Igual $r.Exe 'C:\Docker\docker.exe'; Igual $r.Env['MUSICA_PUERTO'] '8783'
        Igual $r.Args "compose -p md-time --project-directory `"$raiz`" -f `"$yaml`" up -d --no-build --pull never --force-recreate"
    }
    Prueba 'sin archivos de compose en las etiquetas: usa la carpeta' {
        $raiz = Nueva-Carpeta 'p'; [void](New-Item -ItemType Directory $raiz)
        $r = Resolve-WinRecreate (Ci ($raiz + '\') '') 8780 'docker.exe'
        Cierto $r.Ok $r.Msg; Cierto (-not $r.Args.Contains(' -f ')) 'puso -f'
    }
    Prueba 'rechaza: carpeta que no existe, raíz, «..», red, archivo de compose fuera o ausente, proyecto raro, sin docker' {
        $raiz = Nueva-Carpeta 'p'; [void](New-Item -ItemType Directory $raiz)
        $fuera = Nueva-Carpeta 'q'; [void](New-Item -ItemType Directory $fuera); Set-Content -LiteralPath (Join-Path $fuera 'compose.yaml') 'x'
        $casos = @(
            @{ N = 'no existe'; C = (Ci ($raiz + 'x') '') },
            @{ N = 'raíz'; C = (Ci 'C:\' '') },
            @{ N = '..'; C = (Ci ($raiz + '\..\p') '') },
            @{ N = 'red'; C = (Ci '\\servidor\x\MD-Time' '') },
            @{ N = 'vacía'; C = (Ci '' '') },
            @{ N = 'compose fuera'; C = (Ci $raiz (Join-Path $fuera 'compose.yaml')) },
            @{ N = 'compose ausente'; C = (Ci $raiz (Join-Path $raiz 'no.yaml')) },
            @{ N = 'compose con comilla'; C = (Ci $raiz ($raiz + '\a"b.yaml')) },
            @{ N = 'proyecto raro'; C = (Ci $raiz '' 'Md Time') }
        )
        foreach ($k in $casos) { Cierto (-not (Resolve-WinRecreate $k.C 8780 'docker.exe').Ok) "aceptó: $($k.N)" }
        Cierto (-not (Resolve-WinRecreate (Ci $raiz '') 8780 '').Ok) 'aceptó sin docker.exe'
    }

    Write-Host 'start.ps1: lectura de .env como UTF-8 y con comillas'
    Prueba 'lee Música, O''Brien, $, # y espacios tal como los escribió el instalador' {
        $astS = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $PSScriptRoot '..\start.ps1'), [ref]$null, [ref]$null)
        $bloque = $astS.Find({ param($n) $n -is [System.Management.Automation.Language.IfStatementAst] -and $n.Extent.Text.StartsWith('if (Test-Path -LiteralPath $EnvFile)') }, $true)
        if (-not $bloque) { throw 'No encuentro el bloque que lee .env en start.ps1' }
        $d = Nueva-Carpeta ''; $EnvFile = Join-Path $d '.env'
        $uno = 'C:/Users/Música/O''Brien $x #y'; $dos = 'C:/Música ñ/a b'
        $o = New-Object System.Collections.Specialized.OrderedDictionary; $o['MDTIME_PRUEBA_UNO'] = $uno; $o['MDTIME_PRUEBA_DOS'] = $dos
        [System.IO.File]::WriteAllText($EnvFile, (Get-EnvTextoNuevo $EnvFile $o), (New-Object System.Text.UTF8Encoding($true)))   # con BOM, por si acaso
        try {
            Invoke-Expression $bloque.Extent.Text
            Igual $env:MDTIME_PRUEBA_UNO $uno 'comilla doble'; Igual $env:MDTIME_PRUEBA_DOS $dos 'comilla simple'
        } finally {
            Remove-Item Env:MDTIME_PRUEBA_UNO -ErrorAction SilentlyContinue; Remove-Item Env:MDTIME_PRUEBA_DOS -ErrorAction SilentlyContinue
        }
    }
    # La misma tabla que usa scripts/probar-configurar.sh con start.sh: mismas entradas, mismos resultados y mismos avisos.
    $tabla = ConvertFrom-Json -InputObject ([System.IO.File]::ReadAllText((Join-Path $PSScriptRoot '..\scripts\env-casos.json'), [System.Text.Encoding]::UTF8))
    $bloqueEnv = ([System.Management.Automation.Language.Parser]::ParseFile((Join-Path $PSScriptRoot '..\start.ps1'), [ref]$null, [ref]$null)).Find(
        { param($n) $n -is [System.Management.Automation.Language.IfStatementAst] -and $n.Extent.Text.StartsWith('if (Test-Path -LiteralPath $EnvFile)') }, $true)
    foreach ($caso in $tabla.casos) {
        Prueba "tabla común: $($caso.nombre)" {
            $d = Nueva-Carpeta ''; $EnvFile = Join-Path $d '.env'
            [System.IO.File]::WriteAllBytes($EnvFile, (New-Object System.Text.UTF8Encoding($false)).GetBytes([string]$caso.env))
            $nombres = @(@($caso.esperado.PSObject.Properties | ForEach-Object { $_.Name }) + @($caso.ausentes) | Where-Object { $_ })
            foreach ($n in $nombres) { [Environment]::SetEnvironmentVariable($n, $null, 'Process') }
            try {
                $salida = @(& { Invoke-Expression $bloqueEnv.Extent.Text } 3>&1)
                $avisos = @($salida | Where-Object { $_ -is [System.Management.Automation.WarningRecord] })
                $lineas = @($avisos | ForEach-Object { if ($_.Message -match 'línea (\d+)') { [int]$Matches[1] } } | Sort-Object)
                Igual ($lineas -join ',') (@($caso.avisos) -join ',') 'líneas avisadas'
                Cierto (-not (($avisos | ForEach-Object { $_.Message }) -join ' ').Contains('SECRETO')) 'mostró el contenido de una línea'
                foreach ($p in $caso.esperado.PSObject.Properties) { Igual ([Environment]::GetEnvironmentVariable($p.Name, 'Process')) $p.Value "variable $($p.Name)" }
                foreach ($n in @($caso.ausentes)) { if ($n) { Cierto (-not [Environment]::GetEnvironmentVariable($n, 'Process')) "definió $n" } }
            } finally {
                foreach ($n in $nombres) { [Environment]::SetEnvironmentVariable($n, $null, 'Process') }
            }
        }
    }
    Write-Host 'Invoke-Native: salida y argumentos con acentos'
    Add-Type -AssemblyName System.Windows.Forms
    $ut = Join-Path $Base 'utf8.txt'
    [System.IO.File]::WriteAllText($ut, "instalación ó 日本`r`n", (New-Object System.Text.UTF8Encoding($false)))
    $carpetaAc = Join-Path $Base 'MD-Time ñ ó'; [void](New-Item -ItemType Directory -Path $carpetaAc)
    [System.IO.File]::WriteAllText((Join-Path $carpetaAc 'compose 日本.yaml'), 'argumento llegó ó', (New-Object System.Text.UTF8Encoding($false)))
    $oem = [System.Globalization.CultureInfo]::CurrentCulture.TextInfo.OEMCodePage
    $cwdAntes = [System.IO.Directory]::GetCurrentDirectory()   # los hijos heredan este directorio; si es UNC de WSL, cmd.exe escribe un aviso en la salida
    [System.IO.Directory]::SetCurrentDirectory($Base)
    foreach ($arch in @('MD-Time.ps1', 'Detener-MD-Time.ps1')) {
        $fn = 'Invoke-Native_' + ($arch -replace '\W', '_')
        $f = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $PSScriptRoot $arch), [ref]$null, [ref]$null).Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Invoke-Native' }, $true)
        if (-not $f) { throw "No encuentro Invoke-Native en $arch" }
        Invoke-Expression ($f.Extent.Text -replace '^function Invoke-Native\b', "function $fn")
        $script:Cancelled = $false
        Prueba "$arch : la salida con acentos y CJK llega intacta, aunque la consola esté en OEM (página $oem)" {
            $antes = [System.Console]::OutputEncoding
            try {
                [System.Console]::OutputEncoding = [System.Text.Encoding]::GetEncoding($oem)
                $r = & $fn 'cmd.exe' "/c type `"$ut`"" 20
            } finally { [System.Console]::OutputEncoding = $antes }
            Igual $r.Out 'instalación ó 日本' 'salida'
        }
        Prueba "$arch : una ruta con acentos llega al programa como argumento" {
            $r = & $fn 'cmd.exe' "/c if exist `"$carpetaAc\compose 日本.yaml`" echo SI" 20
            Igual $r.Out 'SI' 'argumento'
        }
    }
    [System.IO.Directory]::SetCurrentDirectory($cwdAntes)
    Prueba 'todo .ps1 de windows\ que redirige la salida fija StandardOutputEncoding y StandardErrorEncoding en UTF-8' {
        foreach ($arch in @((Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.ps1').Name)) {
            $a = [System.Management.Automation.Language.Parser]::ParseFile((Join-Path $PSScriptRoot $arch), [ref]$null, [ref]$null)
            $miembros = @{}
            foreach ($x in $a.FindAll({ param($n) $n -is [System.Management.Automation.Language.AssignmentStatementAst] -and $n.Left -is [System.Management.Automation.Language.MemberExpressionAst] }, $true)) {
                $miembros[$x.Left.Member.Value] = $x.Right.Extent.Text
            }
            if ($miembros.ContainsKey('RedirectStandardOutput') -or $miembros.ContainsKey('RedirectStandardError')) {
                foreach ($m in @('StandardOutputEncoding', 'StandardErrorEncoding')) {
                    Cierto ($miembros.ContainsKey($m)) "$arch redirige la salida y no fija $m"
                    Cierto ($miembros[$m] -match 'UTF8') "$arch fija $m a «$($miembros[$m])», no UTF-8"
                }
            }
        }
    }
}
finally {
    # Solo se borra lo creado aquí, dentro de la carpeta temporal propia.
    if ($Base -and $Base.StartsWith([System.IO.Path]::GetTempPath(), [System.StringComparison]::OrdinalIgnoreCase) -and $Base -like '*mdtime-pruebas-*') {
        Remove-Item -LiteralPath $Base -Recurse -Force -ErrorAction SilentlyContinue
    }
}

Write-Host ''
if ($script:Fallos.Count -gt 0) {
    Write-Host "FALLARON $($script:Fallos.Count) de $($script:Total):"
    $script:Fallos | ForEach-Object { Write-Host "  - $_" }
    exit 1
}
Write-Host "Todas las pruebas pasaron ($($script:Total))."
exit 0
