[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'Medium')]
param(
    [string]$RepositoryRoot = (Split-Path -Parent $PSScriptRoot)
)

$ErrorActionPreference = 'Stop'

$root = [System.IO.Path]::GetFullPath($RepositoryRoot)
$previewDirectory = Join-Path $root 'dist\YandexMusicLocalPreview'
$previewExecutable = Join-Path $previewDirectory 'YandexMusicLocal.exe'
$desktop = [Environment]::GetFolderPath([Environment+SpecialFolder]::DesktopDirectory)
$startMenu = [Environment]::GetFolderPath([Environment+SpecialFolder]::StartMenu)

Write-Host ''
Write-Host 'Local Music — удаление тестовой Preview-копии' -ForegroundColor Cyan
Write-Host "Папка проекта: $root"
Write-Host "Preview:       $previewDirectory"
Write-Host ''

if (-not (Test-Path -LiteralPath $root -PathType Container)) {
    throw "Папка проекта не найдена: $root"
}

$previewExists = Test-Path -LiteralPath $previewDirectory -PathType Container
if ($previewExists) {
    if (-not (Test-Path -LiteralPath $previewExecutable -PathType Leaf)) {
        throw "В папке Preview не найден YandexMusicLocal.exe. Для безопасности удаление остановлено."
    }

    $buildInfo = Join-Path $previewDirectory 'BUILD_INFO.txt'
    if (-not (Test-Path -LiteralPath $buildInfo -PathType Leaf) -or
        -not (Select-String -LiteralPath $buildInfo -Pattern 'Build kind:\s*preview' -Quiet)) {
        throw "Не подтверждено, что это тестовая сборка. Папка не будет удалена: $previewDirectory"
    }

    $running = @(Get-CimInstance Win32_Process -Filter "Name='YandexMusicLocal.exe'" -ErrorAction Stop)
    foreach ($process in $running) {
        $processPath = [string]$process.ExecutablePath
        if ([string]::IsNullOrWhiteSpace($processPath)) {
            throw 'Найден запущенный YandexMusicLocal.exe, но Windows не сообщила путь процесса. Закрой Local Music и повтори.'
        }
        $fullProcessPath = [System.IO.Path]::GetFullPath($processPath)
        if ($fullProcessPath.StartsWith(
            $previewDirectory.TrimEnd('\') + '\',
            [System.StringComparison]::OrdinalIgnoreCase
        )) {
            throw ("Тестовая версия сейчас запущена: " + $fullProcessPath +
                [Environment]::NewLine + "Закрой её и повтори.")
        }
    }
}

# Remove only shortcuts whose actual target is the Preview executable.
$shortcutCandidates = @()
if (-not [string]::IsNullOrWhiteSpace($desktop)) {
    $shortcutCandidates += Join-Path $desktop 'Local Music Preview.lnk'
}
if (-not [string]::IsNullOrWhiteSpace($startMenu)) {
    $shortcutCandidates += Join-Path $startMenu 'Programs\Local Music Preview.lnk'
    $shortcutCandidates += Join-Path $startMenu 'Programs\Local Music Preview\Local Music Preview.lnk'
}

$shell = $null
try {
    $shell = New-Object -ComObject WScript.Shell
    foreach ($shortcutPath in ($shortcutCandidates | Select-Object -Unique)) {
        if (-not (Test-Path -LiteralPath $shortcutPath -PathType Leaf)) {
            continue
        }

        $shortcut = $shell.CreateShortcut($shortcutPath)
        $target = [string]$shortcut.TargetPath
        if (-not [string]::IsNullOrWhiteSpace($target)) {
            $target = [System.IO.Path]::GetFullPath($target)
            if ($target.Equals($previewExecutable, [System.StringComparison]::OrdinalIgnoreCase)) {
                if ($PSCmdlet.ShouldProcess($shortcutPath, 'Удалить ярлык Preview')) {
                    Remove-Item -LiteralPath $shortcutPath -Force
                    Write-Host "Удалён ярлык: $shortcutPath" -ForegroundColor Green
                }
            }
        }
    }
}
finally {
    if ($null -ne $shell -and [Runtime.InteropServices.Marshal]::IsComObject($shell)) {
        [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($shell)
    }
}

if ($previewExists) {
    if ($PSCmdlet.ShouldProcess($previewDirectory, 'Удалить тестовую сборку Preview')) {
        Remove-Item -LiteralPath $previewDirectory -Recurse -Force
        Write-Host 'Тестовая копия Local Music Preview удалена.' -ForegroundColor Green
    }
}
else {
    Write-Host 'Папка Preview уже отсутствует.' -ForegroundColor Yellow
}

Write-Host ''
Write-Host 'Стабильная версия Local Music и пользовательские данные не затрагивались.' -ForegroundColor Cyan
Write-Host 'Не удалялись: база истории, сессии, избранное, настройки и папка с музыкой.'
