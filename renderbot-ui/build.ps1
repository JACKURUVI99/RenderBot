# Builds renderbot.html from template.html with the logo embedded
$ErrorActionPreference = 'Stop'
function Get-DataUri($name) {
  'data:image/png;base64,' + [Convert]::ToBase64String([IO.File]::ReadAllBytes("$PSScriptRoot\assets\$name"))
}
$html = [IO.File]::ReadAllText("$PSScriptRoot\template.html")
$html = $html.Replace('__SPRITE__', (Get-DataUri 'logo-sprite.png')).Replace('__ICON__', (Get-DataUri 'logo.png'))
[IO.File]::WriteAllText("$PSScriptRoot\renderbot.html", $html)
