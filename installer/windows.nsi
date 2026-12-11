!if /FileExists "${NSISDIR}\Stubs\lzma_solid-amd64-unicode"
  Target amd64-unicode
!endif
Unicode True
!include "MUI2.nsh"
Name "GT7 Race Engineer"
OutFile "..\dist\GT7RaceEngineer-Setup-x64.exe"
InstallDir "$LOCALAPPDATA\Programs\GT7 Race Engineer"
RequestExecutionLevel user
SetCompressor /SOLID lzma
!define MUI_ICON "..\gt7\assets\icon.ico"
!define MUI_UNICON "..\gt7\assets\icon.ico"
!define MUI_ABORTWARNING
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\GT7RaceEngineer.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Запустить GT7 Race Engineer"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Russian"
VIProductVersion "1.3.0.0"
VIAddVersionKey /LANG=1049 "ProductName" "GT7 Race Engineer"
VIAddVersionKey /LANG=1049 "FileDescription" "Установка GT7 Race Engineer"
VIAddVersionKey /LANG=1049 "FileVersion" "1.3.0"
VIAddVersionKey /LANG=1049 "LegalCopyright" "GT7 Race Engineer"
Section
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r "..\dist\GT7RaceEngineer\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortCut "$SMPROGRAMS\GT7 Race Engineer.lnk" "$INSTDIR\GT7RaceEngineer.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\GT7RaceEngineer" "DisplayName" "GT7 Race Engineer"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\GT7RaceEngineer" "DisplayVersion" "1.3.0"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\GT7RaceEngineer" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\GT7RaceEngineer" "DisplayIcon" "$INSTDIR\GT7RaceEngineer.exe"
SectionEnd
Section "Uninstall"
  SetShellVarContext current
  !include "..\build\uninstall-files.nsh"
  Delete "$SMPROGRAMS\GT7 Race Engineer.lnk"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\GT7RaceEngineer"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
