Set WshShell = CreateObject("WScript.Shell")
cmd = "powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File ""C:\Users\gonza\sepa-precios-bot\scripts\run_daily_windows.ps1"""
exitCode = WshShell.Run(cmd, 0, True)
WScript.Quit exitCode
