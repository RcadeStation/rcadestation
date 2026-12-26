; RcadeStation's additions to Tauri's Windows installer.
;
; WinFsp (winfsp.dev, free and open source): lets Windows show a game to Eden, RPCS3, Cemu
; and xemu as a folder whose parts arrive as the emulator reads them, so big games start
; while they download, as on Linux. Offered once, at a first install by hand (never during
; the app's own updates, which run with /P or /UPDATE); its installer needs the Windows
; permission prompt. The app offers it again when a game would stream (vdisk.rs).
; winfsp.msi is fetched beside this file by the release build (not kept in git).

!define RCADE_HOOKS_DIR "${__FILEDIR__}" ; (this file's folder, where winfsp.msi is)

!macro NSIS_HOOK_POSTINSTALL
  ${If} $PassiveMode <> 1
  ${AndIf} $UpdateMode <> 1
  ${AndIfNot} ${Silent}
    SetRegView 32
    ReadRegStr $R0 HKLM "SOFTWARE\WinFsp" "InstallDir"
    SetRegView 64
    ${If} $R0 == ""
      MessageBox MB_YESNO|MB_ICONQUESTION "Start big games while they download?$\r$\n$\r$\nRcadeStation can start Switch, PS3, Wii U and Xbox games as soon as the first part is here, instead of waiting for the whole game, with WinFsp: a free, open-source driver that shows the game to the emulator as a folder.$\r$\n$\r$\nInstall WinFsp now? Windows asks for permission once." /SD IDNO IDNO rcade_winfsp_done
      InitPluginsDir
      File "/oname=$PLUGINSDIR\winfsp.msi" "${RCADE_HOOKS_DIR}/winfsp.msi"
      ExecShellWait "runas" "msiexec.exe" '/i "$PLUGINSDIR\winfsp.msi" /qn /norestart' SW_HIDE
      rcade_winfsp_done:
    ${EndIf}
  ${EndIf}
!macroend
