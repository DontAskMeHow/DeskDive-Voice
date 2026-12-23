param(
    [switch]$CreateShortcut
)

$ErrorActionPreference = 'Stop'
$dir = Join-Path $env:LOCALAPPDATA 'DeskDive'
$exe = Join-Path $dir 'bin\deskdive.exe'
$py = Join-Path $dir 'tts-venv\Scripts\python.exe'
$wrapper = Join-Path $dir 'deskdive_voice.py'
$micmuteCs = Join-Path $dir 'micmute.cs'
$micmuteExe = Join-Path $dir 'micmute.exe'

if ($CreateShortcut) {
    $desktop = [Environment]::GetFolderPath('Desktop')
    $lnkPath = Join-Path $desktop 'DeskDive Voice.lnk'
    $scriptPath = $MyInvocation.MyCommand.Path
    $ws = New-Object -ComObject WScript.Shell
    $sc = $ws.CreateShortcut($lnkPath)
    $sc.TargetPath = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
    $sc.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$scriptPath`""
    $sc.WorkingDirectory = $dir
    $sc.WindowStyle = 7
    $sc.Description = "DeskDive Voice (neural TTS + mic echo-mute)"
    $sc.IconLocation = "$exe,0"
    $sc.Save()
    Write-Host "Created shortcut: $lnkPath"
    exit 0
}

if (-not $env:DESKDIVE_TTS_VOICE) { $env:DESKDIVE_TTS_VOICE = 'ru-RU-SvetlanaNeural' }

# Compile micmute.exe on first run using built-in .NET Framework csc.exe
if (-not (Test-Path $micmuteExe) -and (Test-Path $micmuteCs)) {
    $csc = 'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    if (Test-Path $csc) {
        & $csc /nologo /optimize /out:$micmuteExe $micmuteCs | Out-Null
    }
}

# Stop previous DeskDive processes, wrappers, and old DeskDive console windows
Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue | Where-Object {
    $_.CommandLine -like '*deskdive_voice.py*'
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Get-Process deskdive -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Get-Process cmd -ErrorAction SilentlyContinue | Where-Object {
    $_.SessionId -gt 0 -and $_.MainWindowTitle -like '*DeskDive*'
} | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 350

if (Test-Path $micmuteExe) { & $micmuteExe unmute | Out-Null }

# Quoted cmd `set` syntax avoids trailing whitespace in environment variables
$cmdArgs = '/k "title DeskDive Voice && chcp 65001 >nul && set "PYTHONUTF8=1" && set "DESKDIVE_TTS_VOICE=' + $env:DESKDIVE_TTS_VOICE + '" && "' + $py + '" -u "' + $wrapper + '""'
$proc = Start-Process -FilePath 'cmd.exe' -ArgumentList $cmdArgs -PassThru

Add-Type -AssemblyName System.Windows.Forms
$winCode = @"
using System;
using System.Runtime.InteropServices;
using System.Text;

public class WinPin {
    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc cb, IntPtr lp);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, StringBuilder sb, int max);
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr hWnd, IntPtr hAfter, int x, int y, int cx, int cy, uint flags);

    public static IntPtr FindByTitleContains(string needle) {
        IntPtr found = IntPtr.Zero;
        EnumWindows((h, lp) => {
            if (!IsWindowVisible(h)) return true;
            var sb = new StringBuilder(256);
            int n = GetWindowText(h, sb, sb.Capacity);
            if (n > 0 && sb.ToString().IndexOf(needle, StringComparison.OrdinalIgnoreCase) >= 0) {
                found = h;
                return false;
            }
            return true;
        }, IntPtr.Zero);
        return found;
    }
}
"@
Add-Type -TypeDefinition $winCode

$hwnd = [IntPtr]::Zero
for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Milliseconds 150
    try { $proc.Refresh() } catch {}
    if ($proc.MainWindowHandle -ne [IntPtr]::Zero) {
        $hwnd = $proc.MainWindowHandle
        break
    }
    $found = [WinPin]::FindByTitleContains('DeskDive Voice')
    if ($found -ne [IntPtr]::Zero) {
        $hwnd = $found
        break
    }
}

if ($hwnd -ne [IntPtr]::Zero) {
    $wa = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
    $w = [Math]::Min(540, $wa.Width - 32)
    $h = [Math]::Min(280, $wa.Height - 32)
    $x = $wa.Right - $w - 16
    $y = $wa.Bottom - $h - 16
    [void][WinPin]::SetWindowPos($hwnd, [IntPtr](-1), $x, $y, $w, $h, 0x0040)
}
