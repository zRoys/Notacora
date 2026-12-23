; Instalador de Notacora para Windows. Lo compila build.ps1.
#define App "Notacora"

[Setup]
AppId={{6E0B5C0E-5B0B-4B52-9C55-0F5B7D1C6A21}
AppName={#App}
AppVersion={#Version}
AppPublisher=zRoys
AppPublisherURL=https://github.com/zRoys/NotesMeeting
; Solo para este usuario: no pide permisos de administrador.
PrivilegesRequired=lowest
; La carpeta conserva el nombre interno: es la de quienes ya la tenían.
DefaultDirName={localappdata}\Programs\Escriba
DisableDirPage=yes
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\build
OutputBaseFilename=NotacoraSetup
SetupIconFile=..\assets\escriba.ico
UninstallDisplayIcon={app}\assets\escriba.ico
LicenseFile=..\LICENSE
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; Se cierra con "escriba salir", que respeta una grabación en curso.
CloseApplications=no

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[InstallDelete]
; Al actualizar, que no queden archivos de la versión anterior.
Type: filesandordirs; Name: "{app}\escriba"
Type: filesandordirs; Name: "{app}\python"
; Accesos directos de cuando se llamaba Escriba.
Type: files; Name: "{userprograms}\Escriba.lnk"
Type: files; Name: "{userprograms}\Configurar Escriba.lnk"

[Files]
Source: "..\build\app\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userprograms}\{#App}"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m escriba run"; WorkingDir: "{app}"; IconFilename: "{app}\assets\escriba.ico"; AppUserModelID: "Escriba"
Name: "{userprograms}\Configurar {#App}"; Filename: "{app}\configurar.cmd"; WorkingDir: "{app}"; IconFilename: "{app}\assets\escriba.ico"

[Run]
Filename: "{app}\configurar.cmd"; WorkingDir: "{app}"; Description: "Descargar los modelos y abrir {#App} (3-8 GB, puede tardar)"; Flags: postinstall skipifsilent shellexec

[UninstallDelete]
Type: files; Name: "{userstartup}\{#App}.lnk"
Type: files; Name: "{userstartup}\Escriba.lnk"
Type: filesandordirs; Name: "{app}"

[Code]
const
  Busy = '{#App} está grabando o creando una nota. Espera a que termine y vuelve a intentarlo.';

function CloseEscriba(): Boolean;
var
  Code: Integer;
  Python: String;
begin
  Python := ExpandConstant('{app}\python\python.exe');
  Result := True;
  if FileExists(Python) then
    Result := Exec(Python, '-m escriba salir', ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  if not CloseEscriba() then
    Result := Busy;
end;

function InitializeUninstall(): Boolean;
begin
  Result := CloseEscriba();
  if not Result then
    SuppressibleMsgBox(Busy, mbError, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if (Step = usPostUninstall) and DirExists(ExpandConstant('{localappdata}\Escriba')) then
    if SuppressibleMsgBox('¿Borrar también los modelos, los ajustes y las grabaciones sin procesar?' + #13#10 +
        'Tus notas no se borran.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      DelTree(ExpandConstant('{localappdata}\Escriba'), True, True, True);
end;
