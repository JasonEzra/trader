$WScriptShell = New-Object -ComObject WScript.Shell
$ShortcutPath = [System.IO.Path]::Combine([System.Environment]::GetFolderPath('Desktop'), "XAUUSD Strategy Dashboard.lnk")
$Shortcut = $WScriptShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = "E:\jason\bot\run_app.bat"
$Shortcut.WorkingDirectory = "E:\jason\bot"
$Shortcut.IconLocation = "C:\Windows\System32\shell32.dll,137"
$Shortcut.Description = "Launch the XAUUSD Trading Dashboard"
$Shortcut.Save()
Write-Host "Shortcut created successfully on Desktop!"
