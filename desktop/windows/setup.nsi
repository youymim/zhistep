Unicode true
!include "MUI2.nsh"
!include "x64.nsh"
!include "FileFunc.nsh"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductName" "知阶 ZhiStep"
VIAddVersionKey "FileDescription" "知阶 Windows 体验版安装程序"
VIAddVersionKey "LegalCopyright" "ZhiStep"
Name "知阶 ZhiStep"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\ZhiStep"
RequestExecutionLevel user
SetCompressor /SOLID lzma
ShowInstDetails nevershow
!define MUI_ICON "${APPICON}"
!define MUI_UNICON "${APPICON}"
!define MUI_WELCOMEPAGE_TITLE "欢迎安装知阶"
!define MUI_WELCOMEPAGE_TEXT "知阶 · 学一点，练一步。$\r$\n$\r$\n可在「模型设置」接入 DeepSeek，也可直接体验示例课。无需安装 Python。安装后可以从桌面或开始菜单打开。$\r$\n$\r$\n程序仅安装到当前 Windows 账户，更新前请关闭运行中的知阶。"
!define MUI_WELCOMEPAGE_TITLE_3LINES
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\ZhiStep.exe"
!define MUI_FINISHPAGE_RUN_TEXT "打开知阶"
!define MUI_FINISHPAGE_TEXT "下次双击桌面的「知阶」即可学习。$\r$\n$\r$\n学习记录保存在当前用户的本地应用数据目录，更新或卸载时保留。"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

!macro RequireClosed
    FindWindow $0 "" "知阶 · ZhiStep"
    StrCmp $0 0 +3
    MessageBox MB_OK|MB_ICONINFORMATION "请先关闭知阶，再重新运行此程序。"
    Abort
!macroend

Function .onInit
    ${IfNot} ${RunningX64}
        MessageBox MB_OK|MB_ICONSTOP "请在 64 位 Windows 上使用此版本。"
        Abort
    ${EndIf}
    ${GetParameters} $0
    ClearErrors
    ${GetOptions} $0 "/ISOLATED" $1
    ${IfNot} ${Errors}
        ${If} $INSTDIR == "$LOCALAPPDATA\Programs\ZhiStep"
            Abort
        ${EndIf}
        IfFileExists "$INSTDIR\*.*" 0 +2
        Abort
    ${EndIf}
    !insertmacro RequireClosed
FunctionEnd

Function un.onInit
    !insertmacro RequireClosed
FunctionEnd

Section "知阶"
    SetShellVarContext current
    SetOutPath "$INSTDIR"
    File /r "${PAYLOAD}\*"
    WriteUninstaller "$INSTDIR\Uninstall.exe"
    ; A silent custom install is self-contained and cannot touch the normal installation.
    ${If} ${Silent}
        ${AndIf} $INSTDIR != "$LOCALAPPDATA\Programs\ZhiStep"
            Return
    ${EndIf}
    CreateShortCut "$DESKTOP\知阶.lnk" "$INSTDIR\ZhiStep.exe"
    CreateShortCut "$SMPROGRAMS\知阶.lnk" "$INSTDIR\ZhiStep.exe"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ZhiStep" "DisplayName" "知阶 ZhiStep"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ZhiStep" "DisplayVersion" "${VERSION}"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ZhiStep" "DisplayIcon" "$INSTDIR\ZhiStep.exe"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ZhiStep" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
SectionEnd

Section "Uninstall"
    SetShellVarContext current
    ${If} ${Silent}
        ${AndIf} $INSTDIR != "$LOCALAPPDATA\Programs\ZhiStep"
            Goto payloadOnly
    ${EndIf}
    Delete "$DESKTOP\知阶.lnk"
    Delete "$SMPROGRAMS\知阶.lnk"
    DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\ZhiStep"
    payloadOnly:
    !include "${REMOVE_FILES}"
    Delete "$INSTDIR\Uninstall.exe"
    RMDir "$INSTDIR"
SectionEnd
