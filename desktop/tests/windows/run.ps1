# RcadeStation automated test run, in the signed-in desktop session (started by a
# scheduled task). Reads C:\rcade-test\job.txt: seconds, shot interval, eval script file.
$ErrorActionPreference = "Continue"
$T = "C:\rcade-test"
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
Add-Type @"
using System.Runtime.InteropServices;
public static class Dpi { [DllImport("user32.dll")] public static extern bool SetProcessDPIAware(); }
"@
[Dpi]::SetProcessDPIAware() | Out-Null
$job = Get-Content "$T\job.txt"
$secs = [int]$job[0]; $every = [double]$job[1]; $evalFile = $job[2]
Remove-Item "$T\out" -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory "$T\out" | Out-Null
$env:RCADE_HOME = "$T\home"
$env:RCADE_NO_SOUND = "1"
# cores: from the server, unless the job says to use the local folder (5th line "localcores")
if ($job.Count -ge 5 -and $job[4] -eq "localcores") { $env:RCADE_CORES_DIR = "$T\cores" } else { Remove-Item Env:RCADE_CORES_DIR -ErrorAction SilentlyContinue }
if ($evalFile) { $env:RCADE_TEST_EVAL = Get-Content -Raw "$T\$evalFile" }
# (optional 6th line: extra settings for the app, NAME=value;NAME=value)
if ($job.Count -ge 6 -and $job[5]) { foreach ($kv in $job[5].Split(";")) { $n, $v = $kv.Split("=", 2); if ($n) { Set-Item "env:$n" $v } } }
# (optional 4th line: a virtual controller script, pad.ps1)
$padFile = if ($job.Count -ge 4 -and $job[3] -ne "-") { $job[3] } else { "" }
$p = Start-Process -FilePath "$T\rcadestation.exe" -RedirectStandardError "$T\out\stderr.txt" -RedirectStandardOutput "$T\out\stdout.txt" -PassThru
# bring the app's window to the front (the web engine gives controller input to the focused window only)
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class Fg {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern void keybd_event(byte k, byte s, uint f, UIntPtr e);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, System.Text.StringBuilder s, int n);
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  public static IntPtr Find(uint pid) {
    IntPtr found = IntPtr.Zero;
    EnumWindows((h, l) => { uint p; GetWindowThreadProcessId(h, out p); var sb = new System.Text.StringBuilder(256); GetWindowText(h, sb, 256);
      if (p == pid && IsWindowVisible(h) && sb.ToString() == "RcadeStation") { found = h; return false; } return true; }, IntPtr.Zero);
    return found;
  }
  public static bool Front(uint pid) {
    IntPtr h = Find(pid); if (h == IntPtr.Zero) return false;
    keybd_event(0x12, 0, 0, UIntPtr.Zero); keybd_event(0x12, 0, 2, UIntPtr.Zero);   // (an Alt tap lifts the foreground lock)
    ShowWindow(h, 9); return SetForegroundWindow(h);
  }
}
"@
for ($k = 0; $k -lt 20; $k++) { Start-Sleep -Milliseconds 500; if ([Fg]::Front([uint32]$p.Id)) { Add-Content "$T\out\errors.txt" "window to front after $($k/2) s"; break } }
if ($padFile) { Start-Process powershell -WindowStyle Hidden -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File $T\pad.ps1 -File $T\$padFile" -RedirectStandardOutput "$T\out\pad.txt" }
$start = Get-Date
$i = 0
while (((Get-Date) - $start).TotalSeconds -lt $secs) {
  Start-Sleep -Milliseconds ([int]($every * 1000))
  $i++
  try {
    $b = [System.Windows.Forms.SystemInformation]::VirtualScreen
    $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size)
    $bmp.Save(("$T\out\shot-{0:D3}-{1}.png" -f $i, [int][double]::Parse((Get-Date -UFormat %s))), [System.Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose(); $bmp.Dispose()
  } catch { Add-Content "$T\out\errors.txt" $_ }
  if ($p.HasExited) { Add-Content "$T\out\errors.txt" "app exited: $($p.ExitCode)"; break }
}
if (!$p.HasExited) { Stop-Process -Id $p.Id -Force }
# (the emulators the app started live on after it: RPCS3, Cemu, xemu)
foreach ($n in "rpcs3", "Cemu", "xemu") { Stop-Process -Name $n -Force -ErrorAction SilentlyContinue }
Copy-Item "$T\home\data\desktop.log" "$T\out\" -ErrorAction SilentlyContinue
New-Item "$T\out\done" -ItemType File | Out-Null
