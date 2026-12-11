# Creates "PlayHelper" shortcuts (with icon) in three places:
#   - the Trunk folder (repository root)
#   - the Desktop
#   - the Start menu
# Run from anywhere:  powershell -ExecutionPolicy Bypass -File make_shortcut.ps1
# Run it again after cloning on a new PC or moving the Trunk folder
# (shortcuts store absolute paths, so the Trunk one is not committed to Git).
# (ASCII only on purpose: Windows PowerShell 5.1 misreads non-ASCII in BOM-less scripts.)

$appDir   = $PSScriptRoot                                     # AI\Tool\PlayHelper
$toolDir  = (Resolve-Path (Join-Path $appDir "..")).Path        # AI\Tool
$trunkDir = (Resolve-Path (Join-Path $appDir "..\..\..")).Path
$pythonw  = Join-Path $toolDir ".venv\Scripts\pythonw.exe"
$app      = Join-Path $appDir "PlayHelper.pyw"
$icon     = Join-Path $appDir "PlayHelper.ico"

if (-not (Test-Path $pythonw)) {
    Write-Error "Virtual environment not found. In AI\Tool run: py -m venv .venv; .venv\Scripts\pip install -r requirements.txt"
    exit 1
}

$targets = @(
    $trunkDir,
    [Environment]::GetFolderPath("Desktop"),
    (Join-Path ([Environment]::GetFolderPath("StartMenu")) "Programs")
)

$shell = New-Object -ComObject WScript.Shell
foreach ($dir in $targets) {
    $lnkPath = Join-Path $dir "PlayHelper.lnk"
    $lnk = $shell.CreateShortcut($lnkPath)
    $lnk.TargetPath       = $pythonw
    $lnk.Arguments        = '"' + $app + '"'
    $lnk.WorkingDirectory = $appDir
    $lnk.IconLocation     = "$icon,0"
    $lnk.Description      = "PlayHelper"
    $lnk.Save()
    Write-Output "Created: $lnkPath"
}

# Tell Explorer to redraw icons, so a changed PlayHelper.ico shows up without a reboot.
Add-Type -Namespace Win32 -Name Shell -MemberDefinition @"
[DllImport("shell32.dll")] public static extern void SHChangeNotify(int eventId, uint flags, IntPtr item1, IntPtr item2);
"@
[Win32.Shell]::SHChangeNotify(0x08000000, 0, [IntPtr]::Zero, [IntPtr]::Zero)  # SHCNE_ASSOCCHANGED
& ie4uinit.exe -show
