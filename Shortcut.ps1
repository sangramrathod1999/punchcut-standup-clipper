param([string]$Python = (Get-Command python.exe).Source)
$ErrorActionPreference = "Stop"
$PythonW = Join-Path (Split-Path $Python) "pythonw.exe"
if (!(Test-Path -LiteralPath $PythonW)) { throw "Missing pythonw.exe next to $Python" }
$Icon = Join-Path $PSScriptRoot "Punchcut.ico"
@'
from PIL import Image,ImageDraw
im=Image.new("RGBA",(512,512))
d=ImageDraw.Draw(im)
d.rounded_rectangle((0,0,511,511),146,fill="#6940e7")
mic=Image.new("RGBA",im.size)
m=ImageDraw.Draw(mic)
m.rounded_rectangle((192,60,320,289),64,fill="white")
m.arc((129,103,383,350),0,180,fill="white",width=37)
m.line((256,335,256,412),fill="white",width=39)
m.rounded_rectangle((173,393,339,431),19,fill="white")
im.alpha_composite(mic.rotate(-32,resample=Image.Resampling.BICUBIC))
d.polygon([(117,61),(139,116),(191,134),(139,152),(117,205),(99,152),(44,134),(99,116)],fill="#ffda54")
im.save("Punchcut.ico",sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])
'@ | & $Python -
if ($LASTEXITCODE -ne 0) { throw "Icon generation failed. Run this from the project folder with Pillow installed." }
$LinkPath = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Punchcut - Standup Clipper.lnk'
$Shell = New-Object -ComObject WScript.Shell
$Link = $Shell.CreateShortcut($LinkPath)
$Link.TargetPath = $PythonW
$Link.Arguments = '"' + (Join-Path $PSScriptRoot 'launch.pyw') + '"'
$Link.WorkingDirectory = $PSScriptRoot
$Link.IconLocation = "$Icon,0"
$Link.Description = "Punchcut - Local stand-up video clipper"
$Link.Save()
$Shell.CreateShortcut($LinkPath) | Select-Object FullName,TargetPath,Arguments,WorkingDirectory,IconLocation | Format-List
