#requires -version 2.0
param([string]$ScriptPath='', [string]$ReportPath='')
$testDirectory=Split-Path -Parent $MyInvocation.MyCommand.Path
if ([string]::IsNullOrEmpty($ScriptPath)) { $ScriptPath=Join-Path (Split-Path -Parent $testDirectory) 'Aegis.ps1' }
. (Join-Path $testDirectory 'ReportPathSafety.ps1')
$ReportPath=Resolve-AegisHarnessReportPath -Path $ReportPath -ProductPath $ScriptPath -HarnessPath $MyInvocation.MyCommand.Path -PackageRoot (Split-Path -Parent $testDirectory)
$oldPreference=$ErrorActionPreference;$ErrorActionPreference='Stop'
. $ScriptPath -Action Library
$testResults=New-Object System.Collections.ArrayList
function Assert-StorageV4 { param([bool]$Condition,[string]$Message) if (-not $Condition) { throw $Message } }
function Assert-StorageV4Throws { param([scriptblock]$Body) $thrown=$false;try { & $Body | Out-Null } catch {$thrown=$true};if (-not $thrown) {throw 'Expected rejection did not occur.'} }
function Invoke-StorageV4Case {
    param([string]$Id,[string]$Name,[scriptblock]$Body)
    $status='PASS';$detail=''
    try { & $Body | Out-Null } catch { $status='FAIL';$detail=$_.Exception.Message }
    [void]$testResults.Add((New-Object PSObject -Property @{Id=$Id;Name=$Name;Status=$status;Detail=$detail}))
    Write-Host ($status+' '+$Id+' '+$Name);if ($detail -ne '') {Write-Host $detail}
}
$testTemp=[IO.Path]::Combine([IO.Path]::GetTempPath(),('aegis-storage-'+[Guid]::NewGuid().ToString('N')))
[void][IO.Directory]::CreateDirectory($testTemp)
$savedGlobals=@{}
foreach ($name in @('AegisLayoutProfile','AegisPendingMoves','AegisLastResult','AegisLastExitCode')) {
    $variable=Get-Variable -Name $name -Scope Global -ErrorAction SilentlyContinue
    $savedGlobals[$name]=@{Exists=($null -ne $variable);Value=$null};if ($null -ne $variable) {$savedGlobals[$name].Value=$variable.Value}
}
try {
    Invoke-StorageV4Case 'S-SessionPath' 'Only the OS session subtree is checked for reparse points' {
        $profileBase=Join-Path $testTemp 'relocated-profile'
        $localAppData=Join-Path $profileBase 'Local'
        $session=Join-Path $localAppData 'PortaKit-Aegis-Session-1'
        $record=Join-Path $session 'pending-move.xml'
        $visited=New-Object System.Collections.ArrayList
        $mockAttributes=@{$profileBase=[IO.FileAttributes]::ReparsePoint}
        function Get-AegisSharedMoveDirectory { return $session }
        function Get-AegisPathAttributes {
            param([string]$Path)
            [void]$visited.Add($Path)
            if ($mockAttributes.ContainsKey($Path)) { return $mockAttributes[$Path] }
            return [IO.FileAttributes]::Normal
        }
        Assert-AegisSharedMovePlainPath $record
        Assert-StorageV4 (($visited -join '|') -eq ($record+'|'+$session)) 'Checked outside the session subtree.'
        foreach ($path in @($session,$record)) {
            $mockAttributes[$path]=[IO.FileAttributes]::ReparsePoint
            Assert-StorageV4Throws { Assert-AegisSharedMovePlainPath $record }
            $mockAttributes.Remove($path)
        }
        Assert-StorageV4Throws { Assert-AegisSharedMovePlainPath (Join-Path ($session+'-other') 'pending-move.xml') }
    }
    if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) {
        Invoke-StorageV4Case 'S-SessionJunction' 'Real junctions above and inside the session subtree' {
            $real=Join-Path $testTemp 'real-profile'
            $realLocal=Join-Path $real 'Local'
            $profileLink=Join-Path $testTemp 'profile-link'
            $outside=Join-Path $testTemp 'outside-session'
            [void][IO.Directory]::CreateDirectory($realLocal)
            [void][IO.Directory]::CreateDirectory($outside)
            $cmd=Join-Path ([Environment]::GetFolderPath([Environment+SpecialFolder]::System)) 'cmd.exe'
            function New-StorageJunction([string]$Link,[string]$Target) {
                $process=Start-Process -FilePath $cmd -ArgumentList ('/d /c mklink /J "'+$Link+'" "'+$Target+'"') -WindowStyle Hidden -Wait -PassThru
                if ($process.ExitCode -ne 0) { throw ('Cannot create test junction: '+$Link) }
            }
            New-StorageJunction $profileLink $real
            try {
                $local=Join-Path $profileLink 'Local'
                $session=Join-Path $local 'PortaKit-Aegis-Session-1'
                $record=Join-Path $session 'pending-move.xml'
                function Get-AegisSharedMoveDirectory { return $session }
                Assert-AegisSharedMovePlainPath $record
                [void][IO.Directory]::CreateDirectory($session)
                Assert-AegisSharedMovePlainPath $record
                [IO.Directory]::Delete($session)
                New-StorageJunction $session $outside
                try { Assert-StorageV4Throws { Assert-AegisSharedMovePlainPath $record } }
                finally { [IO.Directory]::Delete($session) }
            } finally { [IO.Directory]::Delete($profileLink) }
        }
    }
    $csv=Join-Path $testTemp 'processes.csv';$xml=Join-Path $testTemp 'home.xml'
    $rules=@(ConvertTo-AegisRules @(@{Id='terminal';ProcessName='putty';Title='작업 <A> & B';Tier=2;GroupId='work';Priority=100;GroupPriority=100;GroupWeight=2;SizeMode='Exact';Width=500;Height=340}))
    $options=New-AegisOptions @{Weights=@{3=40;2=40;1=20}}
    $layout=New-AegisProfile $rules $options 'Coordinate:Test|M1:0,0,1600,1000'
    $window=@{Id='101';ProcessId=1001;ThreadId=2001;ProcessStart='0000000000001001';ClassName='한글 & Class';RuleId='terminal';Tier=2;GroupId='work';Priority=100;GroupPriority=100;GroupWeight=2;SizeMode='Exact';DesiredWidth=500;DesiredHeight=340;Monitor=@{Id='M1';Left=0;Top=0;Width=1600;Height=1000}}
    $plan=@{Left=8;Top=8;Width=500;Height=340;ZoneRect=@{Left=8;Top=8;Width=1584;Height=984}}
    $layout.Slots=@((New-AegisSlot $window $plan 'terminal:001' 0))
    $layout.Zones=@(@{Level='Tier';Tier=2;GroupId='';Left=8;Top=8;Width=1584;Height=984;MonitorId='M1'},@{Level='Group';Tier=2;GroupId='work';Left=8;Top=8;Width=1584;Height=984;MonitorId='M1'})
    Test-AegisProfile $layout
    Invoke-StorageV4Case 'S-LegacyProfile' 'Phase 1a XML and CSV remain readable' {
        # Captured with the engine from 964ed1d. Keep the schema and checksum
        # independent of both the current writer and current policy defaults.
        $legacyProfile=Join-Path $testTemp 'legacy-profile.xml'
        $fixture=@'
<?xml version="1.0" encoding="utf-8"?>
<AegisProfile SchemaVersion="4" Revision="1" CreatedUtc="2026-12-05T00:00:00.0000000Z" TopologySignature="legacy-fixture" PolicyFingerprint="78b88dbe44ab7aec045e6b25fd0d523dc7c37bef5a64575018f86ddd46f8f2d0">
  <Options>
    <Option Key="Gap" Value="8" />
    <Option Key="Margin" Value="8" />
    <Option Key="MaxCandidates" Value="12" />
    <Option Key="MaxEnumeratedWindows" Value="2048" />
    <Option Key="MaxMutations" Value="64" />
    <Option Key="MaxObservations" Value="256" />
    <Option Key="MaxWindows" Value="64" />
    <Option Key="Mode" Value="Grid" />
    <Option Key="MonitorScope" Value="EachMonitor" />
    <Option Key="MoveTimeoutMs" Value="800" />
    <Option Key="PlanningTimeoutMs" Value="1500" />
    <Option Key="PollMs" Value="80" />
    <Option Key="QueryTimeoutMs" Value="50" />
    <Option Key="Tolerance" Value="2" />
    <Option Key="TotalTimeoutMs" Value="10000" />
    <Weight Tier="3" Value="50" />
    <Weight Tier="2" Value="32" />
    <Weight Tier="1" Value="18" />
  </Options>
  <Rules>
    <Rule Id="old" ProcessName="notepad" ClassName="" Title="" Tier="2" GroupId="default" Priority="0" GroupPriority="0" GroupWeight="100" SizeMode="Preserve" Width="0" Height="0" Include="True" />
  </Rules>
  <Slots />
  <Zones />
</AegisProfile>
'@
        [IO.File]::WriteAllText($legacyProfile,$fixture,[Text.Encoding]::UTF8)
        [IO.File]::WriteAllText($csv,"Id,ProcessName`r`nold,notepad.exe`r`n",[Text.Encoding]::UTF8)
        $old=Import-AegisProfile $legacyProfile
        $legacyRules=@(Import-AegisProcessRules $csv)
        Assert-StorageV4 ($old.SchemaVersion -eq 4 -and $old.Rules.Count -eq 1 -and $old.Rules[0].Id -eq 'old') 'Legacy XML profile was not read.'
        Assert-StorageV4 ($legacyRules.Count -eq 1 -and $legacyRules[0].ProcessName -eq 'notepad') 'Legacy CSV rule was not read.'
    }
    Invoke-StorageV4Case 'S01' 'CSV exact process size and executable-name normalization' {
        [IO.File]::WriteAllText($csv,"Id,ProcessName,Tier,SizeMode,Width,Height`r`nterminal,PuTTY.exe,2,Exact,800,600`r`n",[Text.Encoding]::UTF8)
        $loaded=@(Import-AegisProcessRules $csv)
        Assert-StorageV4 ($loaded.Count -eq 1 -and $loaded[0].ProcessName -ceq 'PuTTY' -and $loaded[0].Width -eq 800 -and $loaded[0].Height -eq 600) 'CSV size/name not normalized.'
    }
    Invoke-StorageV4Case 'S02' 'Blank optional CSV fields use conservative defaults' {
        [IO.File]::WriteAllText($csv,"Id,ProcessName,Width,Height,Include`r`na,notepad,,,`r`n",[Text.Encoding]::UTF8)
        $loaded=@(Import-AegisProcessRules $csv)
        Assert-StorageV4 ($loaded[0].SizeMode -eq 'Preserve' -and $loaded[0].GroupId -eq 'default' -and $loaded[0].Include) 'Defaults invalid.'
    }
    Invoke-StorageV4Case 'S03' 'Misspelled CSV columns are rejected' {
        [IO.File]::WriteAllText($csv,"Id,ProcessName,Heigth`r`na,notepad,400`r`n")
        Assert-StorageV4Throws { Import-AegisProcessRules $csv }
    }
    Invoke-StorageV4Case 'S04' 'CSV title content remains literal data' {
        [IO.File]::WriteAllText($csv,'Id,ProcessName,Title'+"`r`n"+'a,notepad,$(throw 123)' + "`r`n")
        $loaded=@(Import-AegisProcessRules $csv)
        Assert-StorageV4 ($loaded[0].Title -ceq '$(throw 123)') 'CSV title was evaluated or changed.'
    }
    Invoke-StorageV4Case 'S05' 'Invalid exact size cannot become a rule' {
        Assert-StorageV4Throws { ConvertTo-AegisRules @(@{Id='a';ProcessName='notepad';SizeMode='Exact';Width=300.5;Height=400}) }
        Assert-StorageV4Throws { ConvertTo-AegisRules @(@{Id='a';ProcessName='notepad';SizeMode='Exact';Width=300;Height=0}) }
    }
    Invoke-StorageV4Case 'S06' 'Conflicting group weights and duplicate rule IDs reject' {
        Assert-StorageV4Throws { ConvertTo-AegisRules @(@{Id='a';ProcessName='one';GroupWeight=1},@{Id='b';ProcessName='two';GroupWeight=2}) }
        Assert-StorageV4Throws { ConvertTo-AegisRules @(@{Id='a';ProcessName='one'},@{Id='a';ProcessName='two'}) }
    }
    Invoke-StorageV4Case 'S07' 'Populated XML profile roundtrip preserves Korean and geometry' {
        Save-AegisProfile $layout $xml;$loaded=Import-AegisProfile $xml
        Assert-StorageV4 ($loaded.PolicyFingerprint -ceq $layout.PolicyFingerprint -and $loaded.Rules[0].Title -ceq $layout.Rules[0].Title) 'Policy/text changed in XML.'
        Assert-StorageV4 (Test-AegisRectMatch $loaded.Slots[0].HomeRect $layout.Slots[0].HomeRect 0) 'Home changed in XML.'
        Assert-StorageV4 ($loaded.Slots[0].Identity.ClassName -ceq $layout.Slots[0].Identity.ClassName -and $loaded.Options.Weights[3] -eq 40) 'Identity hint or weights changed.'
    }
    Invoke-StorageV4Case 'S08' 'Rejected save preserves previous good file bytes' {
        $before=[Convert]::ToBase64String([IO.File]::ReadAllBytes($xml));$bad=Copy-AegisData $layout;$bad.Slots[0].HomeRect.Left=99999
        Assert-StorageV4Throws { Save-AegisProfile $bad $xml }
        Assert-StorageV4 ($before -ceq [Convert]::ToBase64String([IO.File]::ReadAllBytes($xml))) 'Previous file was changed by rejected save.'
    }
    Invoke-StorageV4Case 'S09' 'Valid replacement is readable and cleans temporary files' {
        $updated=Copy-AegisData $layout;$updated.Revision=2;Save-AegisProfile $updated $xml -OverwriteProfile
        Assert-StorageV4 ((Import-AegisProfile $xml).Revision -eq 2) 'New revision not written.'
        Assert-StorageV4 ([IO.Directory]::GetFiles($testTemp,'*.tmp').Length -eq 0) 'Temporary file leaked.'
    }
    Invoke-StorageV4Case 'S10' 'DTD and external entities are prohibited' {
        $badPath=Join-Path $testTemp 'dtd.xml'
        [IO.File]::WriteAllText($badPath,'<!DOCTYPE AegisProfile [<!ENTITY x SYSTEM "file:///never-read">]><AegisProfile>&x;</AegisProfile>')
        Assert-StorageV4Throws { Import-AegisProfile $badPath }
    }
    Invoke-StorageV4Case 'S11' 'Unexpected XML fields reject rather than execute' {
        $badPath=Join-Path $testTemp 'unexpected.xml';$raw=[IO.File]::ReadAllText($xml)
        [IO.File]::WriteAllText($badPath,$raw.Replace('<Slots>','<Slots><Command>throw 123</Command>'))
        Assert-StorageV4Throws { Import-AegisProfile $badPath }
    }
    Invoke-StorageV4Case 'S12' 'Oversized and network data paths reject' {
        $badPath=Join-Path $testTemp 'large.xml';[IO.File]::WriteAllText($badPath,('x'*262145))
        Assert-StorageV4Throws { Import-AegisProfile $badPath }
        Assert-StorageV4Throws { Get-AegisDataPath '\\server\share\config.csv' $true }
    }
    Invoke-StorageV4Case 'S13' 'Duplicate XML options reject' {
        $badPath=Join-Path $testTemp 'duplicate.xml';$raw=[IO.File]::ReadAllText($xml)
        [IO.File]::WriteAllText($badPath,$raw.Replace('</Options>','<Option Key="Gap" Value="8" /></Options>'))
        Assert-StorageV4Throws { Import-AegisProfile $badPath }
    }
    Invoke-StorageV4Case 'S14' 'Failed LoadProfile keeps the active profile' {
        $global:AegisLayoutProfile=$layout;$global:AegisPendingMoves=@()
        $badPath=Join-Path $testTemp 'dtd.xml';$result=& $ScriptPath -Action LoadProfile -ProfilePath $badPath -PassThru
        Assert-StorageV4 ($result.ExitCode -ne 0 -and [object]::ReferenceEquals($global:AegisLayoutProfile,$layout)) 'Failed load replaced active state.'
    }
    Invoke-StorageV4Case 'S15' 'LoadProfile succeeds with initially absent pending state' {
        $global:AegisLayoutProfile=$null;$global:AegisPendingMoves=$null
        $fresh=Join-Path $testTemp 'fresh-load.xml'
        Save-AegisProfile $layout $fresh
        $result=& $ScriptPath -Action LoadProfile -ProfilePath $fresh -PassThru
        Assert-StorageV4 ($result.ExitCode -eq 0 -and $global:AegisLayoutProfile.Revision -eq $layout.Revision) 'Fresh-runspace LoadProfile failed.'
    }
    Invoke-StorageV4Case 'S16' 'Preview cannot silently write a profile' {
        $target=Join-Path $testTemp 'must-not-write.xml'
        $result=& $ScriptPath -Action SaveProfile -ProfilePath $target -Preview -PassThru
        Assert-StorageV4 ($result.ExitCode -ne 0 -and -not [IO.File]::Exists($target)) 'Preview wrote a file.'
    }
    Invoke-StorageV4Case 'S17' 'An empty profile roundtrips without null-array corruption' {
        $empty=New-AegisProfile @() (New-AegisOptions) 'TestEmpty'
        $emptyPath=Join-Path $testTemp 'empty.xml';Save-AegisProfile $empty $emptyPath;$loaded=Import-AegisProfile $emptyPath
        Assert-StorageV4 ($loaded.Rules.Count -eq 0 -and $loaded.Slots.Count -eq 0 -and $loaded.Zones.Count -eq 0) 'Empty profile array shape changed.'
    }
    Invoke-StorageV4Case 'S18' 'Public SaveProfile rejects protected, non-XML and linked destinations' {
        $root=Join-Path $testTemp 'installer';$package=Join-Path $root 'aegis'
        $backup=Join-Path $root 'aegis.old';$outside=Join-Path $root 'aegis-data'
        foreach ($directory in @($package,$backup,$outside)) { [void][IO.Directory]::CreateDirectory($directory) }
        $engine=Join-Path $package 'Aegis.ps1';[IO.File]::Copy($ScriptPath,$engine)
        $template=Join-Path $package 'Aegis.Processes.csv'
        [IO.File]::WriteAllText($template,'packaged bytes')
        $link=Join-Path $root 'linked'
        if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) {
            $cmd=Join-Path ([Environment]::GetFolderPath([Environment+SpecialFolder]::System)) 'cmd.exe'
            $junction=Start-Process -FilePath $cmd -ArgumentList ('/d /c mklink /J "'+$link+'" "'+$outside+'"') -WindowStyle Hidden -Wait -PassThru
            $linkExit=$junction.ExitCode
        } else { & /bin/ln -s $outside $link; $linkExit=$LASTEXITCODE }
        Assert-StorageV4 ($linkExit -eq 0) 'Could not create the isolated link fixture.'
        try {
            $global:AegisLayoutProfile=$layout;$global:AegisPendingMoves=@()
            $targets=@($template,(Join-Path $package 'home.xml'),(Join-Path $backup 'home.xml'),
                (Join-Path $outside 'home.txt'),(Join-Path $link 'home.xml'))
            foreach ($target in $targets) {
                $result=& $engine -Action SaveProfile -ProfilePath $target -OverwriteProfile -PassThru
                Assert-StorageV4 ($result.ExitCode -eq 2 -and $result.Detail -match 'installer paths|\.xml extension|reparse') ('Unsafe SaveProfile: '+$target)
            }
            Assert-StorageV4 ([IO.File]::ReadAllText($template) -ceq 'packaged bytes') 'The CSV template was replaced.'
            Assert-StorageV4 ([IO.Directory]::GetFiles($outside).Length -eq 0) 'An invalid destination was written.'
            $allowed=Join-Path $outside 'home.XML'
            $result=& $engine -Action SaveProfile -ProfilePath $allowed -PassThru
            Assert-StorageV4 ($result.ExitCode -eq 0 -and (Import-AegisProfile $allowed).Revision -eq $layout.Revision) 'User XML was not saved.'
        } finally { [IO.Directory]::Delete($link) }
    }
    $failures=@($testResults | Where-Object {$_.Status -ne 'PASS'}).Count
    $sha=[Security.Cryptography.SHA256]::Create()
    try {$sourceHash=[BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($ScriptPath))).Replace('-','').ToLowerInvariant()} finally {$sha.Clear()}
    $summary=New-Object PSObject -Property @{ProductSha256=$sourceHash;EngineVersion=[string]$PSVersionTable.PSVersion;ActualPS2Execution=$(if($PSVersionTable.PSVersion.Major -eq 2){'RUN'}else{'NOT_RUN'});WindowsIntegration='NOT_RUN';Total=$testResults.Count;Passed=($testResults.Count-$failures);Failed=$failures;Cases=$testResults.ToArray()}
    if (-not [string]::IsNullOrEmpty($ReportPath)) {$summary | Export-Clixml -Path $ReportPath}
    $summary
    if ($failures -gt 0) { throw ('Storage failures: '+$failures) }
} finally {
    foreach ($name in $savedGlobals.Keys) {
        if ($savedGlobals[$name].Exists) {Set-Variable -Name $name -Scope Global -Value $savedGlobals[$name].Value}
        else {Remove-Variable -Name $name -Scope Global -ErrorAction SilentlyContinue}
    }
    [IO.Directory]::Delete($testTemp,$true);$ErrorActionPreference=$oldPreference
}
