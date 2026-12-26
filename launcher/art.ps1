# Regenerate the shared dagger cursor and icon with Windows PowerShell.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
function Write-WetGlyph([bool]$cursor) {
    $size = if ($cursor) { 32 } else { 64 }
    $name = if ($cursor) { 'wet.cur' } else { 'wet.ico' }
    $bitmap = [Drawing.Bitmap]::new($size, $size)
    $graphics = [Drawing.Graphics]::FromImage($bitmap)
    $graphics.SmoothingMode = [Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $red = [Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(209,32,29))
    $paper = [Drawing.SolidBrush]::new([Drawing.Color]::FromArgb(255,244,211))
    function Add-WetShape($brush, [int[]]$coords) {
        $points = for ($i=0; $i -lt $coords.Length; $i+=2) {
            [Drawing.Point]::new($coords[$i],$coords[$i+1])
        }
        $graphics.FillPolygon($brush, [Drawing.Point[]]$points)
    }
    if ($cursor) {
        Add-WetShape $paper (0,0,11,2,20,12,24,9,28,13,24,18,32,26,26,32,18,24,13,28,9,24,12,20,3,12)
        Add-WetShape ([Drawing.Brushes]::Black) (2,2,10,4,20,15,24,11,26,13,22,18,30,26,26,30,18,22,13,26,11,24,15,20,5,11)
        Add-WetShape $paper (5,5,18,18,17,19,7,10)
        Add-WetShape $red (5,5,10,6,19,16,18,18)
        Add-WetShape $red (19,21,21,19,28,26,26,28)
    } else {
        $graphics.FillEllipse([Drawing.Brushes]::Black,0,0,64,64)
        $graphics.FillEllipse($red,3,3,58,58)
        Add-WetShape ([Drawing.Brushes]::Black) (3,41,61,23,63,36,10,53)
        Add-WetShape $paper (9,18,20,16,21,39,30,15,39,14,39,36,48,13,58,11,42,50,30,52,31,33,23,52,13,54)
    }
    $graphics.Dispose()
    $red.Dispose()
    $paper.Dispose()
    $buffer = [IO.MemoryStream]::new()
    $writer = [IO.BinaryWriter]::new($buffer)
    # One 32-bit DIB with a 1-bit transparency mask.
    foreach ($n in @(0, $(if ($cursor) {2} else {1}), 1)) { $writer.Write([uint16]$n) }
    foreach ($n in @($size,$size,0,0)) { $writer.Write([byte]$n) }
    if ($cursor) { $writer.Write([uint16]2); $writer.Write([uint16]2) }
    else { $writer.Write([uint16]1); $writer.Write([uint16]32) }
    $pixels = $size * $size
    foreach ($n in @((40+4*$pixels+$pixels/8),22,40,$size,(2*$size))) { $writer.Write([int]$n) }
    $writer.Write([uint16]1)
    $writer.Write([uint16]32)
    foreach ($n in @(0,(4*$pixels),0,0,0,0)) { $writer.Write([int]$n) }
    $mask = [byte[]]::new($pixels/8)
    for ($i=0; $i -lt $pixels; $i++) {
        $pixel = $bitmap.GetPixel(($i % $size),($size-1-[math]::Floor($i/$size)))
        $writer.Write($pixel.ToArgb())
        if (!$pixel.A) { $mask[$i -shr 3] = $mask[$i -shr 3] -bor (128 -shr ($i % 8)) }
    }
    $writer.Write($mask)
    [IO.File]::WriteAllBytes((Join-Path $PSScriptRoot $name),$buffer.ToArray())
    $writer.Dispose()
    $bitmap.Dispose()
}
Write-WetGlyph $true
Write-WetGlyph $false
