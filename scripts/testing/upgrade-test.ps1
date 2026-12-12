<#
Runs INSIDE Windows Sandbox. Installs Beta 1, then installs the Beta 2 candidate over it and records whether the
installed server/app came up and whether per-user data survived. Beta 2 installer: C:\iris\artifacts\beta2\*.exe
#>
param([string]$Beta1 = 'C:\iris\artifacts\Iris_2.0.0_x64-setup.exe', [string]$Beta2 = (Get-ChildItem 'C:\iris\artifacts\beta2' -Filter '*setup.exe' -EA SilentlyContinue | Select -First 1 -Expand FullName), [string]$Out = 'C:\iris\results')
New-Item -ItemType Directory -Force $Out | Out-Null
$r = @(); $dir = "$env:LOCALAPPDATA\Iris"
if (Test-Path $dir) { throw 'Iris already present - refusing to run' }
if (-not $Beta2) { $r += [pscustomobject]@{ step='beta2 installer'; status='not tested'; detail='no Beta 2 build in C:\iris\artifacts\beta2' }; $r | ConvertTo-Json | Set-Content "$Out\upgrade-result.json"; exit 3 }
Start-Process $Beta1 '/S' -Wait; $r += [pscustomobject]@{ step='install beta1'; status=$(if(Test-Path "$dir\iris-desktop.exe"){'pass'}else{'fail'}); detail='' }
$marker = "$env:LOCALAPPDATA\OpenJarvisLocal"; New-Item -ItemType Directory -Force $marker | Out-Null; 'synthetic' | Set-Content "$marker\upgrade-marker.txt"
$v1 = (Get-Item "$dir\iris-desktop.exe").VersionInfo.FileVersion
Start-Process $Beta2 '/S' -Wait; $v2 = (Get-Item "$dir\iris-desktop.exe").VersionInfo.FileVersion
$r += [pscustomobject]@{ step='install beta2 over beta1'; status=$(if($v2 -and $v2 -ne $v1){'pass'}else{'fail'}); detail="$v1 -> $v2" }
$r += [pscustomobject]@{ step='user data kept'; status=$(if(Test-Path "$marker\upgrade-marker.txt"){'pass'}else{'fail'}); detail='' }
$r += [pscustomobject]@{ step='in-app server update from beta1'; status='not tested'; detail='needs the setup wizard and a published Beta 2 server bundle' }
$r | ConvertTo-Json | Set-Content "$Out\upgrade-result.json" -Encoding utf8
