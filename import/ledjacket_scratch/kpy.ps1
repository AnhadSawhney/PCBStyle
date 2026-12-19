# Run a KiCad-python script with timeout and quiet stderr. usage: kpy.ps1 script.py args...
param([Parameter(ValueFromRemainingArguments=$true)]$rest)
$log = [IO.Path]::GetTempFileName(); $err = [IO.Path]::GetTempFileName()
$p = Start-Process "C:\Program Files\KiCad\10.0\bin\python.exe" -ArgumentList (@("-I") + $rest) -NoNewWindow -PassThru -RedirectStandardOutput $log -RedirectStandardError $err
if (!$p.WaitForExit(400000)) { $p.Kill(); "TIMEOUT" }
Get-Content $log
Select-String -Path $err -Pattern "Error|Traceback|File " | Select-Object -First 8 | ForEach-Object { $_.Line }
