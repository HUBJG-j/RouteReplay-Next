# Use .NET paths: unavailable drive letters must never terminate discovery.
function Test-RouteMuMu([string]$Path) {
    if([string]::IsNullOrWhiteSpace($Path)) { return $false }
    try {
        return [IO.File]::Exists([IO.Path]::Combine($Path,'nx_main','mumu-cli.exe')) -and [IO.File]::Exists([IO.Path]::Combine($Path,'nx_main','adb.exe'))
    } catch { return $false }
}
function Find-RouteMuMu {
    param([string[]]$Candidates=@(),[switch]$OnlyCandidates)
    $paths=New-Object 'System.Collections.Generic.List[string]'
    foreach($p in $Candidates) { if($p) { $paths.Add($p) } }
    if(!$OnlyCandidates) {
        $saved=[IO.Path]::Combine([Environment]::GetFolderPath('LocalApplicationData'),'RouteReplay','mumu-path.txt')
        if([IO.File]::Exists($saved)) { $paths.Add([IO.File]::ReadAllText($saved).Trim()) }
        foreach($registry in @('HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall','HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall','HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall')) {
            if(Test-Path -LiteralPath $registry) {
                foreach($key in @(Get-ChildItem -LiteralPath $registry -ErrorAction SilentlyContinue)) {
                    $entry=Get-ItemProperty -LiteralPath $key.PSPath -ErrorAction SilentlyContinue
                    if($entry.DisplayName -match 'MuMu') {
                        if($entry.InstallLocation) { $paths.Add([string]$entry.InstallLocation) }
                        if($entry.DisplayIcon) {
                            try {
                                $icon=([string]$entry.DisplayIcon -replace ',\s*-?\d+$','').Trim('"')
                                $dir=[IO.Path]::GetDirectoryName($icon)
                                if($dir) { $paths.Add($dir); $paths.Add([IO.Path]::GetDirectoryName($dir)) }
                            } catch {}
                        }
                    }
                }
            }
        }
        $roots=@([Environment]::GetFolderPath('ProgramFiles'),[Environment]::GetFolderPath('ProgramFilesX86'),[Environment]::GetFolderPath('LocalApplicationData'))
        foreach($drive in @(Get-PSDrive -PSProvider FileSystem)) { $roots+= $drive.Root; $roots+= [IO.Path]::Combine($drive.Root,'Program Files') }
        foreach($base in $roots) {
            if(!$base) { continue }
            foreach($relative in @('Netease\MuMu','MuMu','MuMuPlayer','Programs\MuMu')) { $paths.Add([IO.Path]::Combine($base,$relative)) }
        }
    }
    foreach($path in $paths) { if(Test-RouteMuMu $path) { return [IO.Path]::GetFullPath($path) } }
    return ''
}
function Resolve-RouteMuMu([string]$Requested) {
    if(!$Requested) { $Requested=Find-RouteMuMu }
    if(!(Test-RouteMuMu $Requested)) {
        if($Requested -and [IO.Path]::GetFileName($Requested.TrimEnd('\','/')) -eq 'nx_main') { $Requested=[IO.Path]::GetDirectoryName($Requested.TrimEnd('\','/')) }
    }
    if(!(Test-RouteMuMu $Requested)) { throw 'MuMu was not found. Install MuMu Android 12 or select its installation folder in the launcher.' }
    return [IO.Path]::GetFullPath($Requested)
}
function Save-RouteMuMu([string]$Path) {
    $directory=[IO.Path]::Combine([Environment]::GetFolderPath('LocalApplicationData'),'RouteReplay')
    [void][IO.Directory]::CreateDirectory($directory)
    [IO.File]::WriteAllText([IO.Path]::Combine($directory,'mumu-path.txt'),$Path)
}
