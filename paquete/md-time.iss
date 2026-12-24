; Instalador de MD-Time: por usuario, sin administrador. Inno Setup 6.
;   ISCC /DVersion=1.0.3 paquete\md-time.iss     (antes: PyInstaller, ver docs/windows-exe.md)
; Nunca toca la música ni la biblioteca.

#ifndef Version
  #define Version "1.0.3"
#endif

[Setup]
AppId={{6F1C2A7E-4B3D-4E8A-9C21-7D5B0A3E91F4}
AppName=MD-Time
AppVersion={#Version}
AppVerName=MD-Time {#Version}
AppPublisher=MD-Time
DefaultDirName={localappdata}\Programs\MD-Time
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\dist\instalador
OutputBaseFilename=MD-Time-Instalador-{#Version}
SetupIconFile=..\frontend\public\favicon.ico
UninstallDisplayIcon={app}\MD-Time.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=no

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "escritorio"; Description: "Crear un acceso en el escritorio"; Flags: unchecked

[InstallDelete]
; Al actualizar no deben quedar módulos de la versión anterior (solo carpetas propias del programa).
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\herramientas"

[Files]
Source: "..\dist\app\MD-Time\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; El nombre se decide en [Code] para no pisar el «MD-Time» de la versión con Docker. Se borran también allí,
; y solo si siguen siendo nuestros (uninsneveruninstall).
Name: "{userprograms}\{code:NombreMenu}"; Filename: "{app}\MD-Time.exe"; Check: HayMenu; Flags: uninsneveruninstall
Name: "{userdesktop}\{code:NombreEscritorio}"; Filename: "{app}\MD-Time.exe"; Tasks: escritorio; Check: HayEscritorio; Flags: uninsneveruninstall

[Run]
Filename: "{app}\MD-Time.exe"; Description: "Abrir MD-Time"; Flags: nowait postinstall skipifsilent

[Code]
const
  Nombre = 'MD-Time';
  Alterno = 'MD-Time (app)';

var
  Menu, Escritorio: String;
  Decidido: Boolean;

// True solo si el acceso apunta a nuestro MD-Time.exe. Si no se puede leer, se trata como ajeno.
function EsNuestro(Ruta: String): Boolean;
var
  Shell, Acceso: Variant;
  Destino: String;
begin
  Result := False;
  try
    Shell := CreateOleObject('WScript.Shell');
    Acceso := Shell.CreateShortcut(Ruta);
    Destino := Acceso.TargetPath;
    Result := CompareText(Destino, ExpandConstant('{app}\MD-Time.exe')) = 0;
  except
  end;
end;

function Libre(Carpeta, Acceso: String): Boolean;
var
  Ruta: String;
begin
  Ruta := Carpeta + '\' + Acceso + '.lnk';
  Result := not FileExists(Ruta) or EsNuestro(Ruta);
end;

// El de la instalación anterior si sigue libre; si no, «MD-Time» o «MD-Time (app)». '' = los dos son ajenos.
function Elegir(Carpeta, Anterior: String): String;
begin
  if ((Anterior = Nombre) or (Anterior = Alterno)) and Libre(Carpeta, Anterior) then
    Result := Anterior
  else if Libre(Carpeta, Nombre) then
    Result := Nombre
  else if Libre(Carpeta, Alterno) then
    Result := Alterno
  else
    Result := '';
end;

// Una sola vez por instalación, antes de copiar.
procedure DecidirNombres();
begin
  if Decidido then
    exit;
  Menu := Elegir(ExpandConstant('{userprograms}'), GetPreviousData('AccesoMenu', ''));
  Escritorio := Elegir(ExpandConstant('{userdesktop}'), GetPreviousData('AccesoEscritorio', ''));
  Decidido := True;
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  DecidirNombres();
  SetPreviousData(PreviousDataKey, 'AccesoMenu', Menu);
  SetPreviousData(PreviousDataKey, 'AccesoEscritorio', Escritorio);
end;

function NombreMenu(Param: String): String;
begin
  DecidirNombres();
  Result := Menu;
end;

function NombreEscritorio(Param: String): String;
begin
  DecidirNombres();
  Result := Escritorio;
end;

function HayMenu(): Boolean;
begin
  Result := NombreMenu('') <> '';
end;

function HayEscritorio(): Boolean;
begin
  Result := NombreEscritorio('') <> '';
end;

procedure BorrarSiEsNuestro(Ruta: String);
begin
  if FileExists(Ruta) and EsNuestro(Ruta) then
    DeleteFile(Ruta);
end;

// Cierra con orden el MD-Time abierto. True si ya no queda ninguno.
function CerrarApp(): Boolean;
var
  Exe: String;
  Codigo: Integer;
begin
  Result := True;
  Exe := ExpandConstant('{app}\MD-Time.exe');
  if not FileExists(Exe) then
    exit;
  if not Exec(Exe, '--cerrar', '', SW_HIDE, ewWaitUntilTerminated, Codigo) then
    exit;  // instalación dañada: no hay nada que pueda estar abierto con ella
  if Codigo = 2 then
  begin
    if SuppressibleMsgBox('MD-Time tiene descargas o conversiones en curso. Si sigues, se interrumpirán.' + #13#10#13#10 +
        '¿Cerrarlo de todos modos?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) <> IDYES then
    begin
      Result := False;
      exit;
    end;
    if not Exec(Exe, '--cerrar --forzar', '', SW_HIDE, ewWaitUntilTerminated, Codigo) then
      Codigo := 1;
  end;
  Result := Codigo = 0;
  if Result then
    Sleep(1000);  // que Windows suelte los archivos
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not CerrarApp() then
    Result := 'MD-Time sigue abierto. Ciérralo y vuelve a instalar.'
  else
    DecidirNombres();
end;

function InitializeUninstall(): Boolean;
begin
  Result := CerrarApp();
  if not Result then
    SuppressibleMsgBox('MD-Time sigue abierto. Ciérralo y vuelve a desinstalar.', mbError, MB_OK, IDOK);
end;

// Solo lo propio y por su nombre: nunca la carpeta entera, que podría contener otras cosas.
procedure BorrarConfiguracion(Datos: String);
begin
  DeleteFile(Datos + '\config.json');
  DeleteFile(Datos + '\config.nueva.json');
  DeleteFile(Datos + '\instancia.json');
  DeleteFile(Datos + '\instancia.lock');
  DeleteFile(Datos + '\orden-mostrar');
  DeleteFile(Datos + '\orden-salir');
  DelTree(Datos + '\privado', True, True, True);
  DelTree(Datos + '\ventana', True, True, True);
  DelTree(Datos + '\registros', True, True, True);
  RemoveDir(Datos);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Datos: String;
begin
  if CurUninstallStep <> usPostUninstall then
    exit;
  BorrarSiEsNuestro(ExpandConstant('{userprograms}\') + Nombre + '.lnk');
  BorrarSiEsNuestro(ExpandConstant('{userprograms}\') + Alterno + '.lnk');
  BorrarSiEsNuestro(ExpandConstant('{userdesktop}\') + Nombre + '.lnk');
  BorrarSiEsNuestro(ExpandConstant('{userdesktop}\') + Alterno + '.lnk');
  Datos := ExpandConstant('{localappdata}\MD-Time-App');
  if not DirExists(Datos) then
    exit;
  if SuppressibleMsgBox('¿Borrar también la configuración de MD-Time y las cookies guardadas?' + #13#10#13#10 +
      'Tu música y tu biblioteca no se borran en ningún caso.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
    BorrarConfiguracion(Datos);
end;
