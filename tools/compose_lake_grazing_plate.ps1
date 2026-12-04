param(
    [Parameter(Mandatory=$true)][string]$CaptureDirectory,
    [Parameter(Mandatory=$true)][string]$OutputImage,
    [Parameter(Mandatory=$true)][string]$ShaderHash
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
function Ink([string]$hex) {
    return [Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml($hex))
}
function TypeFont([int]$size,[bool]$bold=$false) {
    $style = if ($bold) { [Drawing.FontStyle]::Bold } else { [Drawing.FontStyle]::Regular }
    return [Drawing.Font]::new('Microsoft YaHei UI',$size,$style,[Drawing.GraphicsUnit]::Pixel)
}
function Label([string]$message,[int]$x,[int]$y,[int]$size,[string]$color,[bool]$bold=$false) {
    $font = TypeFont $size $bold
    $brush = Ink $color
    try {$g.DrawString($message,$font,$brush,[float]$x,[float]$y)} finally {$brush.Dispose();$font.Dispose()}
}
function Tile([string]$file,[int]$x,[int]$y) {
    $im=[Drawing.Image]::FromFile((Join-Path $CaptureDirectory $file))
    try {
        $g.DrawImage($im,[Drawing.Rectangle]::new($x,$y,352,211),0,0,$im.Width,$im.Height,[Drawing.GraphicsUnit]::Pixel)
    } finally {$im.Dispose()}
}
if ([IO.File]::Exists($OutputImage)) {throw 'Choose a fresh image filename.'}
$bmp=[Drawing.Bitmap]::new(1144,817,[Drawing.Imaging.PixelFormat]::Format24bppRgb)
$g=[Drawing.Graphics]::FromImage($bmp)
try {
    $g.Clear([Drawing.ColorTranslator]::FromHtml('#F2F5F6'))
    $g.TextRenderingHint=[Drawing.Text.TextRenderingHint]::AntiAliasGridFit
    $g.InterpolationMode=[Drawing.Drawing2D.InterpolationMode]::NearestNeighbor
    $g.PixelOffsetMode=[Drawing.Drawing2D.PixelOffsetMode]::Half
    Label '浅湖与低干岸：向下的倒影会采到哪里？' 28 16 30 '#143240' $true
    Label '同视角显卡对照  /  真实水着色器，人工几何与材质。图中未使用 Minecraft 存档截图。' 30 64 17 '#405964'
    $xv=@(32,396,760)
    Label '正常画面 · 屏幕空间倒影开' $xv[0] 109 19 '#143240' $true
    Label '关闭屏幕空间倒影 · 保留透射' $xv[1] 109 19 '#143240' $true
    Label '射线命中图 · 诊断颜色' $xv[2] 109 19 '#143240' $true
    Label '浅湖  /  水深 0.50 格，眼位高于参考水面 0.25 格，俯视 3°' 30 157 19 '#143240' $true
    foreach ($i in 0..2) {Tile ('shallow-lake-'+@('full','transmission','rays')[$i]+'.png') $xv[$i] 195}
    Label '橙色标出倒影又采到了浅湖底。中图仍能透过水面看见原本的底纹。' 32 414 16 '#594124'
    Label '低干岸  /  水面坡度 3.5%，眼位高于参考水面 0.25 格，俯视 3°，岸墙距水面参考点 8 格' 30 461 19 '#143240' $true
    foreach ($i in 0..2) {Tile ('low-dry-bank-'+@('full','transmission','rays')[$i]+'.png') $xv[$i] 499}
    Label '青色对应真实的低岸倒影。岸墙使用高亮红色标记以辨认命中；关闭倒影后，岸墙本身仍可见。' 32 719 16 '#205968'
    Label '画面为 1280 × 720 的中央 160 × 96 像素裁切放大，垂直视野 70°。第三列灰色表示未标出该类倒影。' 32 761 14 '#50626B'
    Label ('AuroraShader  ·  着色器 '+$ShaderHash+'  ·  固定波面时间 8 秒') 32 785 13 '#536A73'
    $bmp.Save($OutputImage,[Drawing.Imaging.ImageFormat]::Png)
} finally {$g.Dispose();$bmp.Dispose()}
