# 关闭 iKF 2.4G 接收器的 USB 增强电源管理
#
# 症状：每次开机后电量条提示「接收器无响应，请拔插」，拔插后恢复。
# 原因：接收器的 HID 接口启用了 EnhancedPowerManagementEnabled / AllowIdleIrpInD3，
#       开机后设备进入 D3（挂起），写入请求不会唤醒它，于是一直失败。
#
# 用法：以管理员身份运行本脚本，然后拔插一次接收器（或重启）。
# 回滚：把下面三个值改回 1 / 1 / 0 即可（原值会打印出来）。

$ErrorActionPreference = 'Stop'
$target = 'VID_38B1&PID_3418'
$root   = 'HKLM:\SYSTEM\CurrentControlSet\Enum\USB'

$devs = @(Get-ChildItem $root | Where-Object { $_.PSChildName -like "$target*" })
if (-not $devs) {
    Write-Host "没有找到 $target，请确认接收器已插入。" -ForegroundColor Red
    exit 1
}

$changed = 0
foreach ($d in $devs) {
    foreach ($inst in @(Get-ChildItem $d.PSPath)) {
        $dp = Join-Path $inst.PSPath 'Device Parameters'
        if (-not (Test-Path $dp)) {
            New-Item -Path $dp -Force | Out-Null
        }
        $before = Get-ItemProperty $dp -ErrorAction SilentlyContinue
        Write-Host "--- $($d.PSChildName) \ $($inst.PSChildName) ---"
        Write-Host ("    修改前: EnhancedPowerManagementEnabled={0}  AllowIdleIrpInD3={1}" -f `
            $before.EnhancedPowerManagementEnabled, $before.AllowIdleIrpInD3)
        try {
            New-ItemProperty -Path $dp -Name EnhancedPowerManagementEnabled -Value 0 `
                -PropertyType DWord -Force | Out-Null
            New-ItemProperty -Path $dp -Name AllowIdleIrpInD3 -Value 0 `
                -PropertyType DWord -Force | Out-Null
            New-ItemProperty -Path $dp -Name SelectiveSuspendEnabled -Value ([byte[]]@(0)) `
                -PropertyType Binary -Force | Out-Null
            $changed++
        } catch {
            Write-Host "    写入失败: $($_.Exception.Message)" -ForegroundColor Yellow
        }
    }
}

Write-Host ""
if ($changed -eq 0) {
    Write-Host "没有修改任何接口，可能是权限不足。" -ForegroundColor Red
    exit 1
}
Write-Host "已修改 $changed 个接口。" -ForegroundColor Green
Write-Host "请拔插一次接收器（或重启电脑），之后开机不应再提示拔插。"
Write-Host ""
Write-Host "查看是否生效："
Write-Host "  Get-ChildItem '$root' | Where-Object { `$_.PSChildName -like '$target*' } |"
Write-Host "    ForEach-Object { Get-ChildItem `$_.PSPath } |"
Write-Host "    ForEach-Object { Get-ItemProperty (Join-Path `$_.PSPath 'Device Parameters') } |"
Write-Host "    Select-Object EnhancedPowerManagementEnabled,AllowIdleIrpInD3"
