# Copy only the tools and ABI needed to translate this release's WET disc.
param(
    [string]$Build = 'out/build/shipping',
    [Parameter(Mandatory)][string]$Destination,
    [string]$Redist
)
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$buildDir = (Resolve-Path -LiteralPath $Build).ProviderPath
$kit = Join-Path $buildDir 'compiler'
$dest = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destination)
if (Test-Path -LiteralPath $dest) {
    if (!(Test-Path -LiteralPath $dest -PathType Container) -or (Get-ChildItem -LiteralPath $dest -Force)) {
        throw "Choose an empty staging directory. Existing files found at $dest"
    }
}
if (!$Redist) {
    $vsPath = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/2022/*/VC/Redist/MSVC/*/x64/Microsoft.VC143.CRT'
    $Redist = Get-ChildItem -Path $vsPath -Directory | Sort-Object FullName -Descending |
        Select-Object -First 1 -ExpandProperty FullName
    if (!$Redist) { throw 'Supply -Redist with the x64 Microsoft.VC143.CRT directory.' }
}
$files = [ordered]@{}
foreach ($name in 'WET.lib','xex_recomp.exe','clang.exe','lld-link.exe','LLVM-LICENSE.txt',
        'config/game.toml','config/game.overrides','xdk/7978/layout.toml',
        'include/cpu/ppc_context.h','include/cpu/ppc_ops.h','include/cpu/ppc_vmx.h') {
    $files[$name] = Join-Path $kit $name
}
foreach ($name in 'cmath','csetjmp','cstdint','cstring','limits','type_traits') {
    $files["include/freestanding/$name"] = Join-Path $kit "include/freestanding/$name"
}
foreach ($name in 'msvcp140.dll','vcruntime140.dll','vcruntime140_1.dll') {
    $files[$name] = Join-Path $Redist $name
}
$extract = Join-Path $kit 'wet_extract.exe'
if (Test-Path -LiteralPath $extract -PathType Leaf) {
    $files['wet_extract.exe'] = $extract
}
foreach ($path in $files.Values) {
    if (!(Test-Path -LiteralPath $path -PathType Leaf) -or !(Get-Item -LiteralPath $path).Length) {
        throw "Missing compiler input $path"
    }
}
$overrides = Join-Path $buildDir 'generated/game/overrides.txt'
if (!(Test-Path -LiteralPath $overrides)) { $overrides = Join-Path $project 'generated/game/overrides.txt' }
$refs = @{
    'config/game.toml'      = Join-Path $project 'config/game.toml'
    'config/game.overrides' = $overrides
    'xdk/7978/layout.toml'  = Join-Path $project 'sdk/xdk/7978/layout.toml'
}
foreach ($name in $refs.Keys) {
    if ((Get-FileHash -LiteralPath $files[$name]).Hash -ne (Get-FileHash -LiteralPath $refs[$name]).Hash) {
        throw "Rebuild the matching WET host and compiler before staging $name"
    }
}
if (!$files.Contains('wet_extract.exe')) {
    # Allow staging from a matching shipping build made before the helper target.
    $compiler = Get-ChildItem -Path "${env:ProgramFiles(x86)}/Microsoft Visual Studio/2022/*/VC/Tools/Llvm/x64/bin/clang++.exe" |
        Select-Object -First 1 -ExpandProperty FullName
    if (!$compiler) { throw 'Build wet_extract.exe or install the VS2022 LLVM tools before staging.' }
    [void][IO.Directory]::CreateDirectory($dest)
    $runtime = Join-Path $project 'sdk/runtime'
    $sources = (Join-Path $PSScriptRoot 'wet_extract.cpp'), (Join-Path $runtime 'xex/xex.cpp'), (Join-Path $runtime 'xex/lzx.cpp')
    & $compiler -O2 -std=c++20 -DNDEBUG -fuse-ld=lld "-I$runtime" @sources '-Wl,/Brepro' -o (Join-Path $dest 'wet_extract.exe')
    if ($LASTEXITCODE) { throw "Building wet_extract.exe failed ($LASTEXITCODE)" }
}
foreach ($name in $files.Keys) {
    $path = Join-Path $dest $name
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($path))
    [IO.File]::Copy($files[$name], $path, $false)
}
Write-Output "Staged WET compiler and shader extraction tools in $dest"
