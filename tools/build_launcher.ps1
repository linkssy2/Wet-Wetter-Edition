param([switch]$Testing, [switch]$Shipping)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$source = Join-Path $root 'launcher'
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$compiler = Join-Path $framework 'csc.exe'
$common = @('/nologo','/platform:x64','/optimize+','/warnaserror+','/codepage:65001',
    "/win32manifest:$source\app.manifest", "/win32icon:$source\wet.ico",
    "$source\Runtime.cs")
foreach ($assembly in 'System','System.Core','System.Xaml','WPF\PresentationFramework','WPF\PresentationCore','WPF\WindowsBase') {
    $common += "/reference:$framework\$assembly.dll"
}
$ui = @("/reference:$framework\System.Windows.Forms.dll","/resource:$source\MainWindow.xaml,Wet.MainWindow","/resource:$source\wet.cur,Wet.Cursor",
    "/resource:$source\wet.ico,Wet.Icon","$source\Launcher.cs","$source\Controller.cs","$source\Poster.cs","$source\Title.cs","$source\Updates.cs")
if ($Testing) {
    $stage = Join-Path $source 'test-output'
    [void][IO.Directory]::CreateDirectory($stage)
    & $compiler /target:exe /define:TESTING /main:Wet.Tests "/out:$stage\tests.exe" @common @ui "$source\Tests.cs" "$source\Play.cs"
    if ($LASTEXITCODE) { throw "Launcher test compilation failed ($LASTEXITCODE)." }
    $fixture = Join-Path $stage ('Portable test ' + [guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($fixture)
    & "$stage\tests.exe" $fixture 'portable'
    if ($LASTEXITCODE) { throw "Portable launcher tests failed ($LASTEXITCODE)." }
    & "$stage\tests.exe" $root
    if ($LASTEXITCODE) { throw "Launcher tests failed ($LASTEXITCODE)." }
} else {
    $dest = $root
    if ($Shipping) {
        $dest = Join-Path $root 'out/build/shipping/launcher'
        [void][IO.Directory]::CreateDirectory($dest)
        $common += '/define:SHIPPING'
    }
    & $compiler /target:winexe "/out:$dest\WET Launcher.exe" @common @ui
    if ($LASTEXITCODE) { throw "Launcher compilation failed ($LASTEXITCODE)." }
    & $compiler /target:winexe "/out:$dest\Play WET.exe" @common "$source\Play.cs"
    if ($LASTEXITCODE) { throw "Direct play compilation failed ($LASTEXITCODE)." }
}

