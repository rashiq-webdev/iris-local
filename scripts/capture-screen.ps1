$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$bounds = [Windows.Forms.SystemInformation]::VirtualScreen
if ($bounds.Width -le 0 -or $bounds.Height -le 0) { throw 'No interactive screen is available.' }
$full = New-Object Drawing.Bitmap $bounds.Width,$bounds.Height
try {
    $graphics = [Drawing.Graphics]::FromImage($full)
    try {
        $graphics.CopyFromScreen($bounds.Location, [Drawing.Point]::Empty, $bounds.Size)
    } finally {
        $graphics.Dispose()
    }
    $scale = [Math]::Min(1.0, 1280.0 / [Math]::Max($bounds.Width, $bounds.Height))
    $width = [Math]::Max(1, [int]($bounds.Width * $scale))
    $height = [Math]::Max(1, [int]($bounds.Height * $scale))
    $scaled = New-Object Drawing.Bitmap $full,$width,$height
    $buffer = New-Object IO.MemoryStream
    try {
        $scaled.Save($buffer, [Drawing.Imaging.ImageFormat]::Png)
        [Convert]::ToBase64String($buffer.ToArray())
    } finally {
        $buffer.Dispose()
        $scaled.Dispose()
    }
} finally {
    $full.Dispose()
}
