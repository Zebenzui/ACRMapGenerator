<#
.SYNOPSIS
  "RALLY" over a location name on the round rally-plate banner (800x352), as the generated logo has it: Barlow Bold
  (SIL OFL 1.1, assets/rally-plate/OFL.txt), "RALLY" 56 px centred on x 400 with its baseline at y 120, the name 120 px
  with its baseline at y 241. A name wider than 667 px is squeezed horizontally, never made smaller. White text has a
  soft shadow (black 50%, 4 px down, blurred); black text has none.
  The wide banner of the door's rally plate (800x240) has them left-aligned at x 54: "RALLY" 56 px with its baseline at
  y 102, the name 111 px at y 201, squeezed past 618 px (WideText).
  Dot-sourced by scripts/menu-location-logos.ps1, scripts/location-logo-frame.ps1 and scripts/rally-plates.ps1:
    . (Join-Path $PSScriptRoot 'rally-plate-text.ps1')
    $scale = PlateText $graphics $width $height $name 'white'
  The launcher draws the same in tools/launcher/Logos.cs.
#>
Add-Type -AssemblyName System.Drawing

$RallyPx = 56; $RallyBaseline = 120; $NamePx = 120; $NameBaseline = 241; $NameMaxWidth = 667; $CentreX = 400
$WideLeft = 54; $WideRallyBaseline = 102; $WideNamePx = 111; $WideNameBaseline = 201; $WideNameMaxWidth = 618

$plateFonts = New-Object System.Drawing.Text.PrivateFontCollection
$plateFonts.AddFontFile((Join-Path $PSScriptRoot '..\assets\rally-plate\Barlow-Bold.ttf'))
# Barlow-Bold.ttf loads as the family "Barlow", style Bold
$bold = [System.Drawing.FontStyle]::Bold
$barlow = $plateFonts.Families | ? { $_.Name -eq 'Barlow' -and $_.IsStyleAvailable($bold) } | Select-Object -First 1
if (-not $barlow) { throw 'font Barlow Bold not found in assets/rally-plate' }

# adds $text to $path centred on $x (with -Left: starting at $x) with its baseline at $baseline; wider than $maxWidth it
# is squeezed horizontally. Returns the scale.
function Text($path, [string]$text, [float]$px, [float]$x, [float]$baseline, [float]$maxWidth, [switch]$Left) {
    $p = New-Object System.Drawing.Drawing2D.GraphicsPath
    $ascent = $px * $barlow.GetCellAscent($bold) / $barlow.GetEmHeight($bold)
    $p.AddString($text, $barlow, [int]$bold, $px, (New-Object System.Drawing.PointF 0, ($baseline - $ascent)), [System.Drawing.StringFormat]::GenericTypographic)
    $b = $p.GetBounds()
    $scale = if ($b.Width -gt $maxWidth) { $maxWidth / $b.Width } else { 1.0 }
    $dx = if ($Left) { $x - $scale * $b.X } else { $x - $scale * ($b.X + $b.Width / 2) }
    $p.Transform((New-Object System.Drawing.Drawing2D.Matrix $scale, 0, 0, 1, $dx, 0))
    $path.AddPath($p, $false)
    $p.Dispose()
    $scale
}

# the text's soft shadow: the path in black 50%, 4 px down, blurred by scaling to a quarter and back
function Shadow($g, $path, [int]$w, [int]$h) {
    $wrap = New-Object System.Drawing.Imaging.ImageAttributes
    $wrap.SetWrapMode([System.Drawing.Drawing2D.WrapMode]::TileFlipXY)
    $sharp = New-Object System.Drawing.Bitmap $w, $h, ([System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $sg = [System.Drawing.Graphics]::FromImage($sharp)
    $sg.SmoothingMode = 'AntiAlias'; $sg.TranslateTransform(0, 4)
    $sg.FillPath((New-Object System.Drawing.SolidBrush ([System.Drawing.Color]::FromArgb(128, 0, 0, 0))), $path)
    $sg.Dispose()
    $small = New-Object System.Drawing.Bitmap ([int][math]::Floor($w / 4)), ([int][math]::Floor($h / 4)), ([System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $sg = [System.Drawing.Graphics]::FromImage($small)
    $sg.InterpolationMode = 'HighQualityBicubic'; $sg.PixelOffsetMode = 'HighQuality'
    $sg.DrawImage($sharp, (New-Object System.Drawing.Rectangle 0, 0, $small.Width, $small.Height), 0, 0, $w, $h, [System.Drawing.GraphicsUnit]::Pixel, $wrap)
    $sg.Dispose()
    $im = $g.InterpolationMode; $po = $g.PixelOffsetMode
    $g.InterpolationMode = 'HighQualityBicubic'; $g.PixelOffsetMode = 'HighQuality'
    $g.DrawImage($small, (New-Object System.Drawing.Rectangle 0, 0, $w, $h), 0, 0, $small.Width, $small.Height, [System.Drawing.GraphicsUnit]::Pixel, $wrap)
    $g.InterpolationMode = $im; $g.PixelOffsetMode = $po
    $sharp.Dispose(); $small.Dispose()
}

# "RALLY" and $name (as given: the callers make it upper case) on the banner drawn by $g ($w x $h), in white (with the
# shadow) or black, both moved down by $dy pixels (up when negative). Returns the name's horizontal scale.
function PlateText($g, [int]$w, [int]$h, [string]$name, [string]$colour = 'white', [float]$dy = 0) {
    $g.SmoothingMode = 'AntiAlias'
    $text = New-Object System.Drawing.Drawing2D.GraphicsPath
    Text $text 'RALLY' $RallyPx $CentreX ($RallyBaseline + $dy) ([float]::MaxValue) | Out-Null
    $scale = Text $text $name $NamePx $CentreX ($NameBaseline + $dy) $NameMaxWidth
    if ($colour -eq 'black') { $g.FillPath([System.Drawing.Brushes]::Black, $text) }
    else {
        Shadow $g $text $w $h
        $g.FillPath([System.Drawing.Brushes]::White, $text)
    }
    $text.Dispose()
    $scale
}

# "RALLY" and $name on the wide banner drawn by $g ($w x $h), left-aligned, in white (with the shadow) or black, both
# moved down by $dy pixels (up when negative). Returns the name's horizontal scale.
function WideText($g, [int]$w, [int]$h, [string]$name, [string]$colour = 'white', [float]$dy = 0) {
    $g.SmoothingMode = 'AntiAlias'
    $text = New-Object System.Drawing.Drawing2D.GraphicsPath
    Text $text 'RALLY' $RallyPx $WideLeft ($WideRallyBaseline + $dy) ([float]::MaxValue) -Left | Out-Null
    $scale = Text $text $name $WideNamePx $WideLeft ($WideNameBaseline + $dy) $WideNameMaxWidth -Left
    if ($colour -eq 'black') { $g.FillPath([System.Drawing.Brushes]::Black, $text) }
    else {
        Shadow $g $text $w $h
        $g.FillPath([System.Drawing.Brushes]::White, $text)
    }
    $text.Dispose()
    $scale
}
