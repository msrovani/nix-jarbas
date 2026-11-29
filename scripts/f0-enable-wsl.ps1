# Elevado: habilita features WSL2 + registra resultado para leitura sem admin
$log = "C:\Users\msrov\Documents\JARBAS\scripts\f0-features.log"
"START $(Get-Date -Format o)" | Set-Content $log
foreach ($f in @("Microsoft-Windows-Subsystem-Linux","VirtualMachinePlatform")) {
    try {
        $r = Enable-WindowsOptionalFeature -Online -FeatureName $f -All -NoRestart -ErrorAction Stop
        "ENABLED $f = $($r.RestartNeeded)" | Add-Content $log
    } catch {
        "FAILED $f : $($_.Exception.Message)" | Add-Content $log
    }
}
# estado final
foreach ($f in @("Microsoft-Windows-Subsystem-Linux","VirtualMachinePlatform")) {
    $s = (Get-WindowsOptionalFeature -Online -FeatureName $f).State
    "STATE $f = $s" | Add-Content $log
}
"DONE $(Get-Date -Format o)" | Set-Content $log -Append
