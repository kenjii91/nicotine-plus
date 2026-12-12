; SPDX-FileCopyrightText: 2026 Souldigger Contributors
; SPDX-License-Identifier: GPL-3.0-or-later
;
; Souldigger's installer for Windows (D-170, D-268, D-271), made with Inno Setup 6.6
; or later (CreateCustomForm takes its size since 6.6).
;
; Build it after freezing the program (setup.py build_exe):
;   iscc /DAppVersion=0.1.0b1 /DArch=x86_64 build-aux\windows\souldigger.iss
;
; Uninstalling asks whether to also delete your data, unchecked: if you don't check it,
; everything stays and you can reinstall without losing anything. Your music is never
; touched: finished downloads and shared folders stay where they are.

#ifndef AppVersion
  #define AppVersion "0.1.0b1"
#endif
#ifndef Arch
  #define Arch "x86_64"
#endif

#define AppName "Souldigger"
#define AppExe "Souldigger.exe"
#define SourceDir "build\package\Souldigger"

[Setup]
; Souldigger's own identity: never the one of Nicotine+, so both can live together
AppId={{B7E2C6A4-3F1D-4E8B-9A57-6C2D1E0F4A93}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Souldigger Contributors
AppPublisherURL=https://github.com/kenjii91/nicotine-plus
AppSupportURL=https://github.com/kenjii91/nicotine-plus/issues
AppUpdatesURL=https://github.com/kenjii91/nicotine-plus/releases
AppCopyright=© 2026 Souldigger Contributors, © 2004–2026 Nicotine+ Contributors
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
LicenseFile=..\..\COPYING
OutputDir=build
OutputBaseFilename={#AppName}-{#AppVersion}-{#Arch}-setup
SetupIconFile=souldigger.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
#if Arch == "arm64"
ArchitecturesAllowed=arm64
ArchitecturesInstallIn64BitMode=arm64
#else
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "catalan"; MessagesFile: "compiler:Languages\Catalan.isl"
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "german"; MessagesFile: "compiler:Languages\German.isl"
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"

[CustomMessages]
english.SlskLinks=Open slsk:// links with Souldigger
english.RemoveTitle=Remove Souldigger
english.RemoveQuestion=Do you want to remove Souldigger from this computer?
english.DeleteData=Also delete my data
english.KeepText=Your settings, groups, permissions, wishes and history stay on this computer. If you install Souldigger again, everything will be there.
english.DeleteText=Your settings, database, backups, logs and half-downloaded files will be deleted. It can't be undone. Your Soulseek account isn't deleted.
english.MusicText=Your music is never touched: finished downloads and the folders you share stay where they are.
english.RemoveButton=Remove
english.CancelButton=Cancel
english.DataKept=Souldigger has been removed. Your data stayed in:
english.DataDeleted=Souldigger and your data have been removed.

catalan.SlskLinks=Obre els enllaços slsk:// amb Souldigger
catalan.RemoveTitle=Treu Souldigger
catalan.RemoveQuestion=Vols treure Souldigger d'aquest ordinador?
catalan.DeleteData=Esborra també les meves dades
catalan.KeepText=La configuració, els grups, els permisos, els desitjos i l'historial es queden en aquest ordinador. Si tornes a instal·lar Souldigger, ho tindràs tot.
catalan.DeleteText=S'esborraran la configuració, la base de dades, les còpies, els registres i els fitxers a mig baixar. No es pot desfer. El teu compte de Soulseek no s'esborra.
catalan.MusicText=La teva música no es toca mai: les baixades acabades i les carpetes que comparteixes es queden on són.
catalan.RemoveButton=Treu-lo
catalan.CancelButton=Cancel·la
catalan.DataKept=Souldigger s'ha tret. Les teves dades s'han quedat a:
catalan.DataDeleted=S'han tret Souldigger i les teves dades.

spanish.SlskLinks=Abrir los enlaces slsk:// con Souldigger
spanish.RemoveTitle=Quitar Souldigger
spanish.RemoveQuestion=¿Quieres quitar Souldigger de este equipo?
spanish.DeleteData=Borrar también mis datos
spanish.KeepText=La configuración, los grupos, los permisos, los deseos y el historial se quedan en este equipo. Si vuelves a instalar Souldigger, lo tendrás todo.
spanish.DeleteText=Se borrarán la configuración, la base de datos, las copias, los registros y los archivos a medio descargar. No se puede deshacer. Tu cuenta de Soulseek no se borra.
spanish.MusicText=Tu música no se toca nunca: las descargas terminadas y las carpetas que compartes se quedan donde están.
spanish.RemoveButton=Quitar
spanish.CancelButton=Cancelar
spanish.DataKept=Souldigger se ha quitado. Tus datos se han quedado en:
spanish.DataDeleted=Se han quitado Souldigger y tus datos.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "slsklinks"; Description: "{cm:SlskLinks}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\slsk"; ValueType: string; ValueName: ""; ValueData: "URL:Soulseek Protocol"; Tasks: slsklinks; Flags: uninsdeletekeyifempty
Root: HKA; Subkey: "Software\Classes\slsk"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""; Tasks: slsklinks
Root: HKA; Subkey: "Software\Classes\slsk\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: slsklinks; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
var
  DeleteData: Boolean;
  DataCheck: TNewCheckBox;
  ExplanationLabel: TNewStaticText;

function DataFolder(): String;
begin
  Result := ExpandConstant('{userappdata}\Souldigger');
end;

function DocumentsFolder(): String;
begin
  Result := ExpandConstant('{userdocs}\Souldigger');
end;

procedure UpdateExplanation(Sender: TObject);
begin
  if DataCheck.Checked then
    ExplanationLabel.Caption := CustomMessage('DeleteText')
  else
    ExplanationLabel.Caption := CustomMessage('KeepText');
end;

function AskHowToRemove(): Boolean;
var
  Form: TSetupForm;
  QuestionLabel, MusicLabel: TNewStaticText;
  RemoveButton, CancelButton: TNewButton;
  Margin, Width: Integer;
begin
  Form := CreateCustomForm(ScaleX(460), ScaleY(250), False, False);

  try
    Form.Caption := CustomMessage('RemoveTitle');
    Margin := ScaleX(16);
    Width := Form.ClientWidth - 2 * Margin;

    QuestionLabel := TNewStaticText.Create(Form);
    QuestionLabel.Parent := Form;
    QuestionLabel.Left := Margin;
    QuestionLabel.Top := ScaleY(16);
    QuestionLabel.Width := Width;
    QuestionLabel.WordWrap := True;
    QuestionLabel.Font.Style := [fsBold];
    QuestionLabel.Caption := CustomMessage('RemoveQuestion');

    DataCheck := TNewCheckBox.Create(Form);
    DataCheck.Parent := Form;
    DataCheck.Left := Margin;
    DataCheck.Top := ScaleY(48);
    DataCheck.Width := Width;
    DataCheck.Caption := CustomMessage('DeleteData');
    DataCheck.Checked := False;
    DataCheck.OnClick := @UpdateExplanation;

    ExplanationLabel := TNewStaticText.Create(Form);
    ExplanationLabel.Parent := Form;
    ExplanationLabel.Left := Margin;
    ExplanationLabel.Top := ScaleY(76);
    ExplanationLabel.Width := Width;
    ExplanationLabel.Height := ScaleY(60);
    ExplanationLabel.AutoSize := False;
    ExplanationLabel.WordWrap := True;
    UpdateExplanation(nil);

    MusicLabel := TNewStaticText.Create(Form);
    MusicLabel.Parent := Form;
    MusicLabel.Left := Margin;
    MusicLabel.Top := ScaleY(144);
    MusicLabel.Width := Width;
    MusicLabel.Height := ScaleY(40);
    MusicLabel.AutoSize := False;
    MusicLabel.WordWrap := True;
    MusicLabel.Caption := CustomMessage('MusicText');

    CancelButton := TNewButton.Create(Form);
    CancelButton.Parent := Form;
    CancelButton.Width := ScaleX(96);
    CancelButton.Height := ScaleY(28);
    CancelButton.Left := Form.ClientWidth - Margin - CancelButton.Width;
    CancelButton.Top := Form.ClientHeight - ScaleY(44);
    CancelButton.Caption := CustomMessage('CancelButton');
    CancelButton.ModalResult := mrCancel;
    CancelButton.Cancel := True;

    RemoveButton := TNewButton.Create(Form);
    RemoveButton.Parent := Form;
    RemoveButton.Width := ScaleX(96);
    RemoveButton.Height := ScaleY(28);
    RemoveButton.Left := CancelButton.Left - ScaleX(8) - RemoveButton.Width;
    RemoveButton.Top := CancelButton.Top;
    RemoveButton.Caption := CustomMessage('RemoveButton');
    RemoveButton.ModalResult := mrOk;
    RemoveButton.Default := True;

    Result := (Form.ShowModal() = mrOk);
    DeleteData := Result and DataCheck.Checked;
  finally
    Form.Free();
  end;
end;

function InitializeUninstall(): Boolean;
begin
  DeleteData := False;

  if UninstallSilent() then
    Result := True
  else
    Result := AskHowToRemove();
end;

procedure DeleteDataItems();
var
  Folder: String;
begin
  { Only what Souldigger itself keeps. Music folders are never in this list: by default
    downloads go to Downloads\Souldigger, outside the data folder (D-271). If someone chose
    a download folder inside the data folder, it stays: only known items are deleted. }
  Folder := DataFolder();
  DelTree(Folder + '\config', True, True, True);
  DelTree(Folder + '\logs', True, True, True);
  DelTree(Folder + '\errorlogs', True, True, True);
  DelTree(Folder + '\incomplete', True, True, True);
  DelTree(Folder + '\backups', True, True, True);
  DelTree(Folder + '\usershares', True, True, True);
  DelTree(Folder + '\plugins', True, True, True);
  DelTree(Folder + '\*.db', False, True, False);
  DelTree(Folder + '\*.db-*', False, True, False);
  DelTree(Folder + '\*.dbn', False, True, False);
  DelTree(Folder + '\*.json', False, True, False);
  DelTree(Folder + '\*.old', False, True, False);
  RemoveDir(Folder);

  Folder := DocumentsFolder();
  DelTree(Folder + '\Backups', True, True, True);
  DelTree(Folder + '\Còpies', True, True, True);
  DelTree(Folder + '\Copias', True, True, True);
  RemoveDir(Folder);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep <> usPostUninstall then
    exit;

  if DeleteData then
  begin
    DeleteDataItems();

    if not UninstallSilent() then
      MsgBox(CustomMessage('DataDeleted'), mbInformation, MB_OK);
  end
  else if not UninstallSilent() and DirExists(DataFolder()) then
    MsgBox(CustomMessage('DataKept') + #13#10 + DataFolder(), mbInformation, MB_OK);
end;
