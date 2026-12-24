# A virtual Xbox 360 controller (ViGEmBus) playing a script, for automated tests.
# Lines: "wait MS" | "press NAMES MS" (names joined with +) | "hold NAMES" | "release" |
#        "stick LX LY" (-32768..32767) | "trigger LT RT" (0..255) | "# comment"
param([string]$File)
Add-Type -TypeDefinition @"
using System; using System.Runtime.InteropServices;
[StructLayout(LayoutKind.Sequential)] public struct XUSB_REPORT { public ushort wButtons; public byte bLeftTrigger; public byte bRightTrigger; public short sThumbLX; public short sThumbLY; public short sThumbRX; public short sThumbRY; }
public static class VG {
  const string D = @"C:\rcade-test\vigem\ViGEmClient.dll";
  [DllImport(D)] public static extern IntPtr vigem_alloc();
  [DllImport(D)] public static extern uint vigem_connect(IntPtr c);
  [DllImport(D)] public static extern IntPtr vigem_target_x360_alloc();
  [DllImport(D)] public static extern uint vigem_target_add(IntPtr c, IntPtr t);
  [DllImport(D)] public static extern uint vigem_target_x360_update(IntPtr c, IntPtr t, XUSB_REPORT r);
  [DllImport(D)] public static extern uint vigem_target_remove(IntPtr c, IntPtr t);
  [DllImport(D)] public static extern void vigem_target_free(IntPtr t);
  [DllImport(D)] public static extern void vigem_disconnect(IntPtr c);
  [DllImport(D)] public static extern void vigem_free(IntPtr c);
}
"@
$B = @{ up=0x1; down=0x2; left=0x4; right=0x8; start=0x10; back=0x20; ls=0x40; rs=0x80; lb=0x100; rb=0x200; guide=0x400; a=0x1000; b=0x2000; x=0x4000; y=0x8000 }
$c = [VG]::vigem_alloc()
$e = [VG]::vigem_connect($c); if ($e -ne 0x20000000) { "connect failed $e"; exit 1 }
$t = [VG]::vigem_target_x360_alloc()
$e = [VG]::vigem_target_add($c, $t); if ($e -ne 0x20000000) { "add failed $e"; exit 1 }
$r = New-Object XUSB_REPORT
function Send { [VG]::vigem_target_x360_update($c, $t, $script:r) | Out-Null }
function Mask($names) { $m = 0; foreach ($n in $names.Split('+')) { $m = $m -bor $B[$n.ToLower()] }; [uint16]$m }
Send
foreach ($line in Get-Content $File) {
  $p = $line.Trim().Split(' ', [StringSplitOptions]::RemoveEmptyEntries)
  if ($p.Count -eq 0 -or $p[0].StartsWith('#')) { continue }
  switch ($p[0]) {
    'wait'    { Start-Sleep -Milliseconds ([int]$p[1]) }
    'press'   { $r.wButtons = Mask $p[1]; Send; Start-Sleep -Milliseconds ([int]$p[2]); $r.wButtons = 0; Send }
    'hold'    { $r.wButtons = Mask $p[1]; Send }
    'release' { $r.wButtons = 0; Send }
    'stick'   { $r.sThumbLX = [int16]$p[1]; $r.sThumbLY = [int16]$p[2]; Send }
    'trigger' { $r.bLeftTrigger = [byte]$p[1]; $r.bRightTrigger = [byte]$p[2]; Send }
  }
}
Start-Sleep -Milliseconds 500
[VG]::vigem_target_remove($c, $t) | Out-Null; [VG]::vigem_target_free($t); [VG]::vigem_disconnect($c); [VG]::vigem_free($c)
"pad script done"
